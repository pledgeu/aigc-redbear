from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from datetime import UTC, datetime
from typing import Any

from loguru import logger

from applications.hidata_backend.hidata_canvas_backend.src.client.common_backend_client import (
    CommonBackendClient,
)
from applications.hidata_backend.hidata_canvas_backend.src.mapper.canvas_mapper import (
    CanvasMapper,
)
from applications.hidata_backend.hidata_canvas_backend.src.model.canvas_model import (
    Canvas,
)
from applications.hidata_backend.hidata_canvas_backend.src.schema.canvas_contract_schema import CanvasRunRequestSchema
from applications.hidata_backend.hidata_canvas_backend.src.schema.canvas_schema import (
    CanvasNodeSchema,
    CanvasNodeTaskResponseSchema,
    CanvasTaskStatus,
)
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_ai_execution_service import (
    canvas_ai_execution_service,
)
from applications.hidata_backend.hidata_canvas_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_canvas_backend.src.utils.redis_util import (
    RedisUtilError,
    redis_util,
)


class CanvasGenerationService:
    """将画布节点编排为 Common Backend 的标准生成任务。"""

    MAX_NODE_UPDATE_RETRIES = 3
    MODEL_DEFAULTS = {
        "text": "doubao-seed-2-1-pro",
        "image": "doubao-seedream-5-0-lite",
        "video": "doubao-seedance-2-0",
        "audio": "doubao-seed-tts-2-0",
    }
    MODEL_ALIASES = {
        "magi-2 特价按次": "magi-2-special",
        "seedance2.5（备用）": "xiaojuzi-seedance-2-5-stable",
        "seedance2--5": "xiaojuzi-seedance-2-5-480p-a1",
        "sd2.5": "xiaojuzi-seedance-2-5-c3",
        "sd 2.5": "xiaojuzi-seedance-2-5-c3",
        "doubao 2.1 pro": "doubao-seed-2-1-pro",
        "seedream 5.0 lite": "doubao-seedream-5-0-lite",
        "seedance 2.0": "doubao-seedance-2-0",
        "speech 2.8 hd": "doubao-seed-tts-2-0",
    }
    TERMINAL_STATUSES = {"success", "failed", "cancelled"}

    @staticmethod
    def _invalidate_list_cache(user_id: int) -> None:
        try:
            redis_util.delete_by_pattern(f"canvas:list:user:{user_id}:*")
        except RedisUtilError as exc:
            logger.warning(
                "清除画布列表缓存失败：user_id={} error={}",
                user_id,
                str(exc),
            )

    @staticmethod
    def _get_canvas(*, user_id: int, canvas_id: int) -> Canvas:
        canvas = CanvasMapper.get_user_canvas_by_id(
            user_id=user_id,
            canvas_id=canvas_id,
        )
        if canvas is None:
            raise BusinessException(message="画布不存在", status_code=404)
        return canvas

    @staticmethod
    def _get_node(canvas: Canvas, node_id: str) -> dict[str, Any]:
        node = next(
            (
                item
                for item in (canvas.nodes or [])
                if isinstance(item, dict) and str(item.get("id") or "") == node_id
            ),
            None,
        )
        if node is None:
            raise BusinessException(message="画布节点不存在", status_code=404)
        return node

    @staticmethod
    def _media_type(node: dict[str, Any]) -> str:
        node_type = str(node.get("type") or "").strip().lower()
        if node_type == "video":
            return "video"
        if node_type == "image":
            return "image"
        if node_type in {"audio", "music"}:
            return "audio"
        if node_type in {"text", "scene3d"}:
            return "text"
        raise BusinessException(
            message="该节点类型不支持生成任务",
            status_code=422,
        )

    @staticmethod
    def _first_text(node: dict[str, Any], keys: tuple[str, ...]) -> str:
        sources = [
            node.get("inputs"),
            node.get("data"),
            node.get("config"),
            node,
        ]
        for source in sources:
            if not isinstance(source, dict):
                continue
            for key in keys:
                value = source.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
        return ""

    @staticmethod
    def _incoming_nodes(
        canvas: Canvas, node_id: str
    ) -> list[tuple[dict[str, Any], str]]:
        nodes_by_id = {
            str(item.get("id") or ""): item
            for item in (canvas.nodes or [])
            if isinstance(item, dict)
        }
        incoming: list[tuple[dict[str, Any], str]] = []
        for edge in canvas.edges or []:
            if not isinstance(edge, dict):
                continue
            target_id = str(edge.get("target") or edge.get("to") or "")
            if target_id != node_id:
                continue
            source_id = str(edge.get("source") or edge.get("from") or "")
            source = nodes_by_id.get(source_id)
            if source is None:
                continue
            target_input = str(
                edge.get("target_input") or edge.get("targetInput") or ""
            ).strip()
            incoming.append((source, target_input))
        return incoming

    @staticmethod
    def _extract_file_ids(value: Any) -> list[int]:
        file_ids: list[int] = []
        if isinstance(value, dict):
            for key, item in value.items():
                if key in {"file_id", "fileId"}:
                    try:
                        file_id = int(item)
                    except (TypeError, ValueError):
                        continue
                    if file_id > 0:
                        file_ids.append(file_id)
                elif isinstance(item, (dict, list)):
                    file_ids.extend(CanvasGenerationService._extract_file_ids(item))
        elif isinstance(value, str):
            import re
            from urllib.parse import urlsplit
            match = re.fullmatch(r"/api/upload/content/([1-9][0-9]*)", urlsplit(value).path)
            if match:
                file_ids.append(int(match.group(1)))
        elif isinstance(value, list):
            for item in value:
                file_ids.extend(CanvasGenerationService._extract_file_ids(item))
        return list(dict.fromkeys(file_ids))

    @staticmethod
    def _extract_portrait_asset_ids(value: Any) -> list[int]:
        """提取由 Common Backend 最终鉴权的平台人像素材记录 ID。"""
        asset_ids: list[int] = []
        if isinstance(value, dict):
            for key, item in value.items():
                if key in {"ark_portrait_asset_id", "arkPortraitAssetId"}:
                    try:
                        asset_id = int(item)
                    except (TypeError, ValueError):
                        continue
                    if asset_id > 0:
                        asset_ids.append(asset_id)
                elif isinstance(item, (dict, list)):
                    asset_ids.extend(
                        CanvasGenerationService._extract_portrait_asset_ids(item)
                    )
        elif isinstance(value, list):
            for item in value:
                asset_ids.extend(
                    CanvasGenerationService._extract_portrait_asset_ids(item)
                )
        return list(dict.fromkeys(asset_ids))

    @staticmethod
    def _contains_media_url(value: Any) -> bool:
        if isinstance(value, dict):
            return any(
                CanvasGenerationService._contains_media_url(item)
                for item in value.values()
            )
        if isinstance(value, list):
            return any(
                CanvasGenerationService._contains_media_url(item) for item in value
            )
        return isinstance(value, str) and value.strip().lower().startswith(
            ("http://", "https://", "data:", "asset://")
        )

    @staticmethod
    def _contains_asset_uri(value: Any) -> bool:
        if isinstance(value, dict):
            return any(
                CanvasGenerationService._contains_asset_uri(item)
                for item in value.values()
            )
        if isinstance(value, list):
            return any(
                CanvasGenerationService._contains_asset_uri(item) for item in value
            )
        return isinstance(value, str) and value.strip().lower().startswith("asset://")

    @staticmethod
    def _input_role(
        source_type: str,
        target_input: str,
        target_media_type: str,
    ) -> str | None:
        if target_media_type == "text":
            return "reference_image" if source_type == "image" else None
        normalized_input = target_input.lower()
        if source_type == "image" and target_media_type in {"image", "video"}:
            if target_media_type == "image":
                return "reference_image"
            if normalized_input in {"last_frame", "lastframe"}:
                return "last_frame"
            if normalized_input in {"first_frame", "firstframe"}:
                return "first_frame"
            return "reference_image"
        if source_type == "video" and target_media_type == "video":
            return (
                "reference_video"
                if normalized_input == "reference_video"
                else "input_video"
            )
        if source_type in {"audio", "music"} and target_media_type in {
            "audio",
            "text",
        }:
            return "reference_audio"
        return None

    @staticmethod
    def _input_files(
        canvas: Canvas,
        node: dict[str, Any],
        media_type: str,
    ) -> list[dict[str, Any]]:
        # Module results are immutable media snapshots. Their link to the
        # editor is for navigation, including legacy links labelled video_url.
        data = node.get("data") or {}
        replacement = data.get("elementReplacementSource") if isinstance(data, dict) else None
        if media_type == "video" and isinstance(replacement, dict):
            images = replacement.get("images")
            video = replacement.get("video")
            if not isinstance(images, list) or not images or not isinstance(video, dict):
                raise BusinessException("元素替换缺少原视频或替换图片，请重新选择素材", 422)

            def snapshot_file(asset: Any, role: str) -> dict[str, Any]:
                url = asset.get("url") if isinstance(asset, dict) else None
                ids = CanvasGenerationService._extract_file_ids(url)
                if len(ids) != 1:
                    raise BusinessException("替换素材缺少 file_id，请重新上传或选择画布素材", 422)
                return {"file_id": ids[0], "role": role}

            files = [snapshot_file(image, "reference_image") for image in images]
            files.append(snapshot_file(video, "reference_video"))
            if len({item["file_id"] for item in files}) != len(files):
                raise BusinessException("替换素材重复，请重新选择素材", 422)
            return files

        result: list[dict[str, Any]] = []
        seen_file_ids: set[int] = set()
        seen_portrait_asset_ids: set[int] = set()

        allowed_roles = {
            "text": {"reference_audio", "reference_image"},
            "image": {"reference_image"},
            "video": {
                "reference_image",
                "first_frame",
                "last_frame",
                "input_video",
                "reference_video",
                "reference_audio",
            },
            "audio": {"reference_audio"},
        }[media_type]

        def append_files(value: Any, role: str) -> bool:
            if role not in allowed_roles:
                raise BusinessException(
                    message=f"{media_type} 节点不支持输入素材角色：{role}",
                    status_code=422,
                )
            file_ids = CanvasGenerationService._extract_file_ids(value)
            for file_id in file_ids:
                if file_id not in seen_file_ids:
                    result.append({"file_id": file_id, "role": role})
                    seen_file_ids.add(file_id)
            portrait_asset_ids = CanvasGenerationService._extract_portrait_asset_ids(
                value
            )
            for asset_id in portrait_asset_ids:
                if asset_id not in seen_portrait_asset_ids:
                    result.append({"ark_portrait_asset_id": asset_id, "role": role})
                    seen_portrait_asset_ids.add(asset_id)
            return bool(file_ids or portrait_asset_ids)

        raw_inputs = node.get("inputs") if isinstance(node.get("inputs"), dict) else {}
        unresolved_reference = False
        config = node.get("config") if isinstance(node.get("config"), dict) else {}
        execution = (
            config.get("execution") if isinstance(config.get("execution"), dict) else {}
        )
        execution_files = execution.get("input_files")
        if isinstance(execution_files, list):
            for item in execution_files:
                if not isinstance(item, dict):
                    continue
                role = str(item.get("role") or "").strip()
                if role in allowed_roles:
                    append_files(item, role)

        explicit_files = raw_inputs.get("input_files")
        if isinstance(explicit_files, list):
            for item in explicit_files:
                if not isinstance(item, dict):
                    continue
                role = str(item.get("role") or "reference_image")
                append_files(item, role)

        reference_roles = raw_inputs.get("reference_image_roles") or node.get("reference_image_roles")
        if isinstance(reference_roles, list):
            for item in reference_roles:
                if isinstance(item, dict):
                    role = str(item.get("role") or "reference_image")
                    if role in allowed_roles:
                        append_files(item.get("url"), role)
        config_references = config.get("references")
        if isinstance(config_references, list):
            for item in config_references:
                if not isinstance(item, dict):
                    continue
                role = str(item.get("role") or "").strip()
                if role not in allowed_roles:
                    continue
                has_file = append_files(item, role)
                unresolved_reference = unresolved_reference or (
                    not has_file and CanvasGenerationService._contains_media_url(item)
                )
        direct_fields = {
            "reference_images": "reference_image",
            "image": "reference_image",
            "images": "reference_image",
            "first_frame": "first_frame",
            "last_frame": "last_frame",
            "video_url": "input_video",
            # Canvas "全能参考/参考视频" can contain multiple videos.  They are
            # references, not multiple primary edit videos.  Common Backend keeps
            # input_video unique by design, so multi-value legacy fields must map
            # to reference_video to preserve the public Canvas contract.
            "video_urls": "reference_video",
            "videos": "reference_video",
            "input_video": "input_video",
            "reference_video": "reference_video",
            "audio_url": "reference_audio",
            "audio_urls": "reference_audio",
            "audios": "reference_audio",
            "reference_audio": "reference_audio",
        }
        for field_name, role in direct_fields.items():
            if role not in allowed_roles:
                continue
            value = raw_inputs.get(field_name)
            if value is None:
                value = node.get(field_name)
            if value is None:
                continue
            has_file = append_files(value, role)
            if (
                role == "reference_image"
                and seen_portrait_asset_ids
                and CanvasGenerationService._contains_asset_uri(value)
            ):
                has_file = True
            unresolved_reference = unresolved_reference or (
                not has_file and CanvasGenerationService._contains_media_url(value)
            )

        for source, target_input in CanvasGenerationService._incoming_nodes(
            canvas,
            str(node.get("id") or ""),
        ):
            source_type = str(source.get("type") or "").strip().lower()
            role = CanvasGenerationService._input_role(
                source_type,
                target_input,
                media_type,
            )
            if role is None:
                continue
            has_file = append_files(source, role)
            unresolved_reference = unresolved_reference or (
                not has_file and CanvasGenerationService._contains_media_url(source)
            )

        if unresolved_reference:
            raise BusinessException(
                message="参考素材缺少 file_id，请先将素材同步为当前用户文件",
                status_code=422,
            )
        return result

    @staticmethod
    def _normalize_model(value: Any, media_type: str) -> str:
        raw = str(value or CanvasGenerationService.MODEL_DEFAULTS[media_type]).strip()
        alias_key = " ".join(raw.lower().replace("-", " ").replace("_", " ").split())
        return CanvasGenerationService.MODEL_ALIASES.get(raw.lower()) or CanvasGenerationService.MODEL_ALIASES.get(alias_key, raw.lower())

    @staticmethod
    def _build_request(canvas: Canvas, node: dict[str, Any]) -> dict[str, Any]:
        media_type = CanvasGenerationService._media_type(node)
        config = node.get("config") if isinstance(node.get("config"), dict) else {}
        execution = (
            config.get("execution") if isinstance(config.get("execution"), dict) else {}
        )
        prompt = str(execution.get("prompt") or "").strip()
        if not prompt:
            prompt = CanvasGenerationService._first_text(
                node,
                ("prompt", "prompt_desc", "text", "input"),
            )
        if not prompt:
            for source, _target_input in CanvasGenerationService._incoming_nodes(
                canvas,
                str(node.get("id") or ""),
            ):
                prompt = CanvasGenerationService._output_text(source)
                if prompt:
                    break
        if not prompt:
            raise BusinessException(message="生成节点需要提示词", status_code=400)

        from .canvas_prompt_safety import validate_canvas_prompt
        validate_canvas_prompt(prompt)

        input_files = CanvasGenerationService._input_files(canvas, node, media_type)
        roles = {str(item["role"]) for item in input_files}
        if media_type == "text":
            task_type = (
                "audio_to_text" if "reference_audio" in roles else "text_to_text"
            )
        elif media_type == "audio":
            task_type = "text_to_audio"
        elif media_type == "image":
            task_type = (
                "image_to_image" if "reference_image" in roles else "text_to_image"
            )
        elif roles & {"input_video", "reference_video"}:
            task_type = "video_to_video"
            for item in input_files:
                if item["role"] in {"first_frame", "last_frame"}:
                    item["role"] = "reference_image"
        elif roles & {"reference_image", "first_frame", "last_frame"}:
            task_type = "image_to_video"
        else:
            task_type = "text_to_video"

        requested_task_type = str(execution.get("task_type") or "").strip()
        if requested_task_type in {
            "text_to_text",
            "text_to_image",
            "image_to_image",
            "text_to_video",
            "image_to_video",
            "video_to_video",
            "text_to_audio",
            "audio_to_text",
        }:
            task_type = requested_task_type

        raw_inputs = node.get("inputs") if isinstance(node.get("inputs"), dict) else {}
        model_value = execution.get("model_code") or raw_inputs.get("model")
        if not model_value:
            model_value = (
                node.get("videoModel")
                if media_type == "video" and node.get("videoModel")
                else node.get("model")
                or config.get("model_code")
                or config.get("model")
            )
        configured_params = execution.get("params") or config.get("params")
        params = (
            deepcopy(configured_params) if isinstance(configured_params, dict) else {}
        )
        legacy_params = {
            key: value
            for key, value in {
                "ratio": node.get("ratio") or config.get("ratio"),
                "resolution": node.get("resolution") or config.get("resolution"),
                "size": node.get("imageSize") or config.get("size"),
                "quality": node.get("quality") or config.get("quality"),
                "duration": node.get("duration") or config.get("duration"),
                "frame_rate": node.get("frame_rate") or config.get("frame_rate"),
                "generate_audio": (
                    node.get("generate_audio")
                    if node.get("generate_audio") is not None
                    else config.get("generate_audio")
                ),
                "generation_mode": node.get("generation_mode")
                or config.get("generation_mode"),
                "image_mode": node.get("image_mode") or config.get("image_mode"),
            }.items()
            if value is not None
        }
        for key, value in legacy_params.items():
            params.setdefault(key, value)
        # Source controls live in inputs/config; send only capability parameters
        # across the canonical generation boundary, never editor state.
        parameter_keys = {
            "system_prompt", "max_tokens", "max_completion_tokens", "temperature", "top_p", "stream", "thinking",
            "reasoning_effort", "stop", "frequency_penalty", "presence_penalty", "response_format", "provider_options",
            "music_mode", "lyrics", "music_style", "music_title", "vocal_gender",
            "speaker", "voice_prompt", "language", "emotion", "output_format", "sample_rate", "bit_rate", "speed",
            "volume", "pitch", "enable_subtitle", "seed", "guidance_scale", "watermark", "max_images", "return_last_frame",
        }
        for key in parameter_keys:
            value = raw_inputs.get(key, config.get(key))
            if value is not None:
                params.setdefault(key, value)
        grok_code = CanvasGenerationService._normalize_model(model_value, media_type)
        if grok_code.startswith(("grok-", "ws-grok-")):
            # Legacy Canvas snapshots always carry 24 fps and an audio toggle.
            params.pop("frame_rate", None)
            params.pop("generate_audio", None)
        if "frame_rate" in params:
            params.setdefault("fps", params.pop("frame_rate"))
        if node.get("type") == "scene3d" or config.get("output_mode") == "scene3d":
            from .canvas_scene3d import configure_scene3d_request
            scene_payload = {"model": CanvasGenerationService._normalize_model(model_value, media_type)}
            configure_scene3d_request(scene_payload, {**config, "output_mode": "scene3d"})
            params.update({key: value for key, value in scene_payload.items() if key != "model"})
        params["canvas_context"] = {
            "canvas_id": canvas.id,
            "canvas_no": canvas.canvas_no,
            "node_id": str(node.get("id") or ""),
            "revision": canvas.revision,
        }
        if (
            CanvasGenerationService._normalize_model(model_value, media_type)
            == "video-subtitle-erase"
        ):
            if configured_params:
                raise BusinessException(
                    "精准字幕修复不支持普通生成参数", status_code=422
                )
            # Identity/revision belongs to the persisted Canvas, never to the
            # strict mask-repair provider parameters. Common revalidates both
            # owned inputs, media limits and exact output preservation.
            options = raw_inputs.get("provider_options") or {}
            if options and options != {"auto_detect": True}:
                raise BusinessException("字幕自动识别参数无效", status_code=422)
            params = {"provider_options": options} if options else {}
        negative_prompt = str(execution.get("negative_prompt") or "").strip()
        if not negative_prompt:
            negative_prompt = CanvasGenerationService._first_text(
                node,
                ("negative_prompt", "negativePrompt"),
            )
        return {
            "model_code": CanvasGenerationService._normalize_model(
                model_value,
                media_type,
            ),
            "task_type": task_type,
            "title": str(node.get("title") or node.get("name") or "Canvas 节点生成")[
                :200
            ],
            "prompt": prompt,
            "negative_prompt": negative_prompt or None,
            "params": params,
            "input_files": input_files,
        }

    @staticmethod
    def _output_text(node: dict[str, Any]) -> str:
        legacy_output = str(node.get("outputText") or "").strip()
        if legacy_output:
            return legacy_output
        runtime = node.get("runtime") if isinstance(node.get("runtime"), dict) else {}
        outputs = runtime.get("outputs")
        if not isinstance(outputs, list):
            return ""
        contents = [
            str(item.get("content") or "").strip()
            for item in outputs
            if isinstance(item, dict) and str(item.get("content") or "").strip()
        ]
        return "\n\n".join(contents)

    @staticmethod
    def _status(task_status: Any) -> CanvasTaskStatus:
        normalized = str(task_status or "pending").lower()
        if normalized == "success":
            return "succeeded"
        if normalized in {"failed", "cancelled"}:
            return "failed"
        return "running"

    @staticmethod
    def _missing_output_error(
        *,
        node: dict[str, Any],
        status: CanvasTaskStatus,
        outputs: list[dict[str, Any]],
    ) -> str | None:
        if status != "succeeded":
            return None

        media_type = CanvasGenerationService._media_type(node)
        if media_type == "text":
            has_output = any(str(item.get("content") or "").strip() for item in outputs)
        else:
            has_output = any(
                str(item.get("public_url") or "").strip() for item in outputs
            )
        if has_output:
            return None

        media_label = {
            "text": "文本",
            "image": "图片",
            "video": "视频",
            "audio": "音频",
        }[media_type]
        return f"{media_label}生成完成但没有返回可用结果，请稍后重新运行"

    @staticmethod
    def _parse_datetime(value: Any) -> datetime | None:
        if isinstance(value, datetime):
            parsed = value
        elif isinstance(value, str):
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                return None
        else:
            return None
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=UTC)
        return parsed

    @staticmethod
    def _task_result(
        task: dict[str, Any],
        *,
        canvas: Canvas,
        node_id: str,
        revision: int,
    ) -> CanvasNodeTaskResponseSchema:
        raw_outputs = task.get("outputs")
        outputs = (
            [item for item in raw_outputs if isinstance(item, dict)]
            if isinstance(raw_outputs, list)
            else []
        )
        primary = next(
            (item for item in outputs if item.get("public_url") or item.get("content")),
            {},
        )
        status = CanvasGenerationService._status(task.get("status"))
        node = CanvasGenerationService._get_node(canvas, node_id)
        missing_output_error = CanvasGenerationService._missing_output_error(
            node=node,
            status=status,
            outputs=outputs,
        )
        if missing_output_error:
            status = "failed"
        submitted_at = CanvasGenerationService._parse_datetime(task.get("submitted_at"))
        queue_finished_at = CanvasGenerationService._parse_datetime(
            task.get("started_at")
        ) or datetime.now(UTC)
        queue_wait_seconds = (
            max(0, round((queue_finished_at - submitted_at).total_seconds(), 1))
            if submitted_at
            else 0
        )
        return CanvasNodeTaskResponseSchema(
            task_id=str(task.get("task_id") or ""),
            canvas_id=canvas.id,
            canvas_no=canvas.canvas_no,
            node_id=node_id,
            revision=revision,
            status=status,
            progress=max(0, min(100, int(task.get("progress") or 0))),
            generation_stage=(
                "completed"
                if status in {"succeeded", "failed"}
                else "provider"
                if str(task.get("status") or "") == "processing"
                else "queued"
            ),
            queue_wait_seconds=queue_wait_seconds,
            output_url=(
                str(primary["public_url"]) if primary.get("public_url") else None
            ),
            output_text=(str(primary["content"]) if primary.get("content") else None),
            outputs=outputs,
            quoted_point=max(0, int(task.get("quoted_point") or 0)),
            cost_point=max(0, int(task.get("cost_point") or 0)),
            error=(
                str(task["error_message"])
                if task.get("error_message")
                else missing_output_error
            ),
        )

    @staticmethod
    def _update_node(
        *,
        user_id: int,
        canvas_id: int,
        node_id: str,
        mutate: Callable[[dict[str, Any]], bool],
    ) -> tuple[Canvas, int]:
        for _attempt in range(CanvasGenerationService.MAX_NODE_UPDATE_RETRIES):
            canvas = CanvasGenerationService._get_canvas(
                user_id=user_id,
                canvas_id=canvas_id,
            )
            nodes = deepcopy(canvas.nodes or [])
            node = next(
                (
                    item
                    for item in nodes
                    if isinstance(item, dict) and str(item.get("id") or "") == node_id
                ),
                None,
            )
            if node is None:
                raise BusinessException(message="画布节点不存在", status_code=404)
            if not mutate(node):
                return canvas, canvas.revision

            normalized_nodes = [
                CanvasNodeSchema.model_validate(item).model_dump(mode="json")
                for item in nodes
            ]
            updated_count = CanvasMapper.update_canvas_nodes(
                user_id=user_id,
                canvas_id=canvas_id,
                expected_revision=canvas.revision,
                nodes=normalized_nodes,
            )
            if updated_count == 1:
                CanvasGenerationService._invalidate_list_cache(user_id)
                return canvas, canvas.revision + 1

        raise BusinessException(
            message="画布节点状态更新冲突，请稍后重试",
            status_code=409,
        )

    @staticmethod
    def quote_node(
        *,
        user_id: int,
        request: CanvasRunRequestSchema,
        access_token: str,
        csrf_cookie_token: str,
        csrf_header_token: str,
    ) -> dict[str, Any]:
        from .canvas_contract_service import CanvasContractService
        canvas_id = CanvasContractService._canvas_id(request.id)
        current = CanvasGenerationService._get_canvas(user_id=user_id, canvas_id=canvas_id) if canvas_id else None
        document = CanvasContractService._document(request)
        preview = Canvas(
            id=current.id if current else 0,
            user_id=user_id,
            canvas_no=current.canvas_no if current else '',
            revision=current.revision if current else 1,
            nodes=document['nodes'],
            edges=document['edges'],
        )
        node = CanvasGenerationService._get_node(preview, request.node_id)
        payload = CanvasGenerationService._build_request(preview, node)
        quote = CommonBackendClient._request(
            'POST', '/api/generation/quote', access_token=access_token,
            csrf_cookie_token=csrf_cookie_token, csrf_header_token=csrf_header_token, json=payload,
        )
        return {key: quote[key] for key in ('quoted_point', 'expires_at')}

    @staticmethod
    def run_node(
        *,
        user_id: int,
        canvas_id: int,
        node_id: str,
        expected_revision: int,
        idempotency_key: str,
        access_token: str,
        csrf_cookie_token: str,
        csrf_header_token: str,
        expected_quote: int | None = None,
    ) -> CanvasNodeTaskResponseSchema:
        canvas = CanvasGenerationService._get_canvas(
            user_id=user_id,
            canvas_id=canvas_id,
        )
        node = CanvasGenerationService._get_node(canvas, node_id)
        if canvas.revision != expected_revision:
            runtime = (
                node.get("runtime") if isinstance(node.get("runtime"), dict) else {}
            )
            submission = (
                runtime.get("generation_submission")
                if isinstance(runtime.get("generation_submission"), dict)
                else {}
            )
            attached_task_id = str(
                runtime.get("task_id") or node.get("taskId") or node.get("taskId") or ""
            ).strip()
            if (
                attached_task_id
                and str(submission.get("idempotency_key") or "") == idempotency_key
            ):
                return CanvasGenerationService.get_node_task(
                    user_id=user_id,
                    task_id=attached_task_id,
                    access_token=access_token,
                )
            raise BusinessException(
                message="画布已被修改，请刷新后重新提交节点",
                status_code=409,
            )
        request_payload = CanvasGenerationService._build_request(canvas, node)
        from applications.hidata_backend.hidata_common_backend.src.service.story_planner_pricing import is_planner_node

        if not is_planner_node(node) and canvas_ai_execution_service.supports(request_payload):
            task = canvas_ai_execution_service.submit(
                payload=request_payload,
                idempotency_key=idempotency_key,
            )
        else:
            task = CommonBackendClient.create_generation_task(
                access_token=access_token,
                csrf_cookie_token=csrf_cookie_token,
                csrf_header_token=csrf_header_token,
                idempotency_key=idempotency_key,
                payload=request_payload,
                expected_quote=expected_quote,
            )
        task_id = str(task.get("task_id") or "").strip()
        if not task_id:
            raise BusinessException(message="生成服务未返回任务编号", status_code=502)

        def attach_task(current_node: dict[str, Any]) -> bool:
            runtime = (
                dict(current_node.get("runtime"))
                if isinstance(current_node.get("runtime"), dict)
                else {}
            )
            if (
                str(
                    runtime.get("task_id")
                    or current_node.get("taskId")
                    or current_node.get("taskId")
                    or ""
                )
                == task_id
            ):
                return False
            runtime.update(
                {
                    "status": "running",
                    "progress": max(0, min(100, int(task.get("progress") or 0))),
                    "task_id": task_id,
                    "error_code": None,
                    "error_message": None,
                    "generation_stage": "queued",
                    "queue_wait_seconds": 0,
                    "generation_submission": {
                        "idempotency_key": idempotency_key,
                        "request_fingerprint": str(
                            (
                                runtime.get("generation_submission")
                                if isinstance(
                                    runtime.get("generation_submission"), dict
                                )
                                else {}
                            ).get("request_fingerprint")
                            or ""
                        ),
                    },
                    "started_at": task.get("started_at"),
                    "finished_at": None,
                }
            )
            current_node["runtime"] = runtime
            return True

        updated_canvas, revision = CanvasGenerationService._update_node(
            user_id=user_id,
            canvas_id=canvas_id,
            node_id=node_id,
            mutate=attach_task,
        )
        return CanvasGenerationService._task_result(
            task,
            canvas=updated_canvas,
            node_id=node_id,
            revision=revision,
        )

    @staticmethod
    def get_node_task(
        *,
        user_id: int,
        task_id: str,
        access_token: str,
    ) -> CanvasNodeTaskResponseSchema:
        if canvas_ai_execution_service.owns(task_id):
            task = canvas_ai_execution_service.get_task(task_id)
        else:
            task = CommonBackendClient.get_generation_task(
                access_token=access_token,
                task_id=task_id,
            )
        if str(task.get("task_id") or "") != task_id:
            raise BusinessException(message="生成服务返回了错误的任务", status_code=502)
        params = task.get("params") if isinstance(task.get("params"), dict) else {}
        context = (
            params.get("canvas_context")
            if isinstance(params.get("canvas_context"), dict)
            else {}
        )
        try:
            canvas_id = int(context.get("canvas_id"))
        except (TypeError, ValueError) as exc:
            raise BusinessException(
                message="任务不属于画布节点",
                status_code=404,
            ) from exc
        node_id = str(context.get("node_id") or "").strip()
        if canvas_id < 1 or not node_id:
            raise BusinessException(message="任务不属于画布节点", status_code=404)

        canvas = CanvasGenerationService._get_canvas(
            user_id=user_id,
            canvas_id=canvas_id,
        )
        CanvasGenerationService._get_node(canvas, node_id)
        response = CanvasGenerationService._task_result(
            task,
            canvas=canvas,
            node_id=node_id,
            revision=canvas.revision,
        )

        if (
            str(task.get("status") or "")
            not in CanvasGenerationService.TERMINAL_STATUSES
        ):
            return response

        def persist_result(current_node: dict[str, Any]) -> bool:
            runtime = (
                dict(current_node.get("runtime"))
                if isinstance(current_node.get("runtime"), dict)
                else {}
            )
            current_task_id = str(
                runtime.get("task_id")
                or current_node.get("taskId")
                or current_node.get("taskId")
                or ""
            )
            if current_task_id not in {"", task_id}:
                return False
            runtime_status = "success" if response.status == "succeeded" else "failed"
            next_runtime = {
                **runtime,
                "status": runtime_status,
                "progress": response.progress,
                "task_id": task_id,
                "error_code": task.get("error_code"),
                "error_message": response.error,
                "generation_stage": "completed",
                "queue_wait_seconds": response.queue_wait_seconds,
                "output_ids": [
                    int(item["id"])
                    for item in response.outputs
                    if isinstance(item.get("id"), int)
                ],
                "outputs": response.outputs,
                "started_at": task.get("started_at"),
                "finished_at": task.get("finished_at"),
                "generation_submission": None,
            }
            if current_task_id == task_id and runtime == next_runtime:
                return False
            current_node["runtime"] = next_runtime
            return True

        updated_canvas, revision = CanvasGenerationService._update_node(
            user_id=user_id,
            canvas_id=canvas_id,
            node_id=node_id,
            mutate=persist_result,
        )
        response.revision = revision
        response.canvas_no = updated_canvas.canvas_no
        return response
