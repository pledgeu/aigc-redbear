from __future__ import annotations

import hashlib
from copy import deepcopy
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urlparse

from applications.hidata_backend.hidata_common_backend.src.service.showcase_adapter import (
    ShowcaseSnapshotResourceSpec,
    detach_snapshot_payload,
)
from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import (
    ShowcaseStorage as OssUtil,
    extract_client_file_id,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)

_MEDIA_FIELD_MARKERS = (
    "audio",
    "cdn",
    "cover",
    "file",
    "image",
    "media",
    "reference",
    "src",
    "thumbnail",
    "url",
    "video",
)
_OWNER_FIELDS = {
    "created_by",
    "owner_id",
    "owner_user_id",
    "user_id",
}
_PROVIDER_ALIAS_FIELDS = {
    "local_url",
    "provider_url",
    "remote_audio_url",
    "remote_image_url",
    "remote_video_url",
}
_PERSISTED_ALIAS_FIELDS = {
    "audio_url",
    "image_url",
    "oss_url",
    "output_url",
    "outputurl",
    "video_url",
}


def _is_media_value(value: str) -> bool:
    normalized = value.strip().lower()
    return normalized.startswith(
        (
            "http://",
            "https://",
            "/api/upload/",
            "asset://",
        )
    )


def _resource_role(field_name: str) -> str:
    normalized = field_name.lower()
    for role in ("cover", "video", "audio", "thumbnail", "image"):
        if role in normalized:
            return role
    return "file"


def _media_type(role: str) -> str | None:
    if role in {"image", "thumbnail", "cover"}:
        return "image"
    if role in {"video", "audio"}:
        return role
    return None


_MEDIA_SUFFIX_TYPES = {
    ".jpg": "image",
    ".jpeg": "image",
    ".png": "image",
    ".webp": "image",
    ".gif": "image",
    ".mp4": "video",
    ".webm": "video",
    ".mov": "video",
    ".mp3": "audio",
    ".wav": "audio",
    ".ogg": "audio",
    ".m4a": "audio",
}


def _value_media_type(field_name: str, value: str) -> str | None:
    role_type = _media_type(_resource_role(field_name))
    if role_type is not None:
        return role_type
    suffix = PurePosixPath(urlparse(value).path).suffix.lower()
    return _MEDIA_SUFFIX_TYPES.get(suffix)


def _managed_media_identity(value: str) -> str | None:
    file_id = extract_client_file_id(value)
    if file_id is not None:
        return f"file:{file_id}"
    object_key = OssUtil.extract_managed_object_key(value)
    if object_key:
        return f"oss:{object_key}"
    return None


def _collect_managed_media_aliases(payload: Any) -> dict[str, str]:
    """Map provider URLs to a sibling persisted media URL.

    Historical Canvas nodes keep both the provider response URL and the OSS
    URL persisted by the application. They describe one output, not two resources. An
    alias is accepted only when the same object contains exactly one managed
    resource of the same media type, so an arbitrary external URL can never
    become publishable merely because it appears somewhere in the project.
    """

    aliases: dict[str, str] = {}

    def visit(value: Any) -> None:
        if isinstance(value, list):
            for item in value:
                visit(item)
            return
        if not isinstance(value, dict):
            return

        managed_by_type: dict[str, set[str]] = {}
        persisted_alias_fields: dict[
            str,
            dict[str, set[str]],
        ] = {}
        external: list[tuple[str, str]] = []
        for key, item in value.items():
            if not isinstance(item, str) or not _is_media_value(item):
                continue
            media_type = _value_media_type(str(key), item)
            if media_type is None:
                continue
            if _managed_media_identity(item):
                managed_by_type.setdefault(media_type, set()).add(item)
            elif str(key).lower() in _PROVIDER_ALIAS_FIELDS:
                external.append((item, media_type))
            elif str(key).lower() in _PERSISTED_ALIAS_FIELDS:
                (
                    persisted_alias_fields.setdefault(media_type, {})
                    .setdefault(item, set())
                    .add(str(key).lower())
                )

        # Legacy Canvas results sometimes retain the final OSS URL in two
        # sibling output fields even when the deployment domain no longer
        # matches the current OSS configuration. Requiring two distinct,
        # explicitly persisted fields avoids treating a lone arbitrary URL as
        # trusted while still collapsing its provider aliases.
        for media_type, candidates in persisted_alias_fields.items():
            for candidate, field_names in candidates.items():
                if len(field_names) >= 2:
                    managed_by_type.setdefault(media_type, set()).add(candidate)

        for external_url, media_type in external:
            candidates = managed_by_type.get(media_type, set())
            managed_identities = {
                _managed_media_identity(candidate) for candidate in candidates
            }
            if len(managed_identities) == 1 and candidates:
                aliases[external_url] = next(iter(candidates))

        for item in value.values():
            visit(item)

    visit(payload)
    return aliases


