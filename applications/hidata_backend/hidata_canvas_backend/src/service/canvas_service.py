import hashlib
import uuid
from typing import Any

from django.db import IntegrityError, transaction
from loguru import logger
from pydantic import ValidationError

from applications.hidata_backend.hidata_canvas_backend.src.mapper.canvas_mapper import (
    CanvasMapper,
)
from applications.hidata_backend.hidata_canvas_backend.src.model.canvas_model import (
    Canvas,
)
from applications.hidata_backend.hidata_canvas_backend.src.schema.canvas_schema import (
    CanvasCreateSchema,
    CanvasDetailResponseSchema,
    CanvasDocumentSchema,
    CanvasListItemSchema,
    CanvasPageResponseSchema,
    CanvasSaveSchema,
    CanvasStatusUpdateSchema,
)
from applications.hidata_backend.hidata_canvas_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_canvas_backend.src.utils.redis_util import (
    RedisUtilError,
    redis_util,
)


class CanvasService:
    """
    Canvas 画布业务层。
    """

    LIST_CACHE_TTL_SECONDS = 300
    DOCUMENT_FIELDS = (
        "title",
        "description",
        "schema_version",
        "nodes",
        "edges",
        "viewport",
        "metadata",
        "cover_url",
    )

    @staticmethod
    def _document_payload(
        request_data: CanvasDocumentSchema,
    ) -> dict[str, Any]:
        """生成只包含规范化、可持久化字段的 JSON 数据。"""
        return request_data.model_dump(
            mode="json",
            exclude={"revision"},
        )

    @staticmethod
    def _generate_canvas_no() -> str:
        """
        生成画布业务编号。
        """
        return f"CV{uuid.uuid4().hex.upper()}"

    @staticmethod
    def _document_matches(canvas: Canvas, payload: dict[str, Any]) -> bool:
        return all(
            getattr(canvas, field_name) == payload.get(field_name)
            for field_name in CanvasService.DOCUMENT_FIELDS
        )

    @staticmethod
    def _list_generation_key(user_id: int) -> str:
        return f"canvas:list:user:{user_id}:generation"

    @staticmethod
    def _build_list_cache_key(
        *,
        user_id: int,
        status: str | None,
        keyword: str | None,
        offset: int,
        limit: int,
    ) -> str | None:
        """A late cache fill must never publish into a newer generation."""
        generation_key = CanvasService._list_generation_key(user_id)
        generation = redis_util.get(generation_key)
        if not generation:
            # A counter starting at zero could reuse live pages after eviction.
            generation = uuid.uuid4().hex
            if not redis_util.set_if_absent(
                generation_key, generation, CanvasService.LIST_CACHE_TTL_SECONDS
            ):
                generation = redis_util.get(generation_key)
                if not generation:
                    return None  # A writer already invalidated the winning key.

        normalized_status = status or "all"
        normalized_keyword = (keyword or "").strip().lower()

        keyword_hash = hashlib.sha256(normalized_keyword.encode("utf-8")).hexdigest()[
            :16
        ]

        return (
            f"canvas:list:user:{user_id}:{generation}:"
            f"status:{normalized_status}:"
            f"keyword:{keyword_hash}:"
            f"offset:{offset}:limit:{limit}"
        )

    @staticmethod
    def _invalidate_user_list_cache(
        user_id: int,
    ) -> None:
        """
        只删除该用户的版本键，旧分页在原 TTL 内自行过期。

        Redis异常只影响查询性能，
        不能导致画布保存失败。
        """
        try:
            redis_util.delete(CanvasService._list_generation_key(user_id))

        except RedisUtilError as exc:
            logger.warning(
                "清除画布列表缓存失败：user_id={} error={}",
                user_id,
                str(exc),
            )

    @staticmethod
    def _serialize_list_item(
        canvas: Canvas,
    ) -> CanvasListItemSchema:
        """
        转换画布列表项。
        """
        return CanvasListItemSchema(
            id=canvas.id,
            canvas_no=canvas.canvas_no,
            title=canvas.title,
            description=canvas.description,
            schema_version=canvas.schema_version,
            cover_url=canvas.cover_url,
            node_count=canvas.node_count,
            edge_count=canvas.edge_count,
            status=canvas.status,
            revision=canvas.revision,
            last_opened_at=canvas.last_opened_at,
            created_at=canvas.created_at,
            updated_at=canvas.updated_at,
        )

    @staticmethod
    def canonical_node(node: dict[str, Any]) -> dict[str, Any]:
        """Migrate legacy task_id on reads and future writes without editing history."""
        if "task_id" not in node:
            return node
        value = dict(node)
        legacy_id = value.pop("task_id")
        if legacy_id and not value.get("taskId"):
            value["taskId"] = legacy_id
        return value

    @staticmethod
    def _serialize_detail(
        canvas: Canvas,
    ) -> CanvasDetailResponseSchema:
        """
        转换画布详情。
        """
        return CanvasDetailResponseSchema(
            id=canvas.id,
            canvas_no=canvas.canvas_no,
            title=canvas.title,
            description=canvas.description,
            schema_version=canvas.schema_version,
            cover_url=canvas.cover_url,
            node_count=canvas.node_count,
            edge_count=canvas.edge_count,
            status=canvas.status,
            revision=canvas.revision,
            last_opened_at=canvas.last_opened_at,
            created_at=canvas.created_at,
            updated_at=canvas.updated_at,
            nodes=[CanvasService.canonical_node(node) for node in canvas.nodes],
            edges=canvas.edges,
            viewport=canvas.viewport,
            metadata=canvas.metadata,
        )

    @staticmethod
    def create_canvas(
        *,
        user_id: int,
        request_data: CanvasCreateSchema,
        client_id: str | None = None,
    ) -> CanvasDetailResponseSchema:
        """
        创建画布。
        """
        canvas_no = ("CV" + hashlib.sha256(f"{user_id}:{client_id}".encode()).hexdigest()[:40]
                     if client_id else CanvasService._generate_canvas_no())
        document = CanvasService._document_payload(request_data)

        try:
            with transaction.atomic():
                canvas = CanvasMapper.create_canvas(
                    canvas_no=canvas_no,
                    user_id=user_id,
                    **document,
                )

        except IntegrityError as exc:
            if client_id:
                existing = Canvas.objects.filter(
                    user_id=user_id,
                    canvas_no=canvas_no,
                    status__in=CanvasMapper.ACTIVE_STATUSES,
                ).first()
                # 断线后同一创建键可能带来更新的草稿，旧回执不能确认新内容。
                if existing is not None and CanvasService._document_matches(
                    existing, document
                ):
                    return CanvasService._serialize_detail(existing)
                raise BusinessException(
                    message="该画布已创建或已删除，请保留本地修改并核对云端版本",
                    status_code=409,
                ) from exc
            logger.opt(exception=exc).error(
                "创建画布发生数据库完整性异常：user_id={} canvas_no={}",
                user_id,
                canvas_no,
            )

            raise BusinessException(
                message="创建画布失败，请稍后重试",
                status_code=409,
            ) from exc

        CanvasService._invalidate_user_list_cache(user_id)

        return CanvasService._serialize_detail(canvas)

    @staticmethod
    def list_user_canvases(
        *,
        user_id: int,
        status: str | None = None,
        keyword: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> CanvasPageResponseSchema:
        """
        分页查询当前用户的画布。
        """
        cache_key = None
        try:
            cache_key = CanvasService._build_list_cache_key(
                user_id=user_id,
                status=status,
                keyword=keyword,
                offset=offset,
                limit=limit,
            )
            cached_data = redis_util.get_json(cache_key) if cache_key else None
            if isinstance(cached_data, dict):
                return CanvasPageResponseSchema.model_validate(cached_data)

        except (
            RedisUtilError,
            ValueError,
            TypeError,
        ) as exc:
            cache_key = None
            logger.warning(
                "读取画布列表缓存失败：user_id={} error_type={}",
                user_id,
                type(exc).__name__,
            )

        canvases = CanvasMapper.list_user_canvases(
            user_id=user_id,
            status=status,
            keyword=keyword,
            offset=offset,
            limit=limit,
        )

        total = CanvasMapper.count_user_canvases(
            user_id=user_id,
            status=status,
            keyword=keyword,
        )

        response_data = CanvasPageResponseSchema(
            items=[CanvasService._serialize_list_item(canvas) for canvas in canvases],
            total=total,
            offset=offset,
            limit=limit,
        )

        if cache_key is None:
            return response_data

        try:
            redis_util.set_json(
                key=cache_key,
                value=response_data,
                ttl_seconds=(CanvasService.LIST_CACHE_TTL_SECONDS),
            )

        except (
            RedisUtilError,
            ValueError,
            TypeError,
        ) as exc:
            logger.warning(
                "写入画布列表缓存失败：user_id={} error={}",
                user_id,
                str(exc),
            )

        return response_data

    @staticmethod
    def get_canvas_detail(
        *,
        user_id: int,
        canvas_id: int,
    ) -> CanvasDetailResponseSchema:
        """
        查询并打开画布详情。

        详情不经过Redis缓存，
        避免编辑页面读取到旧revision。
        """
        canvas = CanvasMapper.get_user_canvas_by_id(
            user_id=user_id,
            canvas_id=canvas_id,
        )

        if canvas is None:
            raise BusinessException(
                message="画布不存在",
                status_code=404,
            )

        CanvasMapper.touch_last_opened_at(
            user_id=user_id,
            canvas_id=canvas_id,
        )

        return CanvasService._serialize_detail(canvas)

    @staticmethod
    def _preserve_task_state(
        canvas: Canvas, request: CanvasSaveSchema, run_node_id: str | None
    ) -> CanvasSaveSchema:
        """Protect accepted jobs when a browser sends a partial execution graph."""
        if not run_node_id and not any(
            node.status == "failed" and node.data.get("generationStage") == "submission_rejected"
            for node in request.nodes
        ):
            return request
        saved = {(node["id"], node["type"]): node for node in canvas.nodes}
        document = request.model_dump(mode="json", exclude_unset=True)
        changed = False
        for node in document.get("nodes", []):
            prior = saved.get((node["id"], node["type"]))
            if not prior:
                continue
            data = node.get("data") or {}
            prior_data = prior.get("data") or {}
            runtime = prior.get("runtime") or {}
            task_id = runtime.get("task_id") or prior.get("taskId")
            if run_node_id and node["id"] != run_node_id:
                # run-node sends only the target's full data. Preserve omitted
                # siblings' fields, keeping explicit edits (including moves).
                saved_key = prior_data.get("generationRequestKey")
                key = data.get("generationRequestKey")
                if (key and saved_key and key != saved_key) or (
                    task_id and node.get("taskId") and str(task_id) != str(node["taskId"])
                ):
                    raise BusinessException("其他节点的生成任务已更新，请同步画布后重试", status_code=409)
                node["data"] = {**prior_data, **data}
                for field in ("taskId", "runtime", "status", "inputPorts", "outputPorts"):
                    if field not in node and prior.get(field) is not None:
                        node[field] = prior[field]
                changed = True
                continue

            if (
                node.get("status") == "failed"
                and data.get("generationStage") == "submission_rejected"
                and not data.get("generationRequestKey") and not node.get("taskId")
                and task_id
                and (runtime.get("status") or prior.get("status")) in ("pending", "running", "processing")
            ):
                # Older clients can mistake a lost receipt for rejection,
                # then confirm a merge with no task ID or request key left.
                node.update(status="running", taskId=task_id, error=None, runtime=prior.get("runtime"))
                data["generationStage"] = prior_data.get("generationStage") or "queued"
                if prior_data.get("generationRequestKey"):
                    data["generationRequestKey"] = prior_data["generationRequestKey"]
                changed = True
        if not changed:
            return request
        try:
            # Recheck the aggregate budget with the retained data included.
            return CanvasSaveSchema.model_validate(document)
        except ValidationError as exc:
            raise BusinessException(
                "画布内容无效或超过保存限制，请检查节点和连线", status_code=422
            ) from exc

    @staticmethod
    def save_canvas(
        *,
        user_id: int,
        canvas_id: int,
        request_data: CanvasSaveSchema,
        run_node_id: str | None = None,
    ) -> CanvasDetailResponseSchema:
        """
        使用乐观锁保存画布。
        """
        existing_canvas = CanvasMapper.get_user_canvas_by_id(
            user_id=user_id,
            canvas_id=canvas_id,
        )

        if existing_canvas is None:
            raise BusinessException(
                message="画布不存在",
                status_code=404,
            )

        if request_data.revision == existing_canvas.revision:
            request_data = CanvasService._preserve_task_state(
                existing_canvas, request_data, run_node_id
            )
        document_payload = CanvasService._document_payload(request_data)
        metadata = dict(document_payload.get("metadata") or {})
        metadata.pop("_history_restore", None)
        marker = (existing_canvas.metadata or {}).get("_history_restore")
        if marker:
            metadata["_history_restore"] = marker
        document_payload["metadata"] = metadata

        # 自动保存或网络重试可能重复提交同一份文档。内容没有变化时直接返回
        # 当前版本，避免产生空 revision，也允许丢失响应的客户端安全收敛。
        if CanvasService._document_matches(existing_canvas, document_payload):
            return CanvasService._serialize_detail(existing_canvas)

        if existing_canvas.revision != request_data.revision:
            raise BusinessException(
                message=("画布已在其他页面被修改，请刷新后重新操作"),
                status_code=409,
            )

        # Mapper 原子写入画布和版本快照。提交后重读会把其他编辑者在
        # 此间写入的版本号作为本次回执，导致下次保存绕过乐观锁。
        saved_canvas = CanvasMapper.save_canvas(
            user_id=user_id,
            canvas_id=canvas_id,
            expected_revision=request_data.revision,
            **document_payload,
        )
        if saved_canvas is None:
            raise BusinessException(
                message=("画布已在其他页面被修改，请刷新后重新操作"),
                status_code=409,
            )

        CanvasService._invalidate_user_list_cache(user_id)

        return CanvasService._serialize_detail(saved_canvas)

    @staticmethod
    def update_canvas_status(
        *,
        user_id: int,
        canvas_id: int,
        request_data: CanvasStatusUpdateSchema,
    ) -> CanvasDetailResponseSchema:
        """
        修改画布状态。
        """
        existing_canvas = CanvasMapper.get_user_canvas_by_id(
            user_id=user_id,
            canvas_id=canvas_id,
        )

        if existing_canvas is None:
            raise BusinessException(
                message="画布不存在",
                status_code=404,
            )

        if existing_canvas.revision != request_data.revision:
            raise BusinessException(
                message=("画布已在其他页面被修改，请刷新后重新操作"),
                status_code=409,
            )

        updated_count = CanvasMapper.update_canvas_status(
            user_id=user_id,
            canvas_id=canvas_id,
            expected_revision=request_data.revision,
            status=request_data.status,
        )

        if updated_count != 1:
            raise BusinessException(
                message=("画布已在其他页面被修改，请刷新后重新操作"),
                status_code=409,
            )

        updated_canvas = CanvasMapper.get_user_canvas_by_id(
            user_id=user_id,
            canvas_id=canvas_id,
        )

        if updated_canvas is None:
            raise BusinessException(
                message="画布状态更新后读取失败",
                status_code=500,
            )

        CanvasService._invalidate_user_list_cache(user_id)

        return CanvasService._serialize_detail(updated_canvas)

    @staticmethod
    def delete_canvas(
        *,
        user_id: int,
        canvas_id: int,
        expected_revision: int,
    ) -> dict[str, str]:
        """
        软删除画布。
        """
        existing_canvas = CanvasMapper.get_user_canvas_by_id(
            user_id=user_id,
            canvas_id=canvas_id,
        )

        if existing_canvas is None:
            raise BusinessException(
                message="画布不存在",
                status_code=404,
            )

        if existing_canvas.revision != expected_revision:
            raise BusinessException(
                message=("画布已在其他页面被修改，请刷新后重新操作"),
                status_code=409,
            )

        deleted_count = CanvasMapper.soft_delete_canvas(
            user_id=user_id,
            canvas_id=canvas_id,
            expected_revision=expected_revision,
        )

        if deleted_count != 1:
            raise BusinessException(
                message=("画布已在其他页面被修改，请刷新后重新操作"),
                status_code=409,
            )

        CanvasService._invalidate_user_list_cache(user_id)

        return {
            "message": "画布删除成功",
        }
