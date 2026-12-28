import hashlib
import socket
import struct
from typing import BinaryIO

from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)


class FileSecurityError(ValueError):
    """文件内容不符合安全策略。"""


class MalwareScannerUnavailable(RuntimeError):
    """恶意文件扫描服务当前不可用。"""


class FileSecurityScanner:
    CHUNK_SIZE = 1024 * 1024
    SIGNATURE_SAMPLE_SIZE = 64 * 1024

    @staticmethod
    def inspect_stream(
        stream: BinaryIO,
        *,
        max_size: int,
        mime_type: str,
        file_ext: str,
    ) -> dict[str, int | str | bytes]:
        """流式计算文件大小和 SHA-256，并校验真实文件头。"""
        stream.seek(0)
        digest = hashlib.sha256()
        sample = bytearray()
        file_size = 0

        while True:
            chunk = stream.read(FileSecurityScanner.CHUNK_SIZE)
            if not chunk:
                break

            file_size += len(chunk)
            if file_size > max_size:
                stream.seek(0)
                raise FileSecurityError("文件大小超过限制")

            digest.update(chunk)
            if len(sample) < FileSecurityScanner.SIGNATURE_SAMPLE_SIZE:
                remaining = FileSecurityScanner.SIGNATURE_SAMPLE_SIZE - len(sample)
                sample.extend(chunk[:remaining])

        stream.seek(0)
        if file_size <= 0:
            raise FileSecurityError("上传文件内容不能为空")

        if mime_type == "model/gltf-binary":
            from .glb_validation import validate_glb
            try:
                validate_glb(stream.read())
            except ValueError as exc:
                raise FileSecurityError(str(exc)) from exc
            finally:
                stream.seek(0)

        FileSecurityScanner.validate_signature(
            bytes(sample),
            mime_type=mime_type,
            file_ext=file_ext,
        )
        return {
            "file_size": file_size,
            "checksum": digest.hexdigest(),
            "sample": bytes(sample),
        }

    @staticmethod
    def validate_signature(
        sample: bytes,
        *,
        mime_type: str,
        file_ext: str,
    ) -> None:
        validators = {
            "model/gltf-binary": lambda data: len(data) >= 20 and data[:8] == b"glTF\x02\x00\x00\x00",
            "image/bmp": lambda data: data.startswith(b"BM"),
            "image/tiff": lambda data: data.startswith((b"II\x2a\x00", b"MM\x00\x2a")),
            "image/heic": lambda data: FileSecurityScanner._is_iso_media(data) and any(
                brand in data[8:64] for brand in (b"heic", b"heix", b"hevc", b"hevx", b"mif1")),
            "image/heif": lambda data: FileSecurityScanner._is_iso_media(data) and any(
                brand in data[8:64] for brand in (b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1")),
            "image/jpeg": lambda data: data.startswith(b"\xff\xd8\xff"),
            "image/png": lambda data: data.startswith(b"\x89PNG\r\n\x1a\n"),
            "image/gif": lambda data: data.startswith((b"GIF87a", b"GIF89a")),
            "image/webp": lambda data: (
                len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WEBP"
            ),
            "application/pdf": lambda data: data.startswith(b"%PDF-"),
            "video/mp4": FileSecurityScanner._is_iso_media,
            "video/quicktime": FileSecurityScanner._is_iso_media,
            "audio/mp4": FileSecurityScanner._is_iso_media,
            "video/webm": lambda data: data.startswith(b"\x1aE\xdf\xa3"),
            "audio/mpeg": FileSecurityScanner._is_mp3,
            "audio/wav": FileSecurityScanner._is_wave,
            "audio/x-wav": FileSecurityScanner._is_wave,
            "audio/ogg": lambda data: data.startswith(b"OggS"),
        }

        if mime_type == "text/plain":
            FileSecurityScanner._validate_plain_text(sample)
            return

        validator = validators.get(mime_type)
        if validator is None or not validator(sample):
            raise FileSecurityError(f"文件真实类型与声明的{file_ext}格式不匹配")

    @staticmethod
    def _is_iso_media(data: bytes) -> bool:
        return (
            len(data) >= 12
            and data[4:8] == b"ftyp"
            and int.from_bytes(data[:4], "big") >= 8
        )

    @staticmethod
    def _is_mp3(data: bytes) -> bool:
        return data.startswith(b"ID3") or (
            len(data) >= 2 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0
        )

    @staticmethod
    def _is_wave(data: bytes) -> bool:
        return len(data) >= 12 and data.startswith(b"RIFF") and data[8:12] == b"WAVE"

    @staticmethod
    def _validate_plain_text(data: bytes) -> None:
        if b"\x00" in data:
            raise FileSecurityError("文本文件包含二进制内容")

        for encoding in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
            try:
                data.decode(encoding)
                return
            except UnicodeDecodeError:
                continue

        raise FileSecurityError("无法识别文本文件编码")

    @staticmethod
    def scan_stream(stream: BinaryIO) -> str:
        """使用 ClamAV INSTREAM 协议扫描文件。"""
        if not settings.FILE_MALWARE_SCAN_ENABLED:
            if settings.FILE_MALWARE_SCAN_REQUIRED:
                raise MalwareScannerUnavailable("恶意文件扫描为必需但未启用")
            return "skipped"

        stream.seek(0)
        try:
            with socket.create_connection(
                (settings.CLAMAV_HOST, settings.CLAMAV_PORT),
                timeout=settings.CLAMAV_TIMEOUT_SECONDS,
            ) as client:
                client.settimeout(settings.CLAMAV_TIMEOUT_SECONDS)
                client.sendall(b"zINSTREAM\0")
                while True:
                    chunk = stream.read(FileSecurityScanner.CHUNK_SIZE)
                    if not chunk:
                        break
                    client.sendall(struct.pack(">I", len(chunk)))
                    client.sendall(chunk)
                client.sendall(struct.pack(">I", 0))
                response = client.recv(4096).decode("utf-8", errors="replace")
        except (OSError, TimeoutError) as exc:
            raise MalwareScannerUnavailable("恶意文件扫描服务不可用") from exc
        finally:
            stream.seek(0)

        if "FOUND" in response:
            signature = response.split("FOUND", 1)[0].rsplit(":", 1)[-1].strip()
            raise FileSecurityError(f"文件包含恶意内容：{signature or 'unknown'}")
        if "OK" not in response:
            raise MalwareScannerUnavailable("恶意文件扫描未返回明确结果")

        return "clean"


file_security_scanner = FileSecurityScanner()
