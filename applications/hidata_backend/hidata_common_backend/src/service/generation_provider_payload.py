from __future__ import annotations

from decimal import Decimal
from typing import Any

from applications.hidata_backend.shared.providers import hispeed
from applications.hidata_backend.hidata_common_backend.src.config.model_capabilities import (
    filter_model_parameters,
)
from applications.hidata_backend.hidata_common_backend.src.service.generation_policy import (
    GENERATION_AIEND_PARAM_KEYS,
    GENERATION_PROTECTED_PARAM_KEYS,
)
from applications.hidata_backend.hidata_common_backend.src.service.wan_reference_images import (
    WAN_REFERENCE_MODELS, managed_wan_reference_url, normalize_wan_reference_images,
)

OUTPUT_SPEC_PROMPT_MARKER = "【输出规格（必须严格遵守）】"

SEEDANCE_MODEL_CODES = {
    "doubao-seedance-2-0",
    "doubao-seedance-2-0-fast",
    "doubao-seedance-2-0-mini",
    "doubao-seedance-2-5",
    "moma-seedance-2-0",
    "oasis-seedance-2-0",
}

HAPPYHORSE_MODEL_PREFIX = "happyhorse-"


def _sanitize_provider_options(
    *,
    model_code: str,
    task_type: str,
    payload: dict[str, Any],
) -> None:
    """Remove provider options that are invalid for the selected generation mode."""
    provider_options = payload.get("provider_options")
    if not isinstance(provider_options, dict):
        return

    sanitized_options = dict(provider_options)

    # The active HappyHorse adapter rejects prompt_extend before submitting a
    # task. Keep supported options (for example audio_setting) untouched.
    if model_code.startswith(HAPPYHORSE_MODEL_PREFIX):
        sanitized_options.pop("prompt_extend", None)
        if sanitized_options:
            payload["provider_options"] = sanitized_options
        else:
            payload.pop("provider_options", None)
        return

    if task_type == "text_to_video" or model_code not in SEEDANCE_MODEL_CODES:
        return

    sanitized_options.pop("web_search", None)
    sanitized_options.pop("camera_fixed", None)

    tools = sanitized_options.get("tools")
    if isinstance(tools, list):
        sanitized_tools = [
            tool
            for tool in tools
            if not (
                isinstance(tool, dict)
                and str(tool.get("type") or "").strip().lower() == "web_search"
            )
        ]
        if sanitized_tools:
            sanitized_options["tools"] = sanitized_tools
        else:
            sanitized_options.pop("tools", None)

    if sanitized_options:
        payload["provider_options"] = sanitized_options
    else:
        payload.pop("provider_options", None)


def build_generation_prompt(
    prompt: str,
    task_type: str,
    parameters: dict[str, Any],
) -> str:
    """Append provider-visible output constraints to media prompts."""
    if task_type not in {
        "text_to_image",
        "image_to_image",
        "text_to_video",
        "image_to_video",
        "video_to_video",
    }:
        return prompt

    original_prompt = str(prompt or "").strip()
    if OUTPUT_SPEC_PROMPT_MARKER in original_prompt:
        return original_prompt

    def clean_value(key: str) -> str:
        value = parameters.get(key)
        if value is None or isinstance(value, bool):
            return ""
        return str(value).strip()

    ratio = clean_value("ratio")
    strict_ratio = ratio if ratio.lower() != "adaptive" else ""
    resolution = clean_value("resolution")
    size = clean_value("size")
    quality = clean_value("quality")
    duration = clean_value("duration")
    fps = clean_value("fps")

    specifications: list[str] = []
    if strict_ratio:
        specifications.append(f"宽高比：{strict_ratio}")
    if resolution:
        specifications.append(f"分辨率：{resolution}")
    elif size:
        specifications.append(f"输出尺寸：{size}")
    if quality:
        specifications.append(f"质量：{quality}")
    if duration and task_type.endswith("_to_video"):
        specifications.append(f"视频时长：{duration}秒")
    if fps and task_type.endswith("_to_video"):
        specifications.append(f"帧率：{fps} fps")

    if not specifications:
        return original_prompt

    instruction = "；".join(specifications) + "。"
    if strict_ratio:
        media_name = "视频" if task_type.endswith("_to_video") else "图片"
        instruction += (
            "主体构图必须遵循上述宽高比，"
            f"有效画面必须铺满整个{media_name}画布，"
            "禁止通过上下或左右黑边、白边凑比例。"
        )

    prefix = f"{original_prompt}\n\n" if original_prompt else ""
    return f"{prefix}{OUTPUT_SPEC_PROMPT_MARKER}{instruction}"


