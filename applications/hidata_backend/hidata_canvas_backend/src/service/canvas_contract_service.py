from typing import Any

from django.db import transaction
from django.utils import timezone
from pydantic import ValidationError

from applications.hidata_backend.hidata_canvas_backend.src.mapper.canvas_mapper import (
    CanvasMapper,
)

from applications.hidata_backend.hidata_canvas_backend.src.schema.canvas_contract_schema import (
    CanvasRunRequestSchema,
    CanvasViewSchema,
    CanvasWriteSchema,
)
from applications.hidata_backend.hidata_canvas_backend.src.schema.canvas_schema import (
    CanvasCreateSchema,
    CanvasDetailResponseSchema,
    CanvasListItemSchema,
    CanvasSaveSchema,
)
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_service import (
    CanvasService,
)
from applications.hidata_backend.hidata_canvas_backend.src.utils.exception import (
    BusinessException,
)


class CanvasContractService:
    """Adapts the frontend Canvas contract to the durable Canvas domain."""

    @staticmethod
    def _canvas_id(value: int | str | None) -> int | None:
        if value is None or str(value).strip() == "":
            return None
        try:
            canvas_id = int(value)
        except (TypeError, ValueError) as exc:
            raise BusinessException("鐢诲竷 ID 鏍煎紡鏃犳晥", status_code=422) from exc
        if canvas_id < 1:
            raise BusinessException("鐢诲竷 ID 鏍煎紡鏃犳晥", status_code=422)
        return canvas_id

    @staticmethod
    def _document(
        request: CanvasWriteSchema, *, exclude_unset: bool = False
    ) -> dict[str, Any]:
        metadata = {
            key: value
            for key, value in request.metadata.items()
            if not key.startswith("_history_")
        }
        if request.selected_node_id:
            metadata["selected_node_id"] = request.selected_node_id
        viewport = request.viewport.model_dump(mode="json", exclude_none=True)
        if request.zoom is not None:
            viewport["zoom"] = request.zoom
        return {
            "title": request.title.strip(),
            "description": request.description,
            "schema_version": request.schema_version,
            "nodes": [
                item.model_dump(mode="json", by_alias=True, exclude_unset=exclude_unset)
                for item in request.nodes
            ],
            "edges": [
                item.model_dump(mode="json", by_alias=True, exclude_unset=exclude_unset)
                for item in request.edges
            ],
            "viewport": viewport,
            "metadata": metadata,
            "cover_url": request.cover_url,
        }

    @staticmethod
    def serialize(
        canvas: CanvasDetailResponseSchema | CanvasListItemSchema,
    ) -> dict[str, Any]:
        data = canvas.model_dump(mode="json")
        if "nodes" in data:
            data["save_view_supported"] = True
        metadata = data.get("metadata")
        viewport = data.get("viewport")
        if isinstance(metadata, dict):
            data["selected_node_id"] = metadata.get("selected_node_id")
        if isinstance(viewport, dict):
            data["zoom"] = viewport.get("zoom")
        # Project canonical runtime output into the editor document without
        # changing the durable domain model or reviving old paid submissions.
        for node in data.get("nodes", []):
            runtime = node.get("runtime") or {}
            task_id = runtime.get("task_id")
            if not task_id:
                continue
            node["taskId"] = task_id
            state = runtime.get("status")
            node["status"] = "succeeded" if state == "success" else "running" if state in {"pending", "processing", "running"} else state or node.get("status")
            node["error"] = runtime.get("error_message")
            node_data = node.get("data") or {}
            node_data["generationStage"] = runtime.get("generation_stage")
            submission = runtime.get("generation_submission") or {}
            if submission.get("idempotency_key"):
                node_data["generationRequestKey"] = submission["idempotency_key"]
            node["data"] = node_data
            outputs = runtime.get("outputs") or []
            primary = next((item for item in outputs if isinstance(item, dict) and (item.get("public_url") or item.get("content"))), {})
            if primary and not (node_data.get("imageVersionSelectionLocked") or node_data.get("videoVersionSelectionLocked")):
                node["outputs"] = {**primary, "task_id": task_id, "items": outputs}
                if primary.get("public_url"):
                    node["outputUrl"] = primary["public_url"]
                    node["outputs"][{"video": "video_url", "music": "audio_url", "audio": "audio_url"}.get(node.get("type"), "image_url")] = primary["public_url"]
                if primary.get("content"):
                    node["outputText"] = primary["content"]
        return data

    @classmethod
    def list(cls, *, user_id: int, limit: int) -> list[dict[str, Any]]:
        page = CanvasService.list_user_canvases(user_id=user_id, limit=limit)
        return [cls.serialize(item) for item in page.items]

    @classmethod
    def get(cls, *, user_id: int, canvas_id: int) -> dict[str, Any]:
        return cls.serialize(
            CanvasService.get_canvas_detail(user_id=user_id, canvas_id=canvas_id)
        )

    @staticmethod
    def save_view(*, user_id: int, canvas_id: int, request: CanvasViewSchema) -> dict[str, Any]:
        viewport = request.viewport.model_dump(mode="json", exclude_none=True)
        with transaction.atomic():
            canvas = CanvasMapper.lock_owned_canvas(user_id=user_id, canvas_id=canvas_id)
            if canvas is None:
                raise BusinessException("画布不存在", status_code=404)
            # Even identical titles cannot acknowledge a different graph revision.
            if request.revision != canvas.revision:
                raise BusinessException("画布已在其他页面被修改，请刷新后重新操作", status_code=409)
            metadata = dict(canvas.metadata or {})
            if request.selected_node_id:
                metadata["selected_node_id"] = request.selected_node_id
            else:
                metadata.pop("selected_node_id", None)
            changed = (request.title, viewport, metadata) != (canvas.title, canvas.viewport, canvas.metadata)
            if changed:
                canvas.title, canvas.viewport, canvas.metadata = request.title, viewport, metadata
                canvas.last_opened_at = timezone.now()
                CanvasMapper.persist_locked_changes(
                    canvas, "title", "viewport", "metadata", "last_opened_at"
                )
        if changed:
            CanvasService._invalidate_user_list_cache(user_id)
        return {"id": str(canvas.id), "revision": canvas.revision, "save_view_supported": True}

    @classmethod
    def upsert(
        cls, *, user_id: int, request: CanvasWriteSchema
    ) -> CanvasDetailResponseSchema:
        canvas_id = cls._canvas_id(request.id)
        if canvas_id is not None and request.revision is None:
            raise BusinessException(
                "更新画布必须携带 revision，请刷新后重试", status_code=422
            )
        # Count supplied graph fields against the JSON budget. The domain
        # schema fills omitted defaults before persistence, as before.
        document = cls._document(request, exclude_unset=True)
        try:
            if canvas_id is None:
                create = CanvasCreateSchema.model_validate(document)
            else:
                update = CanvasSaveSchema.model_validate(
                    {**document, "revision": request.revision}
                )
        except ValidationError as exc:
            raise BusinessException(
                "画布内容无效或超过保存限制，请检查节点和连线", status_code=422
            ) from exc

        if canvas_id is None:
            return CanvasService.create_canvas(
                user_id=user_id, request_data=create, client_id=request.client_id
            )
        # save_canvas checks ownership and locks the expected revision. Opening
        # the document here would add a full read and last_opened_at update.
        return CanvasService.save_canvas(
            user_id=user_id,
            canvas_id=canvas_id,
            request_data=update,
            run_node_id=request.node_id if isinstance(request, CanvasRunRequestSchema) else None,
        )


canvas_contract_service = CanvasContractService()
