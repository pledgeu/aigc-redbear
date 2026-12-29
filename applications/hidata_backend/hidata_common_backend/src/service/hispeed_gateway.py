"""Local model catalog and quote boundary. The API key stays in AIEND."""
from collections import Counter
import os

from applications.hidata_backend.shared.providers import hispeed
from applications.shared import redbearhub_video
from ..config.aiend_client import AiendClientError, aiend_client
from ..utils.exception import BusinessException
from ..utils.redis_util import redis_util
from .generation_policy import GENERATION_ROLE_FILE_TYPES
from .hispeed_catalog_sync import sync_catalog

_CATALOG_LOCK = f"app:{hispeed.PROVIDER_CODE}:catalog"


def check_generation_access(user_id):
    """Optional account restriction for a test credential. Invalid configuration denies all."""
    allowed = os.environ.get("APP_GENERATION_TEST_USER_ID")
    if hispeed.REDBEARHUB and allowed is not None and (
        type(user_id) is not int or user_id <= 0 or allowed != str(user_id)
    ):
        raise BusinessException("当前仅限测试账号生成，其他账号可浏览模型。", 403)


def _call(action, body):
    try:
        return aiend_client.hispeed(action, body)
    except AiendClientError as exc:
        # An upstream API key error is not an expired login.
        if exc.status_code in {401, 403}:
            raise BusinessException("模型密钥无效或无权使用该模型", 503) from None
        raise BusinessException(exc.message, exc.status_code) from None


def refresh_catalog():
    token = redis_util.acquire_lock(_CATALOG_LOCK, ttl_seconds=90)
    if not token:
        raise BusinessException("正在同步模型目录，请稍后刷新", 409)
    try:
        payload = _call("catalog", {})
        try:
            return sync_catalog(payload)
        except ValueError as exc:
            raise BusinessException(str(exc), 502) from None
    finally:
        redis_util.release_lock(_CATALOG_LOCK, token)


def file_rule(metadata, rule):
    files = metadata["file_inputs"]
    types = {r["role"]: r["type"] for r in files["roles"]}
    allowed = set(types.values())
    # The Canvas client uses semantic roles. Convert those to
    # the native role only after checking file ownership, MIME and size.
    types.update({r: t for r, t in GENERATION_ROLE_FILE_TYPES.items() if t in allowed})
    return {**rule, "allowed_roles": set(types), "role_types": types,
            "allowed_file_types": allowed, "max_files": files["max_files"],
            "min_files": max(files["min_files"], rule["min_files"])}


def _inputs(metadata, snapshots):
    files = metadata["file_inputs"]
    counts = Counter()
    result = []
    for item in snapshots:
        kind, role = item["file_type"], item["role"]
        candidates = [r for r in files["roles"] if r["type"] == kind]
        exact = [r for r in candidates if r["role"] == role]
        if not exact and role in GENERATION_ROLE_FILE_TYPES:
            # Prefer the generic collection for a role such as supplier_images.
            exact = [r for r in candidates if r["role"] == "reference_" + kind]
            if not exact:
                exact = [r for r in candidates if r["role"].startswith("supplier_")
                         and counts[r["role"]] < r["max_count"]]
        if not exact:
            raise BusinessException("模型不支持该参考素材角色", 422)
        selected = exact[0]
        name = selected["role"]
        counts[name] += 1
        if counts[name] > selected["max_count"]:
            raise BusinessException("参考素材数量超过模型限制", 422)
        if selected.get("max_bytes") and (item.get("file_size") or 0) > selected["max_bytes"]:
            raise BusinessException("参考素材超过模型大小限制", 413)
        url = item.get("public_url")
        if not isinstance(url, str) or not url.startswith("https://"):
            raise BusinessException("参考素材尚无有效的访问地址", 422)
        result.append({"role": name, "type": kind, "url": url})
    if any(r["required"] and not counts[r["role"]] for r in files["roles"]):
        raise BusinessException("请补充模型要求的参考素材", 422)
    if any(not any(counts[name] for name in group) for group in files.get("required_groups", [])):
        raise BusinessException("请补充至少一种指定的参考素材", 422)
    return result


def _parameter(value, spec):
    if spec.get("type") == "integer" and type(value) is float and value.is_integer():
        value = int(value)
    choices = spec.get("enum", [])
    if choices:
        for choice in choices:
            if str(choice).lower() == str(value).lower():
                return choice
    if spec.get("type") == "integer" and isinstance(value, str) and value.removesuffix("s").isdigit():
        return int(value.removesuffix("s"))
    if spec.get("type") == "string" and type(value) in {int, float}:
        return str(value)
    return value


