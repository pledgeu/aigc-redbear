from __future__ import annotations

import logging
from dataclasses import asdict
from datetime import timedelta
from typing import Any
from uuid import UUID

from django.db import connection, transaction
from django.db.models import F
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.mapper.showcase_mapper import (
    ShowcaseMapper,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.users_mapper import (
    UserMapper,
)
from applications.hidata_backend.hidata_common_backend.src.model.showcase_model import (
    ShowcaseProject,
)
from applications.hidata_backend.hidata_common_backend.src.schema.showcase_schema import (
    SHOWCASE_PROJECT_TYPES,
    ShowcaseModerationRequest,
    ShowcaseProjectType,
    ShowcasePublishRequest,
    ShowcaseRemixRequest,
)
from applications.hidata_backend.hidata_common_backend.src.service.home_template_catalog import (
    get_home_template_source,
)
from applications.hidata_backend.hidata_common_backend.src.service.showcase_adapter import (
    snapshot_sha256,
)
from applications.hidata_backend.hidata_common_backend.src.service.showcase_domain_adapters import (
    default_showcase_adapters,
)
from applications.hidata_backend.hidata_common_backend.src.service.showcase_guard_service import (
    ShowcaseGuardService,
)
from applications.hidata_backend.hidata_common_backend.src.service.showcase_resource_service import (
    ShowcaseResourceService,
)
from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import (
    ShowcaseStorage as OssUtil,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)

logger = logging.getLogger(__name__)


class ShowcaseService:
    """Publish detached project snapshots and serve public gallery cards."""

    PUBLISHER_ROLES = frozenset({"employee", "admin", "super_admin"})

    @staticmethod
    def require_publisher(user_id: int):
        """Require an active employee-level account for publication actions."""
        user = UserMapper.get_user_by_id(user_id)
        if (
            user is None
            or user.status != 1
            or str(user.role or "").strip().lower()
            not in ShowcaseService.PUBLISHER_ROLES
        ):
            raise BusinessException("仅员工账号可以发布作品", 403)
        return user

    @staticmethod
    def _adapter(project_type: str):
        adapter = default_showcase_adapters().get(project_type)
        if adapter is None:
            raise BusinessException(
                message="暂不支持该项目类型发布",
                status_code=422,
            )
        return adapter

    @staticmethod
    def list_owned_projects(
        user_id: int,
        project_type: ShowcaseProjectType | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> dict[str, Any]:
        adapters = default_showcase_adapters()
        selected = (
            [ShowcaseService._adapter(project_type)]
            if project_type
            else list(adapters.values())
        )
        existing = ShowcaseMapper.existing_sources(
            user_id,
            project_type,
        )
        owned_projects = []
        total = 0
        for adapter in selected:
            adapter_offset = offset if project_type else 0
            adapter_limit = limit if project_type else offset + limit
            page = adapter.list_owned_projects(
                user_id,
                adapter_offset,
                adapter_limit,
            )
            total += page.total
            owned_projects.extend(page.items)
        ordered = sorted(
            owned_projects,
            key=lambda item: (
                item.updated_at is not None,
                item.updated_at or "",
            ),
            reverse=True,
        )
        if not project_type:
            ordered = ordered[offset : offset + limit]
        items = []
        for project in ordered:
            published = existing.get((project.project_type, project.source_project_key))
            items.append(
                {
                    "project_type": project.project_type,
                    "source_project_key": project.source_project_key,
                    "title": project.title,
                    "preview_url": project.preview_url,
                    "preview_media_type": project.preview_media_type,
                    "updated_at": project.updated_at,
                    "showcase_public_id": (
                        published.public_id if published is not None else None
                    ),
                    "showcase_status": (
                        published.status if published is not None else None
                    ),
                }
            )
        return {
            "items": items,
            "total": total,
            "offset": offset,
            "limit": limit,
        }

    @staticmethod
    def publish(
        user_id: int,
        request: ShowcasePublishRequest,
        *,
        share: bool = False,
    ) -> dict[str, Any]:
        adapter = ShowcaseService._adapter(request.project_type)
        with transaction.atomic(durable=True):
            # Capture project data and related assets from one database snapshot.
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            captured = adapter.capture_owned_project(
                user_id,
                request.source_project_key,
                **({"share": True, "node_id": request.node_id} if share else {}),
            )
            digest = snapshot_sha256(captured.payload)
            project, _ = ShowcaseMapper.lock_or_create_project(
                user_id=user_id,
                project_type=captured.project_type,
                source_project_key=captured.source_project_key,
                title=captured.title,
                description=request.description,
                category=request.category,
                tags=request.tags,
            )
            metadata = (
                dict(project.metadata) if isinstance(project.metadata, dict) else {}
            )
            if (
                metadata.get("last_publish_idempotency_key") == request.idempotency_key
                and project.current_snapshot_id is not None
            ):
                return ShowcaseService._serialize_project(
                    ShowcaseMapper.get_project(project.id)
                )

            current = project.current_snapshot
            if share:
                metadata.update({"requires_review": True, "share_scope": "node" if request.node_id else "project"})
            if current is not None and current.snapshot_sha256 == digest:
                metadata["last_publish_idempotency_key"] = request.idempotency_key
                project.title = captured.title
                project.description = request.description
                project.category = request.category
                project.tags = request.tags
                project.metadata = metadata
                if share:
                    project.status = "pending"
                    project.published_at = None
                    project.is_featured = False
                    if metadata.get("publication_stage") in {"published", "review_pending"}:
                        metadata["publication_stage"] = "review_pending"
                if metadata.get(
                    "publication_stage"
                ) == "published" and not metadata.get("requires_review"):
                    project.status = "published"
                    project.published_at = timezone.now()
                    project.offline_at = None
                project.save(
                    update_fields=[
                        "title",
                        "description",
                        "category",
                        "tags",
                        "metadata",
                        "status",
                        "is_featured",
                        "published_at",
                        "offline_at",
                        "updated_at",
                    ]
                )
                return ShowcaseService._serialize_project(
                    ShowcaseMapper.get_project(project.id)
                )

            version_no = ShowcaseMapper.next_snapshot_version(project.id)
            snapshot = ShowcaseMapper.create_snapshot(
                project_id=project.id,
                user_id=user_id,
                version_no=version_no,
                source_updated_at=captured.source_updated_at,
                schema_version=captured.schema_version,
                payload=captured.payload,
                digest=digest,
            )
            pending_resources = [asdict(item) for item in captured.resources]
            requires_review = bool(metadata.get("requires_review")) or (
                project.status in {"rejected", "offline"}
            )
            metadata.update(
                {
                    "last_publish_idempotency_key": request.idempotency_key,
                    "publication_stage": (
                        "resources_pending"
                        if pending_resources
                        else ("review_pending" if requires_review else "published")
                    ),
                    "pending_snapshot_id": snapshot.id,
                    "pending_resources": pending_resources,
                    "cover_logical_key": captured.cover_logical_key,
                }
            )
            project.title = captured.title
            project.description = request.description
            project.category = request.category
            project.tags = request.tags
            project.current_snapshot = snapshot
            project.cover_resource = None
            if share:
                project.is_featured = False
            project.metadata = metadata
            if pending_resources or requires_review:
                # Never expose a card whose private resources have not yet
                # been copied into snapshot-owned storage.
                project.status = "pending"
                project.published_at = None
            else:
                project.status = "published"
                project.published_at = timezone.now()
            project.offline_at = None
            project.save(
                update_fields=[
                    "title",
                    "description",
                    "category",
                    "tags",
                    "current_snapshot",
                    "cover_resource",
                    "is_featured",
                    "metadata",
                    "status",
                    "published_at",
                    "offline_at",
                    "updated_at",
                ]
            )
            return ShowcaseService._serialize_project(
                ShowcaseMapper.get_project(project.id)
            )

    @staticmethod
    def list_public_projects(
        *,
        project_type: ShowcaseProjectType | None,
        category: str | None,
        keyword: str | None,
        offset: int,
        limit: int,
    ) -> dict[str, Any]:
        items = ShowcaseMapper.list_public_projects(
            project_type=project_type,
            category=category,
            keyword=keyword,
            offset=offset,
            limit=limit,
        )
        return {
            "items": [ShowcaseService._serialize_card(item) for item in items],
            "total": ShowcaseMapper.count_public_projects(
                project_type=project_type,
                category=category,
                keyword=keyword,
            ),
            "offset": offset,
            "limit": limit,
        }

    @staticmethod
    def get_public_project(public_id: UUID, user_id: int | None = None) -> dict[str, Any]:
        project = ShowcaseMapper.get_public_project(public_id, user_id)
        if project is None:
            raise BusinessException(
                message="广场项目不存在或已下架",
                status_code=404,
            )
        return ShowcaseService._serialize_project(project)

    @staticmethod
    def list_shared_materials(destination, library_name, offset, limit, user_id=None):
        items, total = ShowcaseMapper.list_shared_materials(destination, library_name, offset, limit, user_id)
        return {
            "items": [ShowcaseService._serialize_card(row) for row in items],
            "total": total, "offset": offset, "limit": limit,
        }

    @staticmethod
    def get_home_template(template_key: str) -> dict[str, Any]:
        """Return the immutable publication assigned to one Home card."""
        source = get_home_template_source(template_key)
        if source is None:
            raise BusinessException("一键模板不存在", 404)
        project = ShowcaseMapper.get_public_project_by_source(
            source.owner_account,
            "canvas",
            source.source_project_key,
        )
        if project is None:
            raise BusinessException("一键模板尚未同步，请联系管理员", 503)
        return ShowcaseService._serialize_project(project)

    @staticmethod
    def finalize_publication(
        user_id: int,
        public_id: UUID,
    ) -> dict[str, Any]:
        project_id = ShowcaseResourceService.materialize(user_id, public_id)
        return ShowcaseService._serialize_project(
            ShowcaseMapper.get_project(project_id)
        )

    @staticmethod
    def replay(
        public_id: UUID,
        user_id: int | None = None,
        *, record_view: bool = True,
    ) -> dict[str, Any]:
        project = ShowcaseMapper.get_public_project(public_id, user_id)
        if project is None:
            raise BusinessException("作品广场项目不存在或已下架", 404)
        if user_id is not None and record_view:
            ShowcaseGuardService.record_unique_view(
                user_id,
                project.id,
                project.public_id,
            )
        return ShowcaseService._replay_payload(project)

    @staticmethod
    def admin_replay(user_id, public_id):
        ShowcaseService._require_admin(user_id)
        project = (
            ShowcaseProject.objects.select_related("current_snapshot")
            .filter(public_id=public_id, project_type__in=SHOWCASE_PROJECT_TYPES)
            .first()
        )
        if project is None or project.current_snapshot is None:
            raise BusinessException("作品快照不存在", 404)
        return ShowcaseService._replay_payload(project)

    @staticmethod
    def _replay_payload(project):
        snapshot = project.current_snapshot
        resources = ShowcaseMapper.list_snapshot_resources(snapshot.id)
        return {
            "public_id": project.public_id,
            "project_type": project.project_type,
            "snapshot_version": snapshot.version_no,
            "snapshot_schema_version": snapshot.snapshot_schema_version,
            "snapshot_payload": snapshot.snapshot_payload,
            "resources": [
                {
                    "logical_key": item.logical_key,
                    "resource_role": item.resource_role,
                    "media_type": item.media_type,
                    "mime_type": item.mime_type,
                    "access_url": OssUtil.build_access_url(item.storage_path),
                }
                for item in resources
            ],
            "published_at": project.published_at,
            "readonly": True,
        }

    @staticmethod
    def record_replay_view(public_id: UUID, user_id: int) -> None:
        """Record replay analytics without blocking snapshot delivery."""
        project = ShowcaseMapper.get_public_project(public_id, user_id)
        if project is None:
            return
        ShowcaseGuardService.record_unique_view(
            user_id,
            project.id,
            project.public_id,
        )

    @staticmethod
    def remix(
        target_user_id: int,
        public_id: UUID,
        request: ShowcaseRemixRequest,
    ) -> dict[str, Any]:
        project = ShowcaseMapper.get_public_project(public_id, target_user_id)
        if project is None:
            raise BusinessException("作品广场项目不存在或已下架", 404)
        with transaction.atomic():
            remix, created = ShowcaseMapper.lock_or_create_remix(
                project=project,
                target_user_id=target_user_id,
                idempotency_key=request.idempotency_key,
            )
            if not created and remix.showcase_project_id != project.id:
                raise BusinessException("幂等键已用于另一个作品项目", 409)
            if remix.status == "succeeded":
                return ShowcaseService._serialize_remix(remix)
            if not created and remix.status == "processing":
                return ShowcaseService._serialize_remix(remix)
            remix.status = "processing"
            remix.error_code = None
            remix.error_message = None
            remix.save(
                update_fields=[
                    "status",
                    "error_code",
                    "error_message",
                    "updated_at",
                ]
            )

        copied_keys: list[str] = []
        try:
            with transaction.atomic():
                # Fence recovery/retry while files and the target graph are
                # created. Always clone the snapshot frozen by this request.
                remix = (
                    type(remix)
                    .objects.select_for_update()
                    .select_related("snapshot")
                    .get(id=remix.id)
                )
                if remix.status != "processing":
                    return ShowcaseService._serialize_remix(remix)
                resources = ShowcaseMapper.list_snapshot_resources(remix.snapshot_id)
                resource_file_ids, copied_keys = (
                    ShowcaseResourceService.clone_to_user_files(
                        target_user_id,
                        resources,
                    )
                )
                result = ShowcaseService._adapter(project.project_type).clone_snapshot(
                    target_user_id,
                    remix.snapshot.snapshot_payload,
                    resource_file_ids,
                    request.title,
                )
                remix = type(remix).objects.select_for_update().get(id=remix.id)
                remix.status = "succeeded"
                remix.target_project_key = result.target_project_key
                remix.completed_at = timezone.now()
                remix.save(
                    update_fields=[
                        "status",
                        "target_project_key",
                        "completed_at",
                        "updated_at",
                    ]
                )
                ShowcaseProject.objects.filter(id=project.id).update(
                    remix_count=F("remix_count") + 1
                )
            response = ShowcaseService._serialize_remix(remix)
            response["target_path"] = result.target_path
            return response
        except Exception as exc:
            for key in copied_keys:
                try:
                    OssUtil.delete_object(key)
                except Exception as cleanup_error:  # noqa: BLE001
                    logger.warning(
                        "Failed to clean orphaned remix object %s: %s",
                        key,
                        cleanup_error,
                    )
            with transaction.atomic():
                failed = type(remix).objects.select_for_update().get(id=remix.id)
                failed.status = "failed"
                failed.error_code = "clone_failed"
                failed.error_message = str(exc)[:2000]
                failed.save(
                    update_fields=[
                        "status",
                        "error_code",
                        "error_message",
                        "updated_at",
                    ]
                )
            raise

    @staticmethod
    def _serialize_remix(remix) -> dict[str, Any]:
        key = remix.target_project_key
        return {
            "request_id": remix.request_id,
            "status": remix.status,
            "project_type": remix.target_project_type,
            "target_project_key": remix.target_project_key,
            "target_path": f"/canvas/{key}" if key and remix.target_project_type == "canvas" else None,
        }

    @staticmethod
    def _require_admin(user_id: int):
        from applications.hidata_backend.hidata_common_backend.src.utils.admin_access import can_access_admin
        user = UserMapper.get_user_by_id(user_id)
        if not can_access_admin(user):
            raise BusinessException("仅管理员可操作作品广场审核", 403)
        return user

    @staticmethod
    def list_admin_projects(
        admin_user_id: int,
        *,
        status: str | None,
        project_type: ShowcaseProjectType | None,
        keyword: str | None,
        offset: int,
        limit: int,
    ) -> dict[str, Any]:
        ShowcaseService._require_admin(admin_user_id)
        items = ShowcaseMapper.list_admin_projects(
            status=status,
            project_type=project_type,
            keyword=keyword,
            offset=offset,
            limit=limit,
        )
        return {
            "items": [ShowcaseService._serialize_admin(item) for item in items],
            "total": ShowcaseMapper.count_admin_projects(
                status=status,
                project_type=project_type,
                keyword=keyword,
            ),
            "offset": offset,
            "limit": limit,
        }

    @staticmethod
    def moderate(
        admin_user_id: int,
        public_id: UUID,
        request: ShowcaseModerationRequest,
    ) -> dict[str, Any]:
        ShowcaseService._require_admin(admin_user_id)
        with transaction.atomic():
            project = ShowcaseMapper.get_project_for_moderation(public_id)
            if project is None:
                raise BusinessException("作品广场项目不存在", 404)
            if request.snapshot_version is not None and (
                project.current_snapshot is None
                or project.current_snapshot.version_no != request.snapshot_version
            ):
                raise BusinessException("分享内容已更新，请刷新列表并重新查看快照", 409)
            if request.submission_key is not None and request.submission_key != (project.metadata or {}).get("last_publish_idempotency_key"):
                raise BusinessException("分享已重新提交，请刷新后重新审核", 409)
            now = timezone.now()
            action = request.action
            if action == "approve":
                if project.current_snapshot_id is None:
                    raise BusinessException("作品项目还没有可审核快照", 409)
                stage = (project.metadata or {}).get("publication_stage")
                if stage not in {"published", "review_pending"}:
                    raise BusinessException("作品资源尚未固化完成", 409)
                destination = request.destination or (project.metadata or {}).get("destination", "square")
                library_name = (request.library_name or (project.metadata or {}).get("library_name") or "").strip()
                if destination == "library" and not library_name:
                    raise BusinessException("请选择或填写目标素材库", 422)
                recipient_ids = list(dict.fromkeys(
                    request.recipient_user_ids if request.recipient_user_ids is not None
                    else (project.metadata or {}).get("recipient_user_ids", [])
                )) if destination == "users" else []
                if destination == "users":
                    if not recipient_ids:
                        raise BusinessException("请至少选择一位接收用户", 422)
                    for recipient_id in recipient_ids:
                        recipient = UserMapper.get_user_by_id(recipient_id)
                        if recipient is None or recipient.status != 1:
                            raise BusinessException("接收用户不存在或账号不可用，请重新选择", 422)
                    project.is_featured = False
                project.status = "published"
                project.published_at = project.published_at or now
                project.offline_at = None
            elif action == "reject":
                project.status = "rejected"
                project.is_featured = False
                project.offline_at = now
            elif action == "offline":
                project.status = "offline"
                project.is_featured = False
                project.offline_at = now
            elif action == "feature":
                if (project.metadata or {}).get("destination") == "users":
                    raise BusinessException("指定用户的分享不能设为广场精选", 409)
                if project.status != "published":
                    raise BusinessException("只有已发布作品可以推荐", 409)
                project.is_featured = True
                if request.sort_weight is not None:
                    project.sort_weight = request.sort_weight
            elif action == "unfeature":
                project.is_featured = False

            metadata = dict(project.metadata or {})
            if action == "approve":
                metadata["destination"] = destination
                metadata["recipient_user_ids"] = recipient_ids
                metadata["library_name"] = library_name if destination == "library" else None
                metadata["requires_review"] = False
                metadata["moderation_state"] = "approved"
                metadata["publication_stage"] = "published"
            elif action in {"reject", "offline"}:
                metadata["requires_review"] = True
                metadata["moderation_state"] = action
            audit_log = list(metadata.get("moderation_audit") or [])[-49:]
            audit_log.append(
                {
                    "action": action,
                    "actor_user_id": admin_user_id,
                    "at": now.isoformat(),
                    "note": request.review_note,
                    "destination": metadata.get("destination", "square"),
                    "library_name": metadata.get("library_name"),
                    "recipient_user_ids": metadata.get("recipient_user_ids", []),
                }
            )
            metadata["moderation_audit"] = audit_log
            project.metadata = metadata
            project.reviewed_by_id = admin_user_id
            project.review_note = request.review_note
            project.reviewed_at = now
            project.save(
                update_fields=[
                    "status",
                    "is_featured",
                    "sort_weight",
                    "published_at",
                    "offline_at",
                    "metadata",
                    "reviewed_by",
                    "review_note",
                    "reviewed_at",
                    "updated_at",
                ]
            )
            logger.info(
                "Showcase moderation action=%s public_id=%s admin_user_id=%s",
                action,
                public_id,
                admin_user_id,
            )
            return ShowcaseService._serialize_admin(project)

    @staticmethod
    def recover_stale_remixes(admin_user_id: int) -> dict[str, int]:
        ShowcaseService._require_admin(admin_user_id)
        recovered = ShowcaseMapper.recover_stale_remixes(
            timezone.now() - timedelta(minutes=15)
        )
        logger.warning(
            "Showcase stale remix recovery admin_user_id=%s recovered=%s",
            admin_user_id,
            recovered,
        )
        return {"recovered_remixes": recovered}

    @staticmethod
    def _serialize_admin(project: ShowcaseProject) -> dict[str, Any]:
        result = ShowcaseService._serialize_card(project)
        result.update(
            {
                "snapshot_version": project.current_snapshot.version_no if project.current_snapshot else None,
                "submission_key": (project.metadata or {}).get("last_publish_idempotency_key"),
                "recipient_user_ids": (project.metadata or {}).get("recipient_user_ids", []),
                "review_note": project.review_note,
                "reviewed_by": project.reviewed_by_id,
                "reviewed_at": project.reviewed_at,
                "sort_weight": project.sort_weight,
                "quality_score": (
                    float(project.quality_score)
                    if project.quality_score is not None
                    else None
                ),
                "publication_stage": (project.metadata or {}).get("publication_stage"),
            }
        )
        return result

    @staticmethod
    def _serialize_card(project: ShowcaseProject) -> dict[str, Any]:
        owner = project.owner
        return {
            "public_id": project.public_id,
            "project_type": project.project_type,
            "title": project.title,
            "share_scope": (project.metadata or {}).get("share_scope"),
            "destination": (project.metadata or {}).get("destination", "square"),
            "library_name": (project.metadata or {}).get("library_name"),
            "description": project.description,
            "category": project.category,
            "tags": list(project.tags or []),
            "cover_url": (
                OssUtil.build_access_url(project.cover_resource.storage_path)
                if project.cover_resource is not None
                else None
            ),
            "cover_media_type": (
                project.cover_resource.media_type
                if project.cover_resource is not None
                else None
            ),
            "status": project.status,
            "is_featured": project.is_featured,
            "view_count": project.view_count,
            "like_count": project.like_count,
            "favorite_count": project.favorite_count,
            "remix_count": project.remix_count,
            "published_at": project.published_at,
            "author": {
                "id": owner.id,
                "username": owner.username,
                "avatar_url": owner.avatar_url,
            },
        }

    @staticmethod
    def _serialize_project(project: ShowcaseProject) -> dict[str, Any]:
        result = ShowcaseService._serialize_card(project)
        snapshot = project.current_snapshot
        result.update(
            {
                "snapshot_version": snapshot.version_no,
                "snapshot_schema_version": snapshot.snapshot_schema_version,
                "created_at": project.created_at,
                "updated_at": project.updated_at,
            }
        )
        return result
