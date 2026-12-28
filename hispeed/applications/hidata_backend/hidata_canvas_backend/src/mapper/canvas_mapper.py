import hashlib
import json
from typing import Any

from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from applications.hidata_backend.hidata_canvas_backend.src.model.canvas_model import (
    Canvas,
    CanvasRevision,
)


class CanvasMapper:
    """
    Canvas 画布数据访问层。
    """

    ACTIVE_STATUSES = {
        Canvas.STATUS_DRAFT,
        Canvas.STATUS_PUBLISHED,
        Canvas.STATUS_ARCHIVED,
    }

    @staticmethod
    def build_revision_document(canvas: Canvas) -> dict[str, Any]:
        """构建可恢复当前画布的稳定版本文档。"""
        return {
            "canvas_no": canvas.canvas_no,
            "title": canvas.title,
            "description": canvas.description,
            "schema_version": canvas.schema_version,
            "nodes": canvas.nodes,
            "edges": canvas.edges,
            "viewport": canvas.viewport,
            "metadata": canvas.metadata,
            "cover_url": canvas.cover_url,
            "cover_file_id": canvas.cover_file_id,
            "node_count": canvas.node_count,
            "edge_count": canvas.edge_count,
            "status": canvas.status,
        }

    @staticmethod
    def revision_document_sha256(document: dict[str, Any]) -> str:
        """计算与 JSON 键顺序无关的版本文档摘要。"""
        canonical_json = json.dumps(
            document,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()

    @staticmethod
    def _create_revision(
        canvas: Canvas,
        *,
        source_type: str,
    ) -> CanvasRevision:
        document = CanvasMapper.build_revision_document(canvas)
        return CanvasRevision.objects.create(
            canvas_id=canvas.id,
            revision_no=canvas.revision,
            schema_version=canvas.schema_version,
            document=document,
            document_sha256=CanvasMapper.revision_document_sha256(document),
            source_type=source_type,
            created_by=canvas.user_id,
        )

    @staticmethod
    def _get_locked_canvas(
        *,
        user_id: int,
        canvas_id: int,
        expected_revision: int,
    ) -> Canvas | None:
        return (
            Canvas.objects.select_for_update()
            .filter(
                id=canvas_id,
                user_id=user_id,
                status__in=CanvasMapper.ACTIVE_STATUSES,
                revision=expected_revision,
            )
            .first()
        )

    @staticmethod
    def create_canvas(
        *,
        canvas_no: str,
        user_id: int,
        title: str,
        description: str | None,
        schema_version: int,
        nodes: list[dict[str, Any]],
        edges: list[dict[str, Any]],
        viewport: dict[str, Any],
        metadata: dict[str, Any],
        cover_url: str | None,
    ) -> Canvas:
        """
        创建用户画布。
        """
        now = timezone.now()

        with transaction.atomic():
            canvas = Canvas.objects.create(
                canvas_no=canvas_no,
                user_id=user_id,
                title=title,
                description=description,
                schema_version=schema_version,
                nodes=nodes,
                edges=edges,
                viewport=viewport,
                metadata=metadata,
                cover_url=cover_url,
                node_count=len(nodes),
                edge_count=len(edges),
                status=Canvas.STATUS_DRAFT,
                revision=1,
                last_opened_at=now,
            )
            CanvasMapper._create_revision(
                canvas,
                source_type=CanvasRevision.SOURCE_MANUAL,
            )
            return canvas

    @staticmethod
    def get_user_canvas_by_id(
        *,
        user_id: int,
        canvas_id: int,
    ) -> Canvas | None:
        """
        查询当前用户未删除的画布。
        """
        return (
            Canvas.objects.filter(
                id=canvas_id,
                user_id=user_id,
                status__in=CanvasMapper.ACTIVE_STATUSES,
            )
            .only(
                "id",
                "canvas_no",
                "user_id",
                "title",
                "description",
                "schema_version",
                "nodes",
                "edges",
                "viewport",
                "metadata",
                "cover_url",
                "node_count",
                "edge_count",
                "status",
                "revision",
                "last_opened_at",
                "created_at",
                "updated_at",
            )
            .first()
        )

    @staticmethod
    def get_user_canvas_by_no(
        *,
        user_id: int,
        canvas_no: str,
    ) -> Canvas | None:
        """
        根据业务编号查询当前用户画布。
        """
        return (
            Canvas.objects.filter(
                canvas_no=canvas_no,
                user_id=user_id,
                status__in=CanvasMapper.ACTIVE_STATUSES,
            )
            .only(
                "id",
                "canvas_no",
                "user_id",
                "title",
                "description",
                "schema_version",
                "nodes",
                "edges",
                "viewport",
                "metadata",
                "cover_url",
                "node_count",
                "edge_count",
                "status",
                "revision",
                "last_opened_at",
                "created_at",
                "updated_at",
            )
            .first()
        )

    @staticmethod
    def _build_user_canvas_queryset(
        *,
        user_id: int,
        status: str | None = None,
        keyword: str | None = None,
    ) -> QuerySet:
        """
        构建用户画布查询条件。
        """
        queryset = Canvas.objects.filter(
            user_id=user_id,
            status__in=CanvasMapper.ACTIVE_STATUSES,
        )

        if status:
            queryset = queryset.filter(
                status=status,
            )

        if keyword:
            normalized_keyword = keyword.strip()

            if normalized_keyword:
                queryset = queryset.filter(
                    Q(
                        title__icontains=normalized_keyword,
                    )
                    | Q(
                        description__icontains=normalized_keyword,
                    )
                )

        return queryset

    @staticmethod
    def list_user_canvases(
        *,
        user_id: int,
        status: str | None = None,
        keyword: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> QuerySet:
        """
        分页查询用户画布。

        列表查询不读取nodes、edges等大型JSON字段。
        """
        queryset = CanvasMapper._build_user_canvas_queryset(
            user_id=user_id,
            status=status,
            keyword=keyword,
        )

        return queryset.defer(
            "nodes",
            "edges",
            "viewport",
            "metadata",
        ).order_by(
            "-updated_at",
            "-id",
        )[offset : offset + limit]

    @staticmethod
    def count_user_canvases(
        *,
        user_id: int,
        status: str | None = None,
        keyword: str | None = None,
    ) -> int:
        """
        查询用户画布总数。
        """
        queryset = CanvasMapper._build_user_canvas_queryset(
            user_id=user_id,
            status=status,
            keyword=keyword,
        )

        return queryset.count()

    @staticmethod
    def save_canvas(
        *,
        user_id: int,
        canvas_id: int,
        expected_revision: int,
        title: str,
        description: str | None,
        schema_version: int,
        nodes: list[dict[str, Any]],
        edges: list[dict[str, Any]],
        viewport: dict[str, Any],
        metadata: dict[str, Any],
        cover_url: str | None,
    ) -> int:
        """
        使用乐观锁保存画布。

        返回受影响的记录数量：
        1表示保存成功；
        0表示画布不存在、已删除或版本冲突。
        """
        with transaction.atomic():
            canvas = CanvasMapper._get_locked_canvas(
                user_id=user_id,
                canvas_id=canvas_id,
                expected_revision=expected_revision,
            )
            if canvas is None:
                return 0

            now = timezone.now()
            canvas.title = title
            canvas.description = description
            canvas.schema_version = schema_version
            canvas.nodes = nodes
            canvas.edges = edges
            canvas.viewport = viewport
            canvas.metadata = metadata
            canvas.cover_url = cover_url
            canvas.node_count = len(nodes)
            canvas.edge_count = len(edges)
            canvas.revision += 1
            canvas.last_opened_at = now
            canvas.updated_at = now
            canvas.save(
                update_fields=[
                    "title",
                    "description",
                    "schema_version",
                    "nodes",
                    "edges",
                    "viewport",
                    "metadata",
                    "cover_url",
                    "node_count",
                    "edge_count",
                    "revision",
                    "last_opened_at",
                    "updated_at",
                ]
            )
            CanvasMapper._create_revision(
                canvas,
                source_type=CanvasRevision.SOURCE_AUTOSAVE,
            )
            return 1

    @staticmethod
    def update_canvas_nodes(
        *,
        user_id: int,
        canvas_id: int,
        expected_revision: int,
        nodes: list[dict[str, Any]],
    ) -> int:
        """使用乐观锁只更新节点结果，避免覆盖画布的其他最新字段。"""
        with transaction.atomic():
            canvas = CanvasMapper._get_locked_canvas(
                user_id=user_id,
                canvas_id=canvas_id,
                expected_revision=expected_revision,
            )
            if canvas is None:
                return 0

            canvas.nodes = nodes
            canvas.node_count = len(nodes)
            canvas.revision += 1
            canvas.updated_at = timezone.now()
            canvas.save(
                update_fields=[
                    "nodes",
                    "node_count",
                    "revision",
                    "updated_at",
                ]
            )
            CanvasMapper._create_revision(
                canvas,
                source_type=CanvasRevision.SOURCE_AUTOSAVE,
            )
            return 1

    @staticmethod
    def update_canvas_status(
        *,
        user_id: int,
        canvas_id: int,
        expected_revision: int,
        status: str,
    ) -> int:
        """
        使用乐观锁修改画布状态。
        """
        with transaction.atomic():
            canvas = CanvasMapper._get_locked_canvas(
                user_id=user_id,
                canvas_id=canvas_id,
                expected_revision=expected_revision,
            )
            if canvas is None:
                return 0

            canvas.status = status
            canvas.revision += 1
            canvas.updated_at = timezone.now()
            canvas.save(update_fields=["status", "revision", "updated_at"])
            CanvasMapper._create_revision(
                canvas,
                source_type=(
                    CanvasRevision.SOURCE_PUBLISH
                    if status == Canvas.STATUS_PUBLISHED
                    else CanvasRevision.SOURCE_MANUAL
                ),
            )
            return 1

    @staticmethod
    def touch_last_opened_at(
        *,
        user_id: int,
        canvas_id: int,
    ) -> int:
        """
        更新画布最近打开时间。

        此操作不修改revision，因为不属于文档内容变更。
        """
        return Canvas.objects.filter(
            id=canvas_id,
            user_id=user_id,
            status__in=CanvasMapper.ACTIVE_STATUSES,
        ).update(
            last_opened_at=timezone.now(),
        )

    @staticmethod
    def soft_delete_canvas(
        *,
        user_id: int,
        canvas_id: int,
        expected_revision: int,
    ) -> int:
        """
        使用乐观锁软删除画布。
        """
        with transaction.atomic():
            canvas = CanvasMapper._get_locked_canvas(
                user_id=user_id,
                canvas_id=canvas_id,
                expected_revision=expected_revision,
            )
            if canvas is None:
                return 0

            canvas.status = Canvas.STATUS_DELETED
            canvas.revision += 1
            canvas.updated_at = timezone.now()
            canvas.save(update_fields=["status", "revision", "updated_at"])
            CanvasMapper._create_revision(
                canvas,
                source_type=CanvasRevision.SOURCE_MANUAL,
            )
            return 1