def _image_size(fields, params, values, explicit):
    # Older Canvas nodes store the resolution in size. HiSpeed can instead
    # declare size as an aspect ratio, a resolution tier or exact dimensions.
    spec = fields.get("size", {})
    sizes = spec.get("enum", [])
    if not sizes:
        return
    size = values.get("size")
    if size in sizes and "size" in explicit:
        return
    if all(":" in str(v) for v in sizes):
        if size not in sizes and "resolution" in fields and "resolution" not in explicit:
            tier = _parameter(size, fields["resolution"])
            if tier in fields["resolution"].get("enum", []):
                values["resolution"] = tier
        ratio = params.get("ratio") or params.get("aspect_ratio")
        if ratio in sizes:
            values["size"] = ratio
        elif size not in sizes and spec.get("default") in sizes:
            values["size"] = spec["default"]
    elif "resolution" not in fields:
        tier = _parameter(params.get("resolution"), spec)
        if tier in sizes:
            values["size"] = tier
        elif size not in sizes and spec.get("default") in sizes:
            values["size"] = spec["default"]


def parameters(metadata, params, snapshots, *, explicit=()):
    fields = metadata["parameters"]
    values = {k: _parameter(v, fields[k]) for k, v in params.items() if k in fields and v is not None}
    for source, targets in (("ratio", ("aspect_ratio", "size")), ("max_images", ("count",)),
                            ("speaker", ("voice",)), ("output_format", ("response_format",))):
        if source in fields or params.get(source) in (None, ""):
            continue
        for target in targets:
            if target not in fields or target in explicit:
                continue
            translated = _parameter(params[source], fields[target])
            choices = fields[target].get("enum")
            if not choices or translated in choices:
                values[target] = translated
                break
    if metadata["task_type"] == "text_to_image":
        _image_size(fields, params, values, explicit)
    if metadata["task_type"] == "text_to_audio" and params.get("canvas_context"):
        # Legacy Canvas injected the video default into music requests.
        if values.get("duration") == 5 and fields["duration"].get("minimum", 0) > 5:
            values.pop("duration")
    modes = fields.get("mode", {}).get("enum", [])
    if snapshots and modes and values.get("mode") in (None, "text-to-image", "text-to-video"):
        kinds = Counter(item["file_type"] for item in snapshots)
        if kinds["video"]:
            preferred = ["video-edit", "reference", "extend"]
        elif metadata["task_type"] == "text_to_image":
            preferred = (["multi-reference"] if kinds["image"] > 1 else []) + ["image-edit", "image-to-image"]
        elif any(item["role"] == "last_frame" for item in snapshots):
            preferred = ["first-last", "reference"]
        elif kinds["image"] > 1 or any(item["role"] == "reference_image" for item in snapshots):
            preferred = ["reference", "first-frame"]
        else:
            preferred = ["first-frame", "reference"]
        for mode in preferred:
            if mode in modes:
                values["mode"] = mode
                break
    missing = [name for name in metadata["required"] if values.get(name) in ("", None)]
    if missing:
        raise BusinessException("请填写模型参数 " + "、".join(missing), 422)
    return values


def _private(item):
    return bool(item.get("private_open_object_key") or item.get("private_showcase_remix"))