def detach_project_media(
    payload: dict[str, Any],
) -> tuple[dict[str, Any], tuple[ShowcaseSnapshotResourceSpec, ...]]:
    """Replace owned media references with stable snapshot logical keys."""

    aliases = _collect_managed_media_aliases(payload)
    resources: dict[str, ShowcaseSnapshotResourceSpec] = {}

    def logical_key(identity: str, label: str) -> str:
        digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]
        return f"{label}-{digest}"

    def visit(value: Any, path: tuple[str, ...], field_name: str) -> Any:
        normalized_field = field_name.lower()
        if normalized_field in _OWNER_FIELDS:
            return None

        media_field = any(marker in normalized_field for marker in _MEDIA_FIELD_MARKERS)
        if isinstance(value, str) and media_field and _is_media_value(value):
            canonical_value = aliases.get(value, value)
            source_file_id = extract_client_file_id(canonical_value)
            identity = (
                _managed_media_identity(canonical_value) or f"url:{canonical_value}"
            )
            role = _resource_role(field_name)
            media_type = _value_media_type(field_name, canonical_value)
            existing = resources.get(identity)
            key = (
                existing.logical_key
                if existing is not None
                else logical_key(identity, media_type or role)
            )
            if existing is None or (
                existing.media_type is None and media_type is not None
            ):
                resources[identity] = ShowcaseSnapshotResourceSpec(
                    logical_key=key,
                    resource_role=(media_type or role),
                    source_file_id=source_file_id,
                    source_url=canonical_value,
                    media_type=media_type,
                    metadata={"snapshot_path": list(path)},
                )
            return f"showcase-resource://{key}"

        if type(value) is int and (
            normalized_field.endswith("file_id") or normalized_field.endswith("fileid")
        ):
            identity = f"file:{value}"
            key = (
                resources[identity].logical_key
                if identity in resources
                else logical_key(identity, "file")
            )
            if identity not in resources:
                resources[identity] = ShowcaseSnapshotResourceSpec(
                    logical_key=key,
                    resource_role="file",
                    source_file_id=value,
                    metadata={"snapshot_path": list(path)},
                )
            return f"showcase-resource://{key}"

        if isinstance(value, list):
            return [
                visit(item, (*path, str(index)), field_name)
                for index, item in enumerate(value)
            ]
        if isinstance(value, dict):
            return {
                key: visit(
                    item,
                    (*path, str(key)),
                    (
                        f"{value.get('type')}_{key}"
                        if (
                            str(key).lower() in {"outputurl", "url"}
                            and isinstance(value.get("type"), str)
                        )
                        else str(key)
                    ),
                )
                for key, item in value.items()
                if str(key).lower()
                not in {
                    "password",
                    "password_hash",
                    "secret",
                    "api_key",
                    "apikey",
                    "access_token",
                    "refresh_token",
                    "authorization",
                    "credentials",
                    "private_key",
                }
            }
        return value

    sanitized = visit(deepcopy(payload), (), "project")
    if not isinstance(sanitized, dict):
        raise TypeError("作品项目快照必须是JSON对象")
    return detach_snapshot_payload(sanitized), tuple(resources.values())


def restore_snapshot_resources(
    value: Any,
    resource_file_ids: dict[str, int],
) -> Any:
    """Replace immutable snapshot handles with the target user's file URLs."""
    if isinstance(value, str) and value.startswith("showcase-resource://"):
        logical_key = value.removeprefix("showcase-resource://")
        file_id = resource_file_ids.get(logical_key)
        if file_id is None:
            raise BusinessException("做同款所需的快照资源不完整", 409)
        return f"/api/upload/content/{file_id}"
    if isinstance(value, list):
        return [restore_snapshot_resources(item, resource_file_ids) for item in value]
    if isinstance(value, dict):
        return {
            key: (
                resource_file_ids[item.removeprefix("showcase-resource://")]
                if isinstance(item, str)
                and item.startswith("showcase-resource://")
                and (
                    str(key).lower().endswith("file_id")
                    or str(key).lower().endswith("fileid")
                )
                else restore_snapshot_resources(item, resource_file_ids)
            )
            for key, item in value.items()
            if key not in _OWNER_FIELDS
        }
    return value