def build_generation_provider_payload(
    task: Any,
    *,
    aiend_param_keys: dict[
        str,
        set[str],
    ] = GENERATION_AIEND_PARAM_KEYS,
    protected_param_keys: set[str] = GENERATION_PROTECTED_PARAM_KEYS,
) -> dict[str, Any]:
    """Convert a persisted generation task into an AIEND request."""
    if not task.model:
        raise RuntimeError("任务关联模型不存在")

    raw_params = dict(task.params or {})
    if task.model.code == "kling-4-0" and raw_params.get("generation_mode") == "video_edit":
        raw_params["provider_options"] = {**(raw_params.get("provider_options") or {}), "video_type": "base"}
    if (
        task.task_type
        in {
            "text_to_image",
            "image_to_image",
        }
        and not raw_params.get("size")
        and raw_params.get("resolution")
    ):
        raw_params["size"] = raw_params["resolution"]

    allowed_param_keys = aiend_param_keys.get(task.task_type)
    if allowed_param_keys is None:
        raise RuntimeError("任务类型暂不支持")

    payload = {
        key: value
        for key, value in raw_params.items()
        if (key in allowed_param_keys and value is not None)
    }
    payload = filter_model_parameters(
        task.model.code,
        payload,
        getattr(getattr(task.model, "provider", None), "code", None),
    )
    payload = apply_model_parameter_constraints(task.model.code, task.task_type, payload, list(task.input_files or []))
    _sanitize_provider_options(
        model_code=task.model.code,
        task_type=task.task_type,
        payload=payload,
    )

    # 数据库默认参数和旧任务也不能覆盖平台负责构造的字段。
    for key in protected_param_keys:
        payload.pop(key, None)

    # APIYI shares product codes with WaveSpeed; pin the selected DB provider
    # so the AIEND legacy default cannot silently send this request elsewhere.
    provider_code = getattr(getattr(task.model, "provider", None), "code", None)
    payload["model"] = (
        f"apiyi/{task.model.code}" if provider_code == "apiyi" else task.model.code
    )
    # 当前服务的任务快照已持久化可访问 URL；临时签名 URL 依赖新版文件模型，
    # 在数据库升级获批前保持现有快照契约。
    input_files = [dict(item) for item in (task.input_files or [])]
    if task.model.code in WAN_REFERENCE_MODELS:
        input_files = normalize_wan_reference_images(input_files, managed_wan_reference_url)

    if task.task_type == "text_to_text":
        payload["prompt"] = task.prompt
        images = [
            item["public_url"]
            for item in input_files
            if item.get("role") == "reference_image"
        ]
        if images:
            payload["images"] = images
        return payload

    if task.task_type in {
        "text_to_image",
        "image_to_image",
    }:
        payload["prompt"] = build_generation_prompt(
            task.prompt,
            task.task_type,
            payload,
        )
        if task.negative_prompt is not None:
            payload["negative_prompt"] = task.negative_prompt
        image_urls = [
            item["public_url"]
            for item in input_files
            if (item.get("role") == "reference_image")
        ]
        if image_urls:
            payload["images"] = image_urls
        return payload

    if task.task_type in {
        "text_to_video",
        "image_to_video",
        "video_to_video",
    }:
        payload["prompt"] = task.prompt if task.model.code.startswith(("token6688-", "alibailian-happywan", "dreamkey-")) or task.model.code in {hispeed.CODE, "magi-2", "magi-2-special", "xiaojuzi-seedance-2-5-c3", "xiaojuzi-seedance-2-5-480p-a1", "xiaojuzi-seedance-2-5-stable"} else build_generation_prompt(
            task.prompt,
            task.task_type,
            payload,
        )
        if task.negative_prompt is not None and not task.model.code.startswith(
            HAPPYHORSE_MODEL_PREFIX
        ):
            payload["negative_prompt"] = task.negative_prompt

        if task.model.code == hispeed.CODE:
            # Never forward a caller-supplied key or use the current media URL
            # as the identity of a paid generation.
            payload["provider_options"] = {"_task_no": task.task_id}

        if task.model.code.startswith(("token6688-", "alibailian-happywan")):
            options = dict(payload.get("provider_options") or {})
            costs = ((getattr(task, "pricing_snapshot", None) or {}).get("model_pricing") or {}).get("quote_rule", {}).get("channel_costs_cny")
            options.pop("_quoted_lane_ids", None)
            if task.model.code.startswith("token6688-") and isinstance(costs, dict) and costs:
                options["_quoted_lane_ids"] = sorted(costs, key=lambda lane: Decimal(str(costs[lane])))
            if task.params.get("generation_mode"):
                options["mode"] = task.params["generation_mode"]
            options["videos_durations"] = [i.get("duration") for i in input_files if i.get("role") in {"input_video", "reference_video"}]
            options["audios_durations"] = [i.get("duration") for i in input_files if i.get("role") == "reference_audio"]
            payload["provider_options"] = options

        images: list[dict[str, str]] = []
        videos: list[str] = []
        audios: list[str] = []
        for item in input_files:
            if not isinstance(item, dict):
                raise RuntimeError("任务输入文件快照格式不正确")
            role = item.get("role")
            public_url = item.get("public_url")
            if (
                not isinstance(
                    public_url,
                    str,
                )
                or not public_url.strip()
            ):
                raise RuntimeError("任务输入文件缺少有效URL")
            public_url = public_url.strip()

            if role in {
                "reference_image",
                "first_frame",
                "last_frame",
            }:
                images.append(
                    {
                        "url": public_url,
                        "role": role,
                    }
                )
            elif role in {
                "input_video",
                "reference_video",
            }:
                videos.append(public_url)
            elif role == "reference_audio":
                audios.append(public_url)
            else:
                raise RuntimeError(f"任务输入文件角色不正确：{role}")

        if images:
            payload["images"] = images
        if videos:
            payload["videos"] = videos
        if audios:
            payload["audios"] = audios
        return payload

    if task.task_type == "text_to_audio":
        payload["text"] = task.prompt
        if task.model.code == "suno-music":
            from applications.hidata_backend.shared.providers.token6688_audio import MUSIC_FIELDS
            payload = {key: value for key, value in payload.items() if key in MUSIC_FIELDS | {"model", "text", "provider_options"}}
            task_no = getattr(task, "task_no", None)
            if task_no:
                payload["client_request_id"] = "hidata-suno-" + str(task_no)
        reference_audios = [
            item["public_url"]
            for item in input_files
            if (item.get("role") == "reference_audio")
        ]
        if reference_audios:
            payload["reference_audio"] = reference_audios[0]
        return payload

    raise RuntimeError("任务类型暂不支持")


