from __future__ import annotations

import logging
from pathlib import PurePosixPath
from typing import Any

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.mapper.files_mapper import (
    FileMapper,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.showcase_mapper import (
    ShowcaseMapper,
)
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.model.showcase_model import (
    ShowcaseSnapshotResource,
)
from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import (
    ShowcaseStorage as OssUtil,
    extract_client_file_id,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)

logger = logging.getLogger(__name__)


class ShowcaseResourceService:
    """Copy gallery media without trusting URLs supplied by a client."""

    @staticmethod
    def _file_type(media_type: str | None, mime_type: str | None) -> str:
        value = str(media_type or "").lower()
        mime = str(mime_type or "").lower()
        if value in {"image", "video", "audio", "document"}:
            return value
        for candidate in ("image", "video", "audio"):
            if mime.startswith(f"{candidate}/"):
                return candidate
        return "document" if mime == "application/pdf" else "other"

    @staticmethod
    def _suffix(file_record: File) -> str:
        suffix = str(file_record.file_ext or "").strip().lower()
        if suffix and not suffix.startswith("."):
            suffix = f".{suffix}"
        if not suffix:
            suffix = PurePosixPath(str(file_record.storage_path)).suffix.lower()
        return suffix or ".bin"

    @staticmethod
    def _resolve_owned_file(
        owner_user_id: int,
        spec: dict[str, Any],
    ) -> File:
        source_url = str(spec.get("source_url") or "").strip() or None
        source_file_id = spec.get("source_file_id")
        if not source_file_id:
            source_file_id = extract_client_file_id(source_url)
        query = File.objects.filter(user_id=owner_user_id, status=1)
        if source_file_id:
            record = query.filter(id=int(source_file_id)).first()
        else:
            managed_key = OssUtil.extract_managed_object_key(source_url)
            if not managed_key:
                raise BusinessException(
                    message="作品项目包含未归属发布者的外部资源",
                    status_code=422,
                )
            record = query.filter(
                Q(storage_path=managed_key) | Q(public_url=source_url)
            ).first()
        if record is None:
            raise BusinessException(
                message="作品项目资源不存在或不属于发布者",
                status_code=422,
            )
        if record.storage_type != "oss":
            raise BusinessException(
                message="作品广场目前只支持已持久化到OSS的项目资源",
                status_code=422,
            )
        source_key = OssUtil.extract_managed_object_key(record.storage_path)
        if not source_key or not OssUtil.TENANT_OBJECT_KEY_PATTERN.fullmatch(
            source_key
        ):
            raise BusinessException(
                message="作品项目资源存储路径不受系统管理",
                status_code=422,
            )
        return record

    @staticmethod
    def materialize(
        owner_user_id: int,
        public_id: Any,
    ):
        """Finish a pending publication and return the locked project id."""
        with transaction.atomic():
            project = ShowcaseMapper.get_owned_project_for_update(
                owner_user_id,
                public_id,
            )
            if project is None:
                raise BusinessException("作品广场项目不存在或无权操作", 404)
            snapshot = project.current_snapshot
            if snapshot is None:
                raise BusinessException("作品项目快照不存在", 409)
            metadata = dict(project.metadata or {})
            specs = list(metadata.get("pending_resources") or [])
            snapshot_id = snapshot.id
            existing = ShowcaseMapper.list_snapshot_resources(snapshot_id)
            if "pending_resources" not in metadata and metadata.get(
                "publication_stage"
            ) in {"published", "review_pending"}:
                return project.id
            if project.status == "published" and len(existing) >= len(specs):
                return project.id

        existing_keys = {item.logical_key for item in existing}
        copied_keys: list[str] = []
        new_resources: list[ShowcaseSnapshotResource] = []
        try:
            for spec in specs:
                logical_key = str(spec.get("logical_key") or "")
                if not logical_key or logical_key in existing_keys:
                    continue
                source = ShowcaseResourceService._resolve_owned_file(
                    owner_user_id,
                    spec,
                )
                file_type = ShowcaseResourceService._file_type(
                    spec.get("media_type") or source.file_type,
                    source.mime_type,
                )
                upload = OssUtil.prepare_showcase_upload(
                    snapshot_id,
                    file_type,
                    ShowcaseResourceService._suffix(source),
                )
                source_key = OssUtil.extract_managed_object_key(source.storage_path)
                OssUtil.copy_object(source_key, upload["key"], source.mime_type)
                copied_keys.append(upload["key"])
                new_resources.append(
                    ShowcaseSnapshotResource(
                        snapshot_id=snapshot_id,
                        logical_key=logical_key,
                        resource_role=str(spec.get("resource_role") or "attachment"),
                        media_type=spec.get("media_type") or source.file_type,
                        mime_type=source.mime_type,
                        file_ext=source.file_ext,
                        file_size=source.file_size,
                        storage_type="oss",
                        storage_path=upload["key"],
                        checksum=source.checksum,
                        source_file_id=source.id,
                        metadata={
                            **(spec.get("metadata") or {}),
                            "materialized_from_owner": owner_user_id,
                        },
                    )
                )

            with transaction.atomic():
                project = ShowcaseMapper.get_owned_project_for_update(
                    owner_user_id,
                    public_id,
                )
                if project is None or project.current_snapshot_id != snapshot_id:
                    raise BusinessException("作品项目已产生新的发布快照，请重试", 409)
                if new_resources:
                    ShowcaseMapper.create_snapshot_resources(new_resources)
                all_resources = ShowcaseMapper.list_snapshot_resources(snapshot_id)
                if len(all_resources) != len(specs):
                    raise BusinessException("作品快照资源固化不完整", 409)
                by_key = {item.logical_key: item for item in all_resources}
                cover_key = (project.metadata or {}).get("cover_logical_key")
                project.cover_resource = by_key.get(cover_key)
                metadata = dict(project.metadata or {})
                requires_review = bool(metadata.get("requires_review"))
                metadata["publication_stage"] = (
                    "review_pending" if requires_review else "published"
                )
                metadata.pop("pending_resources", None)
                metadata.pop("pending_snapshot_id", None)
                project.metadata = metadata
                project.status = "pending" if requires_review else "published"
                project.published_at = None if requires_review else timezone.now()
                if not requires_review:
                    project.offline_at = None
                project.save(
                    update_fields=[
                        "cover_resource",
                        "metadata",
                        "status",
                        "published_at",
                        "offline_at",
                        "updated_at",
                    ]
                )
                return project.id
        except Exception:
            for key in copied_keys:
                try:
                    OssUtil.delete_object(key)
                except Exception as cleanup_error:  # noqa: BLE001
                    logger.warning(
                        "Failed to clean orphaned showcase object %s: %s",
                        key,
                        cleanup_error,
                    )
            raise

    @staticmethod
    def clone_to_user_files(
        target_user_id: int,
        resources: list[ShowcaseSnapshotResource],
    ) -> tuple[dict[str, int], list[str]]:
        """Copy immutable resources into the remixing user's own namespace."""
        prepared: list[tuple[ShowcaseSnapshotResource, dict[str, Any]]] = []
        copied_keys: list[str] = []
        try:
            for resource in resources:
                file_type = ShowcaseResourceService._file_type(
                    resource.media_type,
                    resource.mime_type,
                )
                suffix = str(resource.file_ext or "").strip() or ".bin"
                upload = OssUtil.prepare_upload(target_user_id, file_type, suffix)
                OssUtil.copy_object(
                    resource.storage_path,
                    upload["key"],
                    resource.mime_type,
                )
                copied_keys.append(upload["key"])
                prepared.append((resource, upload))
            result: dict[str, int] = {}
            for resource, upload in prepared:
                record = FileMapper.create_file(File(
                    user_id=target_user_id,
                    file_name=upload["file_name"],
                    original_name=upload["file_name"],
                    file_type=ShowcaseResourceService._file_type(
                        resource.media_type,
                        resource.mime_type,
                    ),
                    mime_type=resource.mime_type,
                    file_ext=resource.file_ext,
                    file_size=resource.file_size,
                    storage_type="oss",
                    storage_path=upload["key"],
                    public_url=None,
                    checksum=resource.checksum,
                    metadata={
                        "source": "showcase_remix",
                        "snapshot_resource_id": resource.id,
                    },
                    status=1,
                ))
                result[resource.logical_key] = record.id
            return result, copied_keys
        except Exception:
            for key in copied_keys:
                try:
                    OssUtil.delete_object(key)
                except Exception as cleanup_error:  # noqa: BLE001
                    logger.warning(
                        "Failed to clean orphaned remix object %s: %s",
                        key,
                        cleanup_error,
                    )
            raise
