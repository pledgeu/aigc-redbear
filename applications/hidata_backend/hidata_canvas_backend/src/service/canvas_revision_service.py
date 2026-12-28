"""Owner-scoped immutable history. Restores only documents, never generation tasks."""

import copy

from django.db import connections, transaction
from django.db.models import Func, IntegerField, Value
from django.db.models.fields.json import KeyTextTransform, KeyTransform
from django.db.models.functions import Cast, Coalesce, NullIf
from django.utils import timezone

from applications.hidata_backend.hidata_canvas_backend.src.mapper.canvas_mapper import (
    CanvasMapper,
)
from applications.hidata_backend.hidata_canvas_backend.src.model.canvas_model import (
    Canvas,
    CanvasRevision,
)
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_service import (
    CanvasService,
)
from applications.hidata_backend.hidata_canvas_backend.src.utils.exception import (
    BusinessException,
)


def restorable_document(document):
    value = copy.deepcopy(document)
    # Old tasks are audit references only: never resume a historical paid request.
    active = ("running", "pending", "queued", "processing", "uploading")
    for index, saved_node in enumerate(value.get("nodes", [])):
        node = CanvasService.canonical_node(saved_node)
        value["nodes"][index] = node
        runtime = node.get("runtime")
        # Older terminal snapshots can still say "running" at the top
        # level. Preserve the completed output projected by the runtime.
        if isinstance(runtime, dict) and runtime.get("task_id"):
            if runtime.get("status") in ("success", "succeeded", "failed", "cancelled"):
                node["status"] = "succeeded" if runtime["status"] == "success" else runtime["status"]
            elif runtime.get("status") in active:
                node["status"] = "running"
        interrupted = node.get("status") in active
        if interrupted:
            node["status"] = "idle"
            node["taskId"] = None
            for source in (node.get("outputs"), node.get("data")):
                if isinstance(source, dict):
                    for key in ("task_id", "taskId", "generation_task_id"):
                        source.pop(key, None)
        if isinstance(runtime, dict):
            runtime["generation_submission"] = None
            if interrupted:
                runtime["status"] = "idle"
                runtime["task_id"] = None
        data = node.get("data")
        if isinstance(data, dict):
            if interrupted:
                for key in ("generationStage", "generationProgress", "generationQueueWaitSeconds"):
                    data.pop(key, None)
            for key in (
                "uploadPending",
                "uploadBackupId",
                "generationIdempotencyKey",
                "generationRequestKey",
                "generationRequestSnapshot",
                "pendingGeneration",
            ):
                data.pop(key, None)
    return value


class CanvasRevisionService:
    @staticmethod
    def owned(user_id, canvas_id, lock=False):
        query = Canvas.objects.select_for_update() if lock else Canvas.objects
        canvas = query.filter(
            id=canvas_id, user_id=user_id, status__in=CanvasMapper.ACTIVE_STATUSES
        ).first()
        if canvas is None:
            raise BusinessException("画布不存在", status_code=404)
        return canvas

    @classmethod
    def list(cls, user_id, canvas_id, before=None, limit=30):
        head = Canvas.objects.filter(
            id=canvas_id, user_id=user_id, status__in=CanvasMapper.ACTIVE_STATUSES
        ).values_list("revision", flat=True).first()
        if head is None:
            raise BusinessException("画布不存在", status_code=404)
        query = CanvasRevision.objects.filter(canvas_id=canvas_id)
        if before is not None:
            query = query.filter(revision_no__lt=before)
        # Only older snapshots lack the stored count. Keep even that
        # fallback inside the database instead of decoding 31 full graphs.
        length = "jsonb_array_length" if connections[query.db].vendor == "postgresql" else "json_array_length"
        rows = list(
            query.annotate(
                title=KeyTextTransform("title", "document"),
                node_count=Coalesce(
                    Cast(NullIf(KeyTextTransform("node_count", "document"), Value("null")), IntegerField()),
                    Func(KeyTransform("nodes", "document"), function=length, output_field=IntegerField()),
                    0,
                ),
            ).values("revision_no", "created_at", "source_type", "title", "node_count")
            .order_by("-revision_no")[: limit + 1]
        )
        items = [
            {
                "revision": r["revision_no"],
                "title": r["title"] or "",
                "created_at": r["created_at"].isoformat(),
                "source_type": r["source_type"],
                "node_count": r["node_count"],
            }
            for r in rows[:limit]
        ]
        return {
            "head_revision": head,
            "items": items,
            "next_before": items[-1]["revision"] if len(rows) > limit else None,
        }

    @classmethod
    def snapshot(cls, user_id, canvas_id, revision):
        head = cls.owned(user_id, canvas_id)
        row = CanvasRevision.objects.filter(
            canvas_id=canvas_id, revision_no=revision
        ).first()
        if row is None:
            raise BusinessException("版本不存在", status_code=404)
        return {
            "head_revision": head.revision,
            "revision": revision,
            "document": restorable_document(row.document),
        }

    @classmethod
    def restore(cls, user_id, canvas_id, revision, expected_revision, key):
        with transaction.atomic():
            canvas = cls.owned(user_id, canvas_id, lock=True)
            marker = (canvas.metadata or {}).get("_history_restore", {})
            if marker.get("key") == key:
                if marker.get("source") != revision:
                    raise BusinessException("恢复标识已用于其他版本", status_code=409)
                return CanvasService._serialize_detail(canvas)
            if canvas.revision != expected_revision:
                raise BusinessException(
                    "画布已更新，请先保存冲突副本并重新选择版本", status_code=409
                )
            row = CanvasRevision.objects.filter(
                canvas_id=canvas_id, revision_no=revision
            ).first()
            if row is None:
                raise BusinessException("版本不存在", status_code=404)
            document = restorable_document(row.document)
            for field in CanvasService.DOCUMENT_FIELDS:
                setattr(canvas, field, document.get(field))
            canvas.metadata = {
                **(canvas.metadata or {}),
                "_history_restore": {"key": key, "source": revision, "revision": canvas.revision + 1},
            }
            canvas.node_count = len(canvas.nodes)
            canvas.edge_count = len(canvas.edges)
            canvas.revision += 1
            canvas.updated_at = timezone.now()
            canvas.save(
                update_fields=[
                    *CanvasService.DOCUMENT_FIELDS,
                    "node_count",
                    "edge_count",
                    "revision",
                    "updated_at",
                ]
            )
            CanvasMapper._create_revision(
                canvas, source_type=CanvasRevision.SOURCE_RESTORE
            )
        CanvasService._invalidate_user_list_cache(user_id)
        return CanvasService._serialize_detail(canvas)