def quote(metadata, params, snapshots, prompt, *, explicit=(), point_value_cny=None):
    inputs = _inputs(metadata, snapshots)
    upstream = parameters(metadata, params, snapshots, explicit=explicit)
    if metadata["task_type"] == "text_to_text":
        system = str(params.get("system_prompt") or "").strip()
        if not inputs and "messages" in metadata["parameters"]:
            # Native HiSpeed routes explicit conversations through its chat
            # endpoint. A prompt alone may be sent to a different runtime.
            if not upstream.get("messages"):
                messages = [{"role": "user", "content": prompt}]
                if system:
                    messages.insert(0, {"role": "system", "content": system})
                upstream["messages"] = messages
        elif inputs and upstream.get("messages"):
            raise BusinessException("带附件的对话请使用提示词，不能同时传入消息列表", 422)
        elif system:
            prompt = system + "\n\n" + prompt
    if not 0 < len(prompt) <= 20000:
        raise BusinessException("提示词长度须在 1 至 20000 字符之间", 422)
    body = {"model": metadata["id"], "prompt": prompt, "parameters": upstream, "inputs": inputs}
    if hispeed.REDBEARHUB and redbearhub_video.enabled() and metadata["task_type"].endswith("_to_video"):
        defaults = {key: spec["default"] for key, spec in metadata["parameters"].items() if "default" in spec}
        effective = {**defaults, **upstream}
        if effective.get("draft") and "resolution" not in upstream:
            effective["resolution"] = "480p"
        durations = [str(item["duration"]) if item.get("duration") is not None else None
                     for item in snapshots if item["file_type"] == "video"]
        try:
            body["video_meter"] = redbearhub_video.reserve(
                metadata["id"], effective, inputs, durations, point_value_cny)
        except ValueError as exc:
            raise BusinessException(str(exc), 422) from None
    receipt = _call("quote", body)
    points, request = receipt.get("quoted_points"), receipt.get("request")
    if (type(points) is not int or not 0 <= points < 2**63 or not isinstance(request, dict)
            or request.get("video_meter") != body.get("video_meter")
            or ("video_meter" in body and points != body["video_meter"]["reservation"]["points"])
            or request.get("max_points") != points or request.get("model") != body["model"]
            or request.get("prompt") != prompt or request.get("parameters") != upstream
            or not isinstance(request.get("input_files"), list)
            or len(request["input_files"]) != len(inputs)
            or (hispeed.REDBEARHUB and (not points or request["input_files"] != inputs))):
        raise BusinessException("模型报价回执无效", 502)
    if hispeed.REDBEARHUB and any(map(_private, snapshots)):
        # Keep the quoted role and order. A signature may expire while waiting for a worker.
        request = {**request, "input_files": [
            {**media, "url": None} if _private(item) else media
            for media, item in zip(inputs, snapshots, strict=True)
        ]}
    return request


def _submission_request(task, request):
    from .generation_service import GenerateService

    snapshots = getattr(task, "input_files", None) or []
    if not any(map(_private, snapshots)):
        return request
    files = request.get("input_files")
    if not isinstance(files, list) or len(files) != len(snapshots):
        raise BusinessException("模型素材与原始报价不匹配", 422)
    fresh = GenerateService._with_fresh_input_urls(task)
    return {**request, "input_files": [
        {**media, "url": item["public_url"]} if _private(item) else media
        for media, item in zip(files, fresh.input_files, strict=True)
    ]}


def advance(task, route, saved, persist):
    from .provider_job_lifecycle import advance_provider_job

    request = (task.pricing_snapshot or {}).get(hispeed.REQUEST_KEY)
    if (not isinstance(request, dict) or not isinstance(request.get("model"), str)
            or route["model_code"] != hispeed.local_code(request["model"])
            or route["model_code"] != task.model.code):
        raise BusinessException("模型任务与原始报价不匹配", 422)
    if (hispeed.REDBEARHUB and not saved.get("provider_task_id")
            and saved.get("phase") not in {"completed", "submitting", "unknown"}):
        check_generation_access(getattr(task, "user_id", None))
        request = _submission_request(task, request)
    return advance_provider_job(
        family=task.model.model_type, model=hispeed.PROVIDER_CODE + "/" + request["model"],
        payload={"task_no": task.task_id, "request": request}, saved=saved,
        call=aiend_client.provider_job, persist=persist,
    )


def refresh_media(task, saved, result):
    """Renew short-lived tickets for delivery retries without another purchase."""
    task_id = saved.get("provider_task_id")
    request = task.pricing_snapshot[hispeed.REQUEST_KEY]
    if not task_id or result.get("provider_task_id") != task_id or result.get("model") != request["model"]:
        raise BusinessException("模型成功回执与任务不符", 502)
    job = aiend_client.provider_job({
        "action": "poll", "family": task.model.model_type, "model": hispeed.PROVIDER_CODE + "/" + request["model"],
        "provider_task_id": task_id, "provider_state": {"max_points": request["max_points"]},
    })
    fresh = job.get("result")
    if (job.get("state") != "completed" or job.get("provider_task_id") != task_id
            or not isinstance(fresh, dict) or any(fresh.get(k) != result.get(k)
            for k in ("provider_task_id", "model", "provider_name"))):
        raise BusinessException("模型媒体凭据刷新失败，已保留原任务", 502)
    # A later poll may fill in a missing usage counter, but must never change
    # any receipt value already recorded against this paid job.
    previous, current = result.get("usage"), fresh.get("usage")
    if previous != current and not (
        hispeed.REDBEARHUB and isinstance(previous, dict) and isinstance(current, dict)
        and all(k in current and current[k] == v for k, v in previous.items())
    ):
        raise BusinessException("模型媒体凭据刷新失败，已保留原任务", 502)
    return fresh
