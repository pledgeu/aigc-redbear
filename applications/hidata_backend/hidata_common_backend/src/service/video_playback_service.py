"""Prepare browser-compatible video copies without replacing source media."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from types import SimpleNamespace
from uuid import NAMESPACE_URL, uuid5

MAX_BYTES = 200 * 1024 * 1024
VERSION = 1


def playback_record(record):
    """Use only a verified derivative of this owned, unchanged source."""
    metadata = getattr(record, "metadata", None)
    if record.file_type != "video" or not isinstance(metadata, dict):
        return record
    preview = metadata.get("browser_playback")
    if not isinstance(preview, dict):
        return record
    key = preview.get("key")
    if (record.storage_type != "oss" or preview.get("version") != VERSION
            or preview.get("source_key") != record.storage_path
            or preview.get("source_checksum") != record.checksum
            or preview.get("source_size") != record.file_size
            or preview.get("codec") != "h264" or preview.get("pixel_format") != "yuv420p"
            or not isinstance(preview.get("size"), int) or not 0 < preview["size"] <= MAX_BYTES
            or not isinstance(key, str)
            or not re.fullmatch(rf"hidata_ai/users/{record.user_id}/videos/[a-f0-9]{{32}}\.mp4", key)):
        return record
    return SimpleNamespace(**{
        **record.__dict__, "storage_path": key, "public_url": None,
        "file_size": preview["size"], "mime_type": "video/mp4", "file_ext": ".mp4",
    })


def _binary(name):
    path = shutil.which(name)
    if not path:
        raise ValueError(f"Video playback preparation requires {name}")
    return path


def _probe(path):
    result = subprocess.run([
        _binary("ffprobe"), "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path),
    ], capture_output=True, check=True, timeout=20)
    return json.loads(result.stdout)


def _video(probe):
    return next((s for s in probe.get("streams", []) if s.get("codec_type") == "video"
                 and not s.get("disposition", {}).get("attached_pic")), None)


def encode_preview(source: Path, target: Path):
    """Return checked H.264/AAC metadata, or None if the source is portable."""
    probe = _probe(source)
    video = _video(probe)
    if not video:
        raise ValueError("Video has no picture stream")
    audio = [s for s in probe.get("streams", []) if s.get("codec_type") == "audio"]
    if (video.get("codec_name") == "h264" and video.get("pix_fmt") in {"yuv420p", "yuvj420p"}
            and all(s.get("codec_name") == "aac" for s in audio)
            and "mp4" in probe.get("format", {}).get("format_name", "")):
        return None
    # Keep the full frame and timestamps. The 1920px playback copy avoids
    # device-specific 4K decoder limits; generation/download use the source.
    subprocess.run([
        _binary("ffmpeg"), "-v", "error", "-nostdin", "-y", "-threads", "2", "-i", str(source),
        "-map", "0:V:0", "-map", "0:a:0?", "-map_metadata", "-1", "-sn", "-dn",
        "-vf", "scale=w='min(1920,iw)':h='min(1920,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2:out_range=tv",
        "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-color_range", "tv", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-fs", str(MAX_BYTES), str(target),
    ], capture_output=True, check=True, timeout=90)
    checked = _probe(target)
    output = _video(checked)
    if not output or output.get("codec_name") != "h264" or output.get("pix_fmt") != "yuv420p":
        raise ValueError("Browser playback output has no compatible picture stream")
    source_duration = float(probe.get("format", {}).get("duration", 0))
    target_duration = float(checked.get("format", {}).get("duration", 0))
    if source_duration <= 0 or abs(source_duration - target_duration) > max(.15, source_duration * .001):
        raise ValueError("Browser playback output duration changed")
    if bool(audio) != any(s.get("codec_type") == "audio" for s in checked.get("streams", [])):
        raise ValueError("Browser playback output lost its audio")
    size = target.stat().st_size
    if not 0 < size < MAX_BYTES:
        raise ValueError("Browser playback output exceeds size limit")
    return {"codec": "h264", "pixel_format": "yuv420p", "size": size,
            "width": output["width"], "height": output["height"], "duration": target_duration}


def _download_source(record, target):
    import alibabacloud_oss_v2 as oss
    from ..config.oss_client import oss_client
    from ..config.settings import settings
    from ..utils.oss_util import oss_util

    key = oss_util._validate_object_key(record.storage_path)
    if not key.startswith(f"hidata_ai/users/{record.user_id}/videos/"):
        raise ValueError("Unexpected video owner")
    body = oss_client.get_object(oss.models.GetObjectRequest(
        bucket=settings.ALIYUN_OSS_BUCKET, key=key,
    )).body
    try:
        digest = hashlib.sha256()
        with target.open("wb") as output:
            for chunk in body.iter_bytes():
                if output.tell() + len(chunk) > record.file_size:
                    raise ValueError("Unexpected source length")
                digest.update(chunk)
                output.write(chunk)
        if digest.hexdigest() != record.checksum:
            raise ValueError("Video checksum mismatch")
    finally:
        body.close()


def prepare_video_preview(record, stream, *, claim=None):
    """Workers use the immutable OSS source. Legacy repairs supply a stream."""
    if record.file_type != "video" or record.storage_type != "oss":
        return None
    if playback_record(record) is not record:
        return record.metadata["browser_playback"]
    if not record.user_id or not 0 < (record.file_size or 0) <= MAX_BYTES:
        raise ValueError("Video exceeds playback preparation limit")
    identity = (record.storage_path, record.checksum, record.file_size)
    preview = None
    with tempfile.TemporaryDirectory(prefix="hidata-playback-") as directory:
        source, target = Path(directory) / "source", Path(directory) / "playback.mp4"
        if stream is None:
            _download_source(record, source)
        else:
            position = stream.tell()
            try:
                stream.seek(0)
                with source.open("wb") as output:
                    while chunk := stream.read(1024 * 1024):
                        if output.tell() + len(chunk) > record.file_size:
                            raise ValueError("Video source size changed")
                        output.write(chunk)
            finally:
                stream.seek(position)
        if source.stat().st_size != record.file_size:
            raise ValueError("Video source is incomplete")
        info = encode_preview(source, target)
        if info is not None:
            from ..utils.oss_util import oss_util
            name = uuid5(NAMESPACE_URL, f"hidata-playback-v{VERSION}:{record.id}:{identity}").hex
            key = f"hidata_ai/users/{record.user_id}/videos/{name}.mp4"
            preview = {**info, "version": VERSION, "source_key": identity[0],
                       "source_checksum": identity[1], "source_size": identity[2], "key": key}
            with target.open("rb") as output:
                oss_util.upload_prepared_stream(output, key, info["size"], "video/mp4")
    if preview is None and claim is None:
        return None
    from ..model.files_model import File
    from django.db import close_old_connections, transaction
    close_old_connections()
    with transaction.atomic():
        current = File.objects.select_for_update().get(id=record.id, user_id=record.user_id, status=1)
        if (current.storage_path, current.checksum, current.file_size) != identity:
            raise ValueError("Video source changed while preparing playback")
        metadata = dict(current.metadata or {})
        if claim is not None and metadata.get("playback_job") != claim:
            raise ValueError("Preview lease replaced")
        metadata.pop("playback_job", None)
        if preview is not None:
            metadata["browser_playback"] = preview
        current.metadata = metadata
        current.save(update_fields=["metadata"])
        record.metadata = metadata
    return preview
