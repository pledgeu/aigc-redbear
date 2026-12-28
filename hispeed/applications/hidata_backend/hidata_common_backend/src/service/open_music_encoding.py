"""Deliver the requested MP3 encoding when a Suno channel ignores it."""
import base64
import json
from pathlib import Path
import subprocess
import time
from urllib.parse import urljoin

from applications.hidata_backend.shared.media.runtime import media_executable
from applications.hidata_backend.shared.providers.open_runtime_protocol import PROTOCOL
from applications.shared.public_media import media_chunks, media_response
from ..utils.exception import BusinessException
from ..utils.oss_util import OssUtil


MAX_BYTES = 64 * 1024 * 1024
MAX_SECONDS = 1800
OPTIONS = {"sample_rate": ("44100", "48000"), "bitrate": ("128000", "192000", "256000")}


def requested_mp3(runtime, supplied, resolved):
    # The supplier catalog injects both defaults. Only an explicit request
    # justifies potentially re-encoding an already lossy source.
    if (not runtime or runtime.protocol != PROTOCOL or runtime.upstream_model != "music"
            or resolved.get("operation", "generate") != "generate"
            or resolved.get("output_format", "mp3") != "mp3"):
        return None
    requested = {key: supplied[key] for key in OPTIONS if key in supplied}
    if not requested:
        return None
    if any(value not in OPTIONS[key] for key, value in requested.items()):
        raise ValueError("不支持的 MP3 采样率或码率")
    try:
        media_executable("ffprobe")
        media_executable("ffmpeg")
    except ValueError:
        raise BusinessException("音频编码服务暂不可用，未提交付费任务", 503) from None
    return {k: int(v) for k, v in requested.items()}


def _download(url, stream):
    deadline = time.monotonic() + 90
    for _ in range(OssUtil.MAX_REMOTE_REDIRECTS + 1):
        with media_response("GET", url, deadline=deadline, connect_timeout=5, read_timeout=20,
                            upgrade_http=True) as response:
            if response.status in OssUtil.REMOTE_REDIRECT_STATUS_CODES and response.headers.get("Location"):
                url = urljoin(url, response.headers["Location"])
                continue
            if response.status != 200:
                raise ValueError("音乐文件下载失败")
            OssUtil._validate_remote_content_type(response.headers.get("Content-Type", ""), ("audio/",))
            declared = response.headers.get("Content-Length")
            if declared is not None and not 0 < int(declared) <= MAX_BYTES:
                raise ValueError("音乐文件大小无效")
            for chunk in media_chunks(response, 65536):
                if stream.tell() + len(chunk) > MAX_BYTES or time.monotonic() > deadline:
                    raise ValueError("音乐文件下载超限")
                stream.write(chunk)
            return
    raise ValueError("音乐文件重定向过多")


def _source(audio, path):
    url = audio.get("url") or audio.get("audio_url")
    with path.open("xb") as stream:
        if url:
            _download(url, stream)
        else:
            content = audio.get("base64") or audio.get("b64_json")
            if not isinstance(content, str) or len(content) > 4 * ((MAX_BYTES + 2) // 3) + 128:
                raise ValueError("音乐文件内容无效")
            if content.startswith("data:"):
                header, content = content.split(",", 1)
                if not header.lower().endswith(";base64"):
                    raise ValueError("音乐文件编码无效")
            stream.write(base64.b64decode(content, validate=True))


def _input(path):
    # Force the MP3 demuxer. In particular, no URLs, playlist probing or
    # supplier-controlled filenames are passed to either executable.
    return ["-protocol_whitelist", "file", "-f", "mp3", "-i", str(path)]


def _probe(path):
    if not 0 < path.stat().st_size < MAX_BYTES:
        raise ValueError("音乐文件为空或过大")
    data = subprocess.run([
        media_executable("ffprobe"), "-v", "error", *_input(path), "-select_streams", "a:0",
        "-show_entries", "stream=codec_name,sample_rate,bit_rate,duration", "-of", "json",
    ], check=True, timeout=10, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    track, = json.loads(data.stdout)["streams"]
    duration = float(track["duration"])
    if track["codec_name"] != "mp3" or not 0 < duration <= MAX_SECONDS:
        raise ValueError("音乐文件格式或时长不符合要求")
    return {"sample_rate": int(track["sample_rate"]), "bitrate": int(track["bit_rate"]), "duration": duration}


def _encode(source, target, requested):
    before = _probe(source)
    if all(before[k] == v for k, v in requested.items()):
        return source, {**before, "transcoded": False}
    # Preserve the original sample rate when only the bitrate was supplied.
    # A resampled VBR source uses the closest legal MPEG-1 Layer III bitrate.
    rate = requested.get("sample_rate", before["sample_rate"])
    bitrate = requested.get("bitrate") or min(
        (32000, 40000, 48000, 56000, 64000, 80000, 96000, 112000, 128000, 160000, 192000, 224000, 256000, 320000),
        key=lambda b: abs(b - before["bitrate"]),
    )
    subprocess.run([
        media_executable("ffmpeg"), "-v", "error", "-nostdin", "-n", "-xerror", "-threads", "1",
        *_input(source), "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1",
        "-c:a", "libmp3lame", "-ar", str(rate), "-b:a", str(bitrate), "-threads", "1",
        "-fs", str(MAX_BYTES), "-f", "mp3", str(target),
    ], check=True, timeout=90, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    after = _probe(target)
    if (any(after[k] != v for k, v in requested.items())
            or abs(before["duration"] - after["duration"]) > 0.2):
        raise ValueError("音乐编码或时长复核失败")
    return target, {**after, "transcoded": True}


def prepare_tracks(result, requested, directory):
    tracks = result.get("audios")
    if not isinstance(tracks, list) or not 1 <= len(tracks) <= 4:
        raise ValueError("音乐输出数量无效")
    outputs = []
    for i, audio in enumerate(tracks):
        source = Path(directory) / f"source-{i}.mp3"
        target = Path(directory) / f"output-{i}.mp3"
        _source(audio, source)
        outputs.append(_encode(source, target, requested))
        if outputs[-1][0] != source:
            source.unlink()
    return outputs
