from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from applications.hidata_backend.hidata_common_backend.src.service.generation_policy import (
    GENERATION_FILE_TYPE_EXTENSIONS,
    GENERATION_MIME_TYPES,
)


def safe_output_suffix(
    file_type: str,
    source_url: str | None = None,
    fallback_suffix: str | None = None,
    *,
    file_type_extensions: dict[str, set[str]] = GENERATION_FILE_TYPE_EXTENSIONS,
) -> str:
    """Return an allowlisted suffix for a generated media output."""
    suffix = ""
    if source_url:
        suffix = Path(urlparse(source_url).path).suffix.lower()

    allowed_extensions = file_type_extensions[file_type]
    if suffix in allowed_extensions:
        return suffix

    if fallback_suffix:
        normalized_fallback = fallback_suffix.strip().lower()
        if not normalized_fallback.startswith("."):
            normalized_fallback = f".{normalized_fallback}"
        if normalized_fallback in allowed_extensions:
            return normalized_fallback

    return {
        "image": ".png",
        "video": ".mp4",
        "audio": ".mp3",
    }[file_type]


def extract_video_duration(
    video: dict[str, Any],
    usage: dict[str, Any],
    provider_metadata: dict[str, Any],
) -> float | None:
    """Resolve the first valid positive duration reported by a provider."""
    candidates = [
        video.get("duration"),
        usage.get("output_video_duration"),
        usage.get("video_duration"),
        provider_metadata.get("duration"),
    ]
    for value in candidates:
        if value is None or isinstance(value, bool):
            continue
        try:
            duration = float(value)
        except (TypeError, ValueError):
            continue
        if duration > 0:
            return duration
    return None


def sanitize_output_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    """Remove large payloads and temporary provider URLs before storage."""
    blocked_keys = {
        "base64",
        "b64_json",
        "url",
        "video_url",
        "file_url",
        "last_frame_url",
        "audio_url",
    }
    return {key: value for key, value in metadata.items() if key not in blocked_keys}


def normalize_uploaded_file_size(value: Any) -> int | None:
    """Accept only a positive integer reported by the OSS adapter."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def resolve_uploaded_mime_type(
    reported_mime_type: Any,
    suffix: str,
    *,
    mime_types: dict[str, str] = GENERATION_MIME_TYPES,
) -> str | None:
    """Trust only known media MIME values, otherwise infer by suffix."""
    allowed_mime_types = set(mime_types.values())
    if isinstance(reported_mime_type, str):
        normalized = reported_mime_type.strip().lower()
        if normalized in allowed_mime_types:
            return normalized
    return mime_types.get(suffix)
