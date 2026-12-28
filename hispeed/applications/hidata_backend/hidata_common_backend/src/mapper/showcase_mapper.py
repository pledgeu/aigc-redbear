from __future__ import annotations

from typing import Any

from django.db.models import Max, Q
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.model.showcase_model import (
    ShowcaseProject,
    ShowcaseProjectRemix,
    ShowcaseProjectSnapshot,
    ShowcaseSnapshotResource,
)
from applications.hidata_backend.hidata_common_backend.src.schema.showcase_schema import (
    SHOWCASE_PROJECT_TYPES,
)


class ShowcaseMapper:
    """Database access for gallery cards and immutable snapshots."""

    @staticmethod
    def existing_sources(
        user_id: int,
        project_type: str | None = None,
    ) -> dict[tuple[str, str], ShowcaseProject]:
        query = ShowcaseProject.objects.filter(
            owner_id=user_id, project_type__in=SHOWCASE_PROJECT_TYPES
        )
        if project_type:
            query = query.filter(project_type=project_type)
        return {
            (item.project_type, item.source_project_key): item
            for item in query.only(
                "id",
                "public_id",
                "project_type",
                "source_project_key",
            )
        }

    @staticmethod
    def lock_or_create_project(
        *,
        user_id: int,
        project_type: str,
        source_project_key: str,
        title: str,
        description: str | None,
        category: str | None,
        tags: list[str],
    ) -> tuple[ShowcaseProject, bool]:
        return ShowcaseProject.objects.select_for_update().get_or_create(
            owner_id=user_id,
            project_type=project_type,
            source_project_key=source_project_key,
            defaults={
                "title": title,
                "description": description,
                "category": category,
                "tags": tags,
                "status": "pending",
                "metadata": {},
            },
        )

    @staticmethod
    def next_snapshot_version(project_id: int) -> int:
        current = ShowcaseProjectSnapshot.objects.filter(
            showcase_project_id=project_id
        ).aggregate(value=Max("version_no"))["value"]
        return int(current or 0) + 1

    @staticmethod
    def create_snapshot(
        *,
        project_id: int,
        user_id: int,
        version_no: int,
        source_updated_at: Any,
        schema_version: int,
        payload: dict[str, Any],
        digest: str,
    ) -> ShowcaseProjectSnapshot:
        return ShowcaseProjectSnapshot.objects.create(
            showcase_project_id=project_id,
            version_no=version_no,
            created_by_id=user_id,
            source_updated_at=source_updated_at,
            snapshot_schema_version=schema_version,
            snapshot_payload=payload,
            snapshot_sha256=digest,
        )

    @staticmethod
    def get_project(project_id: int) -> ShowcaseProject:
        return ShowcaseProject.objects.select_related(
            "owner",
            "current_snapshot",
            "cover_resource",
        ).get(id=project_id)

    @staticmethod
    def _public_query(
        *,
        project_type: str | None = None,
        category: str | None = None,
        keyword: str | None = None,
        include_home_templates: bool = False,
        include_libraries: bool = True,
        viewer_id: int | None = None,
    ):
        query = ShowcaseProject.objects.select_related(
            "owner",
            "current_snapshot",
            "cover_resource",
        ).filter(
            # Historical rows for retired project types must not enter paged results.
            project_type__in=SHOWCASE_PROJECT_TYPES,
            status="published",
            current_snapshot_id__isnull=False,
            published_at__isnull=False,
            owner__status=1,
        )
        # Restricted shares must be filtered before counting, paging or serialization.
        visibility = ~Q(metadata__destination="users") | ~Q(metadata__has_key="destination")
        if viewer_id is not None:
            visibility |= Q(metadata__recipient_user_ids__contains=[viewer_id]) | Q(owner_id=viewer_id)
        query = query.filter(visibility)
        if project_type:
            query = query.filter(project_type=project_type)
        if not include_libraries:
            query = query.filter(
                Q(metadata__destination="square") | ~Q(metadata__has_key="destination")
            )
        if not include_home_templates:
            # Home templates remain published so replay/remix can reuse the
            # immutable showcase pipeline, but they are not inspiration cards.
            query = query.exclude(metadata__has_key="home_template_key")
        if category:
            query = query.filter(category=category)
        if keyword:
            normalized = keyword.strip()
            if normalized:
                query = query.filter(
                    Q(title__icontains=normalized)
                    | Q(description__icontains=normalized)
                )
        return query

    @staticmethod
    def list_public_projects(
        *,
        project_type: str | None,
        category: str | None,
        keyword: str | None,
        offset: int,
        limit: int,
    ) -> list[ShowcaseProject]:
        return list(
            ShowcaseMapper._public_query(
                project_type=project_type,
                category=category,
                keyword=keyword,
                include_libraries=False,
            ).order_by(
                "-is_featured",
                "-sort_weight",
                "-published_at",
                "-id",
            )[offset : offset + limit]
        )

    @staticmethod
    def count_public_projects(
        *,
        project_type: str | None,
        category: str | None,
        keyword: str | None,
    ) -> int:
        return ShowcaseMapper._public_query(
            project_type=project_type,
            category=category,
            keyword=keyword,
            include_libraries=False,
        ).count()

    @staticmethod
    def get_public_project(public_id: Any, viewer_id: int | None = None) -> ShowcaseProject | None:
        return (
            ShowcaseMapper._public_query(include_home_templates=True, viewer_id=viewer_id)
            .filter(public_id=public_id)
            .first()
        )

    @staticmethod
    def list_shared_materials(destination, library_name, offset, limit, viewer_id=None):
        query = ShowcaseMapper._public_query(project_type="canvas", viewer_id=viewer_id)
        if destination == "users":
            query = query.filter(metadata__destination="users", metadata__recipient_user_ids__contains=[viewer_id])
        elif destination == "library":
            query = query.filter(metadata__destination="library")
            if library_name:
                query = query.filter(metadata__library_name=library_name)
        else:
            query = query.filter(
                Q(metadata__destination="square") | ~Q(metadata__has_key="destination")
            )
        return list(query.order_by("-published_at", "-id")[offset:offset + limit]), query.count()

    @staticmethod
    def get_public_project_by_source(
        owner_account: str,
        project_type: str,
        source_project_key: str,
    ) -> ShowcaseProject | None:
        """Resolve only a server-selected source; callers cannot pick owners."""
        return (
            ShowcaseMapper._public_query(
                project_type=project_type,
                include_home_templates=True,
            )
            .filter(
                owner__account=owner_account,
                source_project_key=source_project_key,
            )
            .first()
        )

    @staticmethod
    def get_owned_project_for_update(user_id: int, public_id: Any) -> ShowcaseProject | None:
        # Lock the base row before loading nullable relations. FOR UPDATE OF
        # a schema-qualified Django table is invalid PostgreSQL syntax.
        project = ShowcaseProject.objects.select_for_update().filter(
            owner_id=user_id, public_id=public_id, project_type__in=SHOWCASE_PROJECT_TYPES
        ).first()
        return ShowcaseMapper.get_project(project.id) if project is not None else None

    @staticmethod
    def list_snapshot_resources(
        snapshot_id: int,
    ) -> list[ShowcaseSnapshotResource]:
        return list(
            ShowcaseSnapshotResource.objects.filter(snapshot_id=snapshot_id).order_by(
                "id"
            )
        )

    @staticmethod
    def create_snapshot_resources(
        resources: list[ShowcaseSnapshotResource],
    ) -> list[ShowcaseSnapshotResource]:
        return ShowcaseSnapshotResource.objects.bulk_create(resources)

    @staticmethod
    def lock_or_create_remix(
        *,
        project: ShowcaseProject,
        target_user_id: int,
        idempotency_key: str,
    ) -> tuple[ShowcaseProjectRemix, bool]:
        return ShowcaseProjectRemix.objects.select_for_update().get_or_create(
            target_user_id=target_user_id,
            idempotency_key=idempotency_key,
            defaults={
                "showcase_project": project,
                "snapshot": project.current_snapshot,
                "target_project_type": project.project_type,
                "status": "pending",
            },
        )

    @staticmethod
    def _admin_query(
        *,
        status: str | None = None,
        project_type: str | None = None,
        keyword: str | None = None,
    ):
        query = ShowcaseProject.objects.select_related(
            "owner",
            "current_snapshot",
            "cover_resource",
        ).filter(project_type__in=SHOWCASE_PROJECT_TYPES)
        if status:
            query = query.filter(status=status)
        if project_type:
            query = query.filter(project_type=project_type)
        if keyword and keyword.strip():
            query = query.filter(
                Q(title__icontains=keyword.strip())
                | Q(description__icontains=keyword.strip())
            )
        return query

    @staticmethod
    def list_admin_projects(
        *,
        status: str | None,
        project_type: str | None,
        keyword: str | None,
        offset: int,
        limit: int,
    ) -> list[ShowcaseProject]:
        return list(
            ShowcaseMapper._admin_query(
                status=status,
                project_type=project_type,
                keyword=keyword,
            ).order_by("-updated_at", "-id")[offset : offset + limit]
        )

    @staticmethod
    def count_admin_projects(
        *,
        status: str | None,
        project_type: str | None,
        keyword: str | None,
    ) -> int:
        return ShowcaseMapper._admin_query(
            status=status,
            project_type=project_type,
            keyword=keyword,
        ).count()

    @staticmethod
    def get_project_for_moderation(public_id: Any) -> ShowcaseProject | None:
        # Lock the base row before loading nullable relations. FOR UPDATE OF
        # a schema-qualified Django table is invalid PostgreSQL syntax.
        project = ShowcaseProject.objects.select_for_update().filter(
            public_id=public_id, project_type__in=SHOWCASE_PROJECT_TYPES
        ).first()
        return ShowcaseMapper.get_project(project.id) if project is not None else None

    @staticmethod
    def recover_stale_remixes(before: Any) -> int:
        return ShowcaseProjectRemix.objects.filter(
            status="processing",
            updated_at__lt=before,
        ).update(
            status="failed",
            error_code="processing_timeout",
            error_message="做同款处理超时，可使用原幂等键安全重试",
            updated_at=timezone.now(),
        )
