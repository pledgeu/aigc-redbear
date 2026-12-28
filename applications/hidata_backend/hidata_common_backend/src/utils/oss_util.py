import base64
import binascii
import ipaddress
import re
import socket
import tempfile
import time
import uuid
from typing import (
    Any,
    BinaryIO,
)
from urllib.parse import (
    urljoin,
    urlparse,
)

import alibabacloud_oss_v2 as oss
import requests

from applications.hidata_backend.hidata_common_backend.src.config.oss_client import (
    oss_client,
)
from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)


class OssUtil:
    @staticmethod
    def is_managed_origin(parsed):
        if parsed.scheme != "https" or not parsed.hostname or "@" in parsed.netloc:
            return False
        allowed = {urlparse(OssUtil._get_domain()).netloc.lower()}
        if settings.ALIYUN_OSS_PUBLIC_ENDPOINT:
            allowed.add(urlparse(settings.ALIYUN_OSS_PUBLIC_ENDPOINT).netloc.lower())
        elif settings.ALIYUN_OSS_PRIVATE:
            allowed.add(f"{settings.ALIYUN_OSS_BUCKET}.oss-{settings.ALIYUN_OSS_REGION}.aliyuncs.com")
        return parsed.netloc.lower() in allowed

    @staticmethod
    def extract_managed_object_key(url):
        from urllib.parse import urlsplit, unquote
        parsed = urlsplit(str(url))
        if not OssUtil.is_managed_origin(parsed):
            return None
        key = unquote(parsed.path).lstrip("/")
        try:
            return OssUtil._validate_object_key(key)
        except ValueError:
            return None

    """
    OSS文件上传工具

    OSS目录：
    hidata_ai/users/{user_id}/{directory}/{uuid}.{suffix}
    """

    FILE_TYPE_DIRECTORIES = {
        "model": "models",
        "image": "images",
        "images": "images",
        "video": "videos",
        "videos": "videos",
        "audio": "audios",
        "audios": "audios",
        "document": "documents",
        "documents": "documents",
        "other": "others",
        "others": "others",
    }

    OBJECT_KEY_PATTERN = re.compile(
        r"^hidata_ai/users/"
        r"[1-9][0-9]*/"
        r"(images|videos|audios|documents|others|models)/"
        r"[a-f0-9]{32}"
        r"\.[a-z0-9]{1,10}$"
    )
    REMOTE_DOWNLOAD_LIMITS = {
        "images": 50 * 1024 * 1024,
        "videos": 2 * 1024 * 1024 * 1024,
        "audios": 500 * 1024 * 1024,
        "documents": 100 * 1024 * 1024,
        "others": 100 * 1024 * 1024,
    }

    REMOTE_CONTENT_TYPE_PREFIXES = {
        "images": ("image/",),
        "videos": ("video/",),
        "audios": ("audio/",),
        "documents": (
            "application/pdf",
            "application/octet-stream",
        ),
        "others": ("application/octet-stream",),
    }

    REMOTE_GENERIC_CONTENT_TYPES = {
        "application/octet-stream",
        "binary/octet-stream",
    }

    REMOTE_CONTENT_TYPE_SUFFIXES = {
        "image/jpeg": ".jpeg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/gif": ".gif",
        "video/mp4": ".mp4",
        "video/webm": ".webm",
        "video/quicktime": ".mov",
        "audio/mpeg": ".mp3",
        "audio/wav": ".wav",
        "audio/x-wav": ".wav",
        "audio/ogg": ".ogg",
        "application/pdf": ".pdf",
    }

    REMOTE_REDIRECT_STATUS_CODES = {
        301,
        302,
        303,
        307,
        308,
    }

    MAX_REMOTE_REDIRECTS = 3

    REMOTE_CONNECT_TIMEOUT = 10
    REMOTE_READ_TIMEOUT = 300
    REMOTE_TOTAL_TIMEOUT = 600

    REMOTE_DOWNLOAD_CHUNK_SIZE = 64 * 1024

    REMOTE_SPOOL_MEMORY_SIZE = 8 * 1024 * 1024

    @staticmethod
    def _normalize_suffix(suffix: str) -> str:
        """
        标准化并校验文件扩展名
        """
        if not suffix:
            raise ValueError("文件扩展名不能为空")

        suffix = suffix.strip().lower()

        if not suffix.startswith("."):
            suffix = f".{suffix}"

        if not re.fullmatch(r"\.[a-z0-9]{1,10}", suffix):
            raise ValueError("文件扩展名格式不正确")

        return suffix

    @staticmethod
    def _get_directory(file_type: str) -> str:
        """
        根据文件类型取得安全的OSS目录名
        """
        if not file_type:
            raise ValueError("文件类型不能为空")

        file_type = file_type.strip().lower()

        directory = OssUtil.FILE_TYPE_DIRECTORIES.get(file_type)

        if not directory:
            raise ValueError("不支持的文件类型")

        return directory

    @staticmethod
    def _validate_remote_url(url: str) -> str:
        """
        校验供应商返回的远程文件地址。

        禁止访问：
        - 非HTTPS地址
        - 携带用户名或密码的地址
        - 非443端口
        - 回环、内网、链路本地及保留地址
        """
        if not isinstance(url, str):
            raise ValueError("远程文件URL必须是字符串")

        url = url.strip()

        if not url:
            raise ValueError("远程文件URL不能为空")

        parsed_url = urlparse(url)

        # Some trusted generation providers still return an ``http://`` URL for
        # an object that is also available over HTTPS. Upgrade it before any
        # DNS resolution or download so the fetch itself remains encrypted.
        if parsed_url.scheme.lower() == "http" and parsed_url.port is None:
            url = parsed_url._replace(scheme="https").geturl()
            parsed_url = urlparse(url)

        if parsed_url.scheme.lower() != "https":
            raise ValueError("远程文件URL仅支持HTTPS")

        if not parsed_url.hostname:
            raise ValueError("远程文件URL缺少有效域名")

        if parsed_url.username is not None or parsed_url.password is not None:
            raise ValueError("远程文件URL不能包含认证信息")

        try:
            port = parsed_url.port

        except ValueError as exc:
            raise ValueError("远程文件URL端口不正确") from exc

        if port not in {
            None,
            443,
        }:
            raise ValueError("远程文件URL端口不受支持")

        hostname = parsed_url.hostname

        try:
            address_infos = socket.getaddrinfo(
                hostname, port or 443, type=socket.SOCK_STREAM
            )

        except socket.gaierror as exc:
            raise ValueError("远程文件域名无法解析") from exc

        if not address_infos:
            raise ValueError("远程文件域名没有有效地址")

        for address_info in address_infos:
            ip_text = address_info[4][0].split("%", 1)[0]

            try:
                ip_address = ipaddress.ip_address(ip_text)

            except ValueError as exc:
                raise ValueError("远程文件域名解析结果不正确") from exc

            if not ip_address.is_global:
                raise ValueError("禁止访问非公网文件地址")

        return url

    @staticmethod
    def _get_remote_download_policy(
        file_type: str,
    ) -> tuple[
        int,
        tuple[str, ...],
    ]:
        """
        获取远程文件下载限制
        """
        directory = OssUtil._get_directory(file_type)

        max_size = OssUtil.REMOTE_DOWNLOAD_LIMITS.get(directory)

        content_type_prefixes = OssUtil.REMOTE_CONTENT_TYPE_PREFIXES.get(directory)

        if max_size is None or content_type_prefixes is None:
            raise ValueError("远程文件类型策略未配置")

        return (
            max_size,
            content_type_prefixes,
        )

    @staticmethod
    def _validate_remote_content_type(
        content_type: str, allowed_prefixes: tuple[str, ...]
    ) -> str:
        """
        校验供应商文件响应类型
        """
        normalized_content_type = content_type.split(";", 1)[0].strip().lower()

        if not normalized_content_type:
            raise ValueError("远程文件缺少Content-Type")

        if normalized_content_type in OssUtil.REMOTE_GENERIC_CONTENT_TYPES:
            return normalized_content_type

        if not any(
            normalized_content_type.startswith(prefix) for prefix in allowed_prefixes
        ):
            raise ValueError("远程文件Content-Type与目标文件类型不匹配")

        return normalized_content_type

    @staticmethod
    def _get_domain() -> str:
        """
        取得并校验OSS访问域名
        """
        domain = (settings.ALIYUN_OSS_DOMAIN or "").strip().rstrip("/")

        if not domain:
            from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
            raise BusinessException("文件存储服务暂未配置", status_code=503)

        return domain

    @staticmethod
    def _validate_object_key(key: str) -> str:
        """
        校验OSS对象Key

        只允许操作本系统按照固定规则生成的对象。
        """
        if not key:
            raise ValueError("OSS对象Key不能为空")

        key = key.strip()

        if not OssUtil.OBJECT_KEY_PATTERN.fullmatch(key):
            raise ValueError("OSS对象Key格式不正确")

        return key

    @staticmethod
    def prepare_upload(user_id: int, file_type: str, suffix: str, *, private: bool = False) -> dict[str, str]:
        """
        预生成OSS对象信息，但不执行上传

        用于先将storage_path写入数据库，再上传OSS，
        避免服务中断后无法追踪已经上传的对象。
        """
        if user_id <= 0:
            raise ValueError("用户ID不正确")

        suffix = OssUtil._normalize_suffix(suffix)

        directory = OssUtil._get_directory(file_type)

        domain = "" if private else OssUtil._get_domain()

        file_name = f"{uuid.uuid4().hex}{suffix}"

        key = f"hidata_ai/users/{user_id}/{directory}/{file_name}"

        # 防止以后修改路径拼接时意外生成非法Key
        OssUtil._validate_object_key(key)

        return {
            "file_name": file_name,
            "key": key,
            "url": "" if private else f"{domain}/{key}",
        }

    @staticmethod
    def upload_prepared_bytes(data: bytes, key: str, *, private: bool = False):
        """
        将二进制内容上传到已经预生成的OSS Key

        调用前应先通过prepare_upload()生成Key，
        并将Key记录到files表。
        """
        if not data:
            raise ValueError("上传文件内容不能为空")

        key = OssUtil._validate_object_key(key)

        return oss_client.put_object(
            oss.models.PutObjectRequest(
                bucket=settings.ALIYUN_OSS_BUCKET, key=key, body=data,
                **({"acl": "private"} if private else {}),
            )
        )

    @staticmethod
    def upload_prepared_stream(
        stream: BinaryIO, key: str, content_length: int, content_type: str | None = None,
        *, private: bool = False
    ):
        """
        将文件流上传到已经生成的OSS Key
        """
        if content_length <= 0:
            raise ValueError("上传文件内容不能为空")

        key = OssUtil._validate_object_key(key)

        return oss_client.put_object(
            oss.models.PutObjectRequest(
                bucket=(settings.ALIYUN_OSS_BUCKET),
                key=key,
                body=stream,
                content_length=content_length,
                content_type=content_type,
                **({"acl": "private"} if private else {}),
            )
        )

    @staticmethod
    def upload_bytes(
        data: bytes, user_id: int, file_type: str, suffix: str, *, private: bool = False
    ) -> dict[str, Any]:
        """
        直接上传二进制文件，并返回真实文件大小
        """
        if not data:
            raise ValueError("上传文件内容不能为空")

        (
            max_file_size,
            _,
        ) = OssUtil._get_remote_download_policy(file_type)

        file_size = len(data)

        if file_size > max_file_size:
            raise ValueError("上传文件超过允许大小")

        options = {"private": True} if private else {}
        upload_info = OssUtil.prepare_upload(
            user_id=user_id, file_type=file_type, suffix=suffix, **options
        )

        try:
            OssUtil.upload_prepared_bytes(data=data, key=upload_info["key"], **options)

        except Exception:
            try:
                OssUtil.delete_object(upload_info["key"])
            except Exception:
                pass

            raise

        return {
            **upload_info,
            "file_size": file_size,
        }

    @staticmethod
    def delete_object(key: str):
        """
        删除OSS对象

        用于：
        - 上传失败后的补偿删除
        - 超时待上传文件的定时清理
        """
        key = OssUtil._validate_object_key(key)

        return oss_client.delete_object(
            oss.models.DeleteObjectRequest(bucket=settings.ALIYUN_OSS_BUCKET, key=key)
        )

    @staticmethod
    def upload_url(
        url: str, user_id: int, file_type: str, suffix: str, *, private: bool = False
    ) -> dict[str, Any]:
        """
        安全下载供应商返回的网络文件，
        并通过临时文件流上传到OSS。

        安全措施：
        - 仅允许HTTPS
        - 禁止访问内网及回环地址
        - 每次重定向重新校验地址
        - 校验Content-Type
        - 限制最大文件大小
        - 不把完整文件一次性载入内存
        """
        current_url = OssUtil._validate_remote_url(url)

        (
            max_file_size,
            allowed_content_types,
        ) = OssUtil._get_remote_download_policy(file_type)

        started_at = time.monotonic()

        for redirect_count in range(OssUtil.MAX_REMOTE_REDIRECTS + 1):
            current_url = OssUtil._validate_remote_url(current_url)

            response = requests.get(
                current_url,
                headers={
                    "Accept": "*/*",
                    "User-Agent": ("AIGC/RemoteFileFetcher"),
                },
                timeout=(
                    OssUtil.REMOTE_CONNECT_TIMEOUT,
                    OssUtil.REMOTE_READ_TIMEOUT,
                ),
                stream=True,
                allow_redirects=False,
            )

            try:
                if response.status_code in OssUtil.REMOTE_REDIRECT_STATUS_CODES:
                    if redirect_count >= OssUtil.MAX_REMOTE_REDIRECTS:
                        raise ValueError("远程文件重定向次数过多")

                    location = response.headers.get("Location")

                    if not location:
                        raise ValueError("远程文件重定向缺少地址")

                    current_url = urljoin(current_url, location)

                    continue

                response.raise_for_status()

                content_type = OssUtil._validate_remote_content_type(
                    content_type=(response.headers.get("Content-Type", "")),
                    allowed_prefixes=(allowed_content_types),
                )

                resolved_suffix = OssUtil.REMOTE_CONTENT_TYPE_SUFFIXES.get(
                    content_type,
                    OssUtil._normalize_suffix(suffix),
                )

                content_length_header = response.headers.get("Content-Length")

                if content_length_header:
                    try:
                        declared_size = int(content_length_header)

                    except ValueError as exc:
                        raise ValueError("远程文件Content-Length格式不正确") from exc

                    if declared_size <= 0:
                        raise ValueError("远程文件内容为空")

                    if declared_size > max_file_size:
                        raise ValueError("远程文件超过允许大小")

                with tempfile.SpooledTemporaryFile(
                    max_size=(OssUtil.REMOTE_SPOOL_MEMORY_SIZE), mode="w+b"
                ) as temporary_file:
                    downloaded_size = 0

                    for chunk in response.iter_content(
                        chunk_size=(OssUtil.REMOTE_DOWNLOAD_CHUNK_SIZE)
                    ):
                        if not chunk:
                            continue

                        if time.monotonic() - started_at > OssUtil.REMOTE_TOTAL_TIMEOUT:
                            raise TimeoutError("远程文件下载总耗时超限")

                        downloaded_size += len(chunk)

                        if downloaded_size > max_file_size:
                            raise ValueError("远程文件超过允许大小")

                        temporary_file.write(chunk)

                    if downloaded_size <= 0:
                        raise ValueError("远程文件内容为空")

                    temporary_file.seek(0)

                    options = {"private": True} if private else {}
                    upload_info = OssUtil.prepare_upload(
                        user_id=user_id,
                        file_type=file_type,
                        suffix=resolved_suffix,
                        **options,
                    )

                    try:
                        OssUtil.upload_prepared_stream(
                            stream=temporary_file,
                            key=upload_info["key"],
                            content_length=(downloaded_size),
                            content_type=content_type,
                            **options,
                        )

                    except Exception:
                        try:
                            OssUtil.delete_object(upload_info["key"])
                        except Exception:
                            pass

                        raise

                    result: dict[str, Any] = {
                        **upload_info,
                        "file_size": (downloaded_size),
                        "mime_type": content_type,
                        "file_ext": resolved_suffix,
                    }

                    return result

            finally:
                response.close()

        raise RuntimeError("远程文件下载流程异常结束")

    @staticmethod
    def upload_base64(
        content: str, user_id: int, file_type: str, suffix: str, *, private: bool = False
    ) -> dict[str, Any]:
        """
        校验、解码Base64内容并上传到OSS。

        支持：
        - 纯Base64
        - data URL格式
        """
        if not isinstance(content, str):
            raise ValueError("Base64内容必须是字符串")

        content = content.strip()

        if not content:
            raise ValueError("Base64内容不能为空")

        if content.startswith("data:"):
            try:
                header, content = content.split(",", 1)

            except ValueError as exc:
                raise ValueError("Base64 data URL格式不正确") from exc

            if ";base64" not in header.lower():
                raise ValueError("data URL不是Base64格式")

        (
            max_file_size,
            _,
        ) = OssUtil._get_remote_download_policy(file_type)

        # Base64解码后的大小约为原字符串的3/4，
        # 先拦截明显超限内容，避免无意义的大内存解码。
        estimated_size = len(content) * 3 // 4

        if estimated_size > (max_file_size + 2):
            raise ValueError("Base64文件超过允许大小")

        try:
            data = base64.b64decode(content, validate=True)

        except (
            binascii.Error,
            ValueError,
        ) as exc:
            raise ValueError("Base64内容格式不正确") from exc

        if not data:
            raise ValueError("Base64文件内容为空")

        if len(data) > max_file_size:
            raise ValueError("Base64文件超过允许大小")

        return OssUtil.upload_bytes(
            data=data, user_id=user_id, file_type=file_type, suffix=suffix, **({"private": True} if private else {})
        )


oss_util = OssUtil()