def apply_model_parameter_constraints(
    model_code: str,
    task_type: str,
    parameters: dict[str, Any],
    input_files: list[Any],
) -> dict[str, Any]:
    """Remove parameters that a model derives from its input materials."""
    constrained = dict(parameters)

    def input_role(item: Any) -> str:
        if isinstance(item, dict):
            return str(item.get("role") or "")
        return str(getattr(item, "role", "") or "")

    roles = {
        input_role(item)
        for item in input_files
    }
    has_frame_input = bool(
        roles.intersection({
            "first_frame",
            "last_frame",
        })
    )

    # Kling frame endpoints inherit the image ratio. Text/reference endpoints
    # accept an explicit ratio.
    if (
        has_frame_input
        and model_code in {
            "kling-v3",
            "kling-v3-omni",
            "kling-4-0",
        }
    ):
        constrained.pop("ratio", None)

    provider_options = constrained.get(
        "provider_options"
    )
    is_kling_omni_base_video = (
        model_code == "kling-v3-omni"
        and task_type == "video_to_video"
        and isinstance(provider_options, dict)
        and provider_options.get("video_type") == "base"
    )
    if is_kling_omni_base_video:
        constrained.pop("ratio", None)
        constrained.pop("duration", None)

    if model_code in {"grok-image", "grok-image-quality"} and task_type == "image_to_image":
        constrained.pop("size", None)
        constrained.pop("ratio", None)
    if model_code in {"grok-video", "grok-video-1-5", "grok-video-1-5-lite", "ws-grok-video-1-5"} and has_frame_input:
        constrained.pop("ratio", None)

    if model_code == "doubao-seedance-2-5" and has_frame_input:
        constrained["ratio"] = "adaptive"

    if (model_code == "ws-grok-image" and task_type == "image_to_image") or (
        model_code == "ws-grok-video" and task_type == "image_to_video"
    ):
        constrained.pop("ratio", None)

    if model_code == "kling-4-0":
        constrained.pop("generate_audio", None)
        if task_type == "video_to_video":
            options = dict(constrained.get("provider_options") or {})
            options.setdefault("video_type", "base" if constrained.get("generation_mode") == "video_edit" else "feature")
            constrained["provider_options"] = options

    return constrained
