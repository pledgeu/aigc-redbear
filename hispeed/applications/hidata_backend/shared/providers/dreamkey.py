"""Seedance 2.5 contract and DreamKey's discounted CNY/token tariffs."""
from copy import deepcopy
import re
from decimal import Decimal
from urllib.parse import urlsplit

CODE = "dreamkey-seedance-2-5"
MODEL_ID = "doubao-seedance-2-5-260628"
NAME = "Seedance 2.5 · DreamKey"
ENDPOINT = "https://studio.dreamkey.cn/gateway/v1"
RATES = {"480p": "45.5", "720p": "45.5", "1080p": "50.05", "4k": "20.15"}
VIDEO_RATES = {"480p": "27.3", "720p": "27.3", "1080p": "29.9", "4k": "12.35"}
TOKENS_PER_SECOND = {"480p": "9608", "720p": "21600", "1080p": "48600", "4k": "194400"}
RATIOS = ["adaptive", "16:9", "9:16", "1:1", "4:3", "3:4", "21:9"]


def receipt_ratio(value):
    """An adaptive output may report the reduced pixel ratio (854x480 -> 427:240).

    This non-sensitive receipt format is intentionally separate from the input enum.
    """
    if value in RATIOS:
        return True
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,3}:[1-9][0-9]{0,3}", value):
        return False
    width, height = map(int, value.split(":"))
    return max(width, height) <= min(8192, 4 * min(width, height))


# Match official defaults. The playground can explicitly select 480p/5s.
EMPTY_PROMPT = "\u2063"
DEFAULT_PARAMS = {"resolution": "720p", "ratio": "adaptive", "duration": -1, "generate_audio": True}
PUBLIC_DEFAULTS = {**DEFAULT_PARAMS, "watermark": False, "return_last_frame": False,
    "draft": False, "output_format": "mp4", "omni_reference_task_type": "auto",
    "service_tier": "default", "execution_expires_after": 172800, "priority": 0}
# The reference mode is conditional. All other ordinary-task defaults must be
# explicit even for clients using /generations instead of the Ark-shaped API.
SUBMIT_DEFAULTS = {k: v for k, v in PUBLIC_DEFAULTS.items() if k != "omni_reference_task_type"}
WAVE_DEFAULTS = {"resolution": "720p", "duration": 5, "aspect_ratio": "16:9",
                 "generate_audio": True, "output_format": "mp4"}
PARAMETERS = {
    "resolution": {"type": "string", "enum": list(RATES)},
    "ratio": {"type": "string", "enum": RATIOS},
    "duration": {"type": "integer", "enum": [-1, *range(4, 31)]},
    "seed": {"type": "integer", "minimum": -1, "maximum": 2147483647},
    "generate_audio": {"type": "boolean"}, "watermark": {"type": "boolean"},
    "return_last_frame": {"type": "boolean"}, "draft": {"type": "boolean"},
    "draft_task_id": {"type": "string", "minLength": 1, "maxLength": 64},
    "output_format": {"type": "string", "enum": ["mp4", "mov"]},
    "omni_reference_task_type": {"type": "string", "enum": ["auto", "reference", "edit", "extend"]},
    "service_tier": {"type": "string", "enum": ["default"]},
    "execution_expires_after": {"type": "integer", "minimum": 3600, "maximum": 259200},
    "priority": {"type": "integer", "minimum": 0, "maximum": 9},
    "callback_url": {"type": "string", "format": "uri", "maxLength": 2048},
    "safety_identifier": {"type": "string", "minLength": 1, "maxLength": 64},
    "web_search": {"type": "boolean"},
}
NATIVE_FIELDS = {"resolution", "ratio", "duration", "seed", "generate_audio", "watermark", "return_last_frame"}
OPTION_FIELDS = set(PARAMETERS) - NATIVE_FIELDS
REUSE_FORBIDDEN = {"duration", "ratio", "generate_audio", "omni_reference_task_type", "seed", "web_search"}


# Only decode a contiguous, recognized suffix. Never remove prose in the middle
# of a prompt or let gateway flags override the fields used to price a task.
_FLAGS = {"rs": "resolution", "rt": "ratio", "dur": "duration", "wm": "watermark"}
_FLAG_NAMES = "|".join((*_FLAGS, *PARAMETERS, "tools", "aspect_ratio")).replace("_", "[-_]")
_FLAG = re.compile(r"(?<!\S)--(" + _FLAG_NAMES + r")(?:(\s+|=)(\S*))?$")


def prompt_options(text, explicit):
    options = {}
    while match := _FLAG.search(text):
        key, separator, value = match.groups()
        key = _FLAGS.get(key, key).replace("-", "_")
        text = text[:match.start()].rstrip()
        if key not in _FLAGS.values() or not value or separator == "=":
            raise ValueError(f"请通过独立 JSON 字段传入 {key}，不要写在提示词中")
        if key == "duration" and re.fullmatch(r"-?\d{1,2}", value):
            value = int(value)
        if key == "watermark" and value in ("true", "false"):
            value = value == "true"
        elif value not in PARAMETERS[key].get("enum", ()):
            raise ValueError(f"提示词中的 {key} 无效，请通过独立 JSON 字段传入")
        options.setdefault(key, value)
    return text, {**options, **explicit}


def public_protocol():
    return {"available": True, "base_path": "/api/open/v1", "model": MODEL_ID,
        "submit_path": "/contents/generations/tasks", "compatibility": "partial",
        "ark_base_path": "/api/v3", "methods": ["POST", "GET", "GET /{id}", "DELETE /{id}"],
        "unsupported": ["external_ark_assets", "external_endpoint_id", "service_tier=flex", "cancel_after_dispatch"],
        "callback_url": "public HTTPS, port 443", "asset_scope": "current_application",
        "request_bytes": 64 * 1024**2, "media": {
            "image": {"sources": ["url", "base64", "asset"], "formats": ["jpeg", "png", "webp", "bmp", "tiff", "gif", "heic", "heif"],
                      "sides_px": [300, 6000], "aspect_ratio": [0.4, 2.5]},
            "video": {"sources": ["url", "asset"], "formats": ["mp4", "mov"], "video_codecs": ["h264", "hevc"],
                      "audio_codecs": {"mp4": ["aac", "mp3"], "mov": ["aac", "mp3", "pcm"]},
                      "sides_px": [300, 6000], "aspect_ratio": [0.4, 2.5], "pixels": [407696, 8847360],
                      "fps": [24, 60], "duration_seconds": [2, 30], "edit_min_seconds": 4, "total_seconds": 30},
            "audio": {"sources": ["url", "base64", "asset"], "formats": ["wav", "mp3"],
                      "duration_seconds": [2, 30], "total_seconds": 30}}}


def input_schema():
    return {"type": "object", "properties": deepcopy(PARAMETERS), "additionalProperties": False}


def official_schema():
    properties = {key: deepcopy(value) for key, value in PARAMETERS.items() if key not in {"draft_task_id", "web_search"}}
    for key, value in PUBLIC_DEFAULTS.items():
        properties[key]['default'] = value
    properties["callback_url"].update(pattern="^https://", description="公网 HTTPS 回调，返回与任务查询一致的 JSON")
    content = [{"type": "object", "properties": {"type": {"const": "text"}, "text": {"type": "string", "maxLength": 20000}},
        "required": ["type", "text"], "additionalProperties": False},
        {"type": "object", "properties": {"type": {"const": "draft_task"}, "draft_task": {"type": "object",
            "properties": {"id": {"type": "string", "description": "本应用成功生成的 HiSpeed Draft 任务号"}},
            "required": ["id"], "additionalProperties": False}}, "required": ["type", "draft_task"], "additionalProperties": False}]
    for kind, roles in (("image", ["first_frame", "last_frame", "reference_image"]),
                        ("video", ["reference_video"]), ("audio", ["reference_audio"])):
        field = kind + "_url"
        content.append({"type": "object", "properties": {"type": {"const": field},
            field: {"oneOf": [
                {"type": "object", "properties": {"url": {"type": "string", "description": "公网 HTTP/HTTPS 或当前应用 asset://<file_id>" + ("；支持 data:...;base64,..." if kind != "video" else "")}}, "required": ["url"], "additionalProperties": False},
                {"type": "object", "properties": {"file_id": {"type": "integer", "minimum": 1}}, "required": ["file_id"], "additionalProperties": False}]},
            "role": {"type": "string", "enum": roles}}, "required": ["type", field, *(["role"] if kind != "image" else [])], "additionalProperties": False})
    properties.update(model={"type": "string", "enum": [MODEL_ID]},
        content={"type": "array", "minItems": 1, "items": {"oneOf": content}},
        tools={"type": "array", "maxItems": 1, "items": {"type": "object", "properties": {"type": {"const": "web_search"}}, "required": ["type"], "additionalProperties": False}},
        max_points={"type": "integer", "minimum": 0, "maximum": 2**63 - 1})
    return {"type": "object", "properties": properties, "required": ["model", "content"], "additionalProperties": False}


def file_rules():
    return {"min_files": 0, "max_files": 50, "roles": [
        {"role": role, "type": kind, "required": False, "max_count": count, "max_bytes": limit}
        for role, kind, count, limit in [
            ("first_frame", "image", 1, 30 * 1024**2 - 1),
            ("last_frame", "image", 1, 30 * 1024**2 - 1),
            ("reference_image", "image", 30, 30 * 1024**2 - 1),
            ("reference_video", "video", 10, 200 * 1024**2),
            ("reference_audio", "audio", 10, 15 * 1024**2),
        ]]}


def capabilities():
    return {"modes": ["text_to_video", "image_to_video", "first_last", "reference_to_video", "video_to_video", "video_edit", "video_extend"],
        "resolutions": list(RATES), "ratios": RATIOS.copy(), "durations": [-1, *range(4, 31)],
        "max_reference_images": 30, "max_reference_videos": 10, "max_reference_audios": 10,
        "max_reference_materials": 50, "parameters": [*NATIVE_FIELDS, "provider_options"],
        "supports_generate_audio": True}


def pricing():
    # A task-specific positive estimate replaces this rule before reservation.
    # Settlement requires the actual token receipt, never this placeholder.
    rule = {"strategy": "fixed", "price": "1"}
    return {"version": 1, "enabled": True, "currency": "CNY", "cost_basis": "effective",
        "quote_rule": rule.copy(), "settlement_rule": rule.copy(),
        "provider_price_source": ENDPOINT + "/models/" + MODEL_ID,
        "provider_price_version": "2026-12-11-dreamkey-65-percent-token-cny"}


def cost(tokens, resolution, has_video, *, rates=None):
    table = rates or (VIDEO_RATES if has_video else RATES)
    value = Decimal(str(tokens))
    if not value.is_finite() or value <= 0 or value != value.to_integral_value():
        raise ValueError("Token 用量回执无效")
    return value * Decimal(table[resolution]) / Decimal(1000000)


def validate(params, roles):
    """Cross-field rules shared by preflight and provider submission."""
    if not isinstance(params, dict) or set(params) - PARAMETERS.keys():
        raise ValueError("Seedance 2.5 参数类型或取值无效")
    # AIEND's production image does not include jsonschema. Keep this scalar
    # contract dependency-free; the backend also checks the published Schema.
    types = {"string": str, "integer": int, "boolean": bool}
    for name, value in params.items():
        spec = PARAMETERS[name]
        if type(value) is not types[spec["type"]]:
            raise ValueError(f"Seedance 2.5 参数 {name} 类型无效")
        if "enum" in spec and value not in spec["enum"]:
            raise ValueError(f"Seedance 2.5 参数 {name} 取值无效")
        if spec["type"] == "string" and not spec.get("minLength", 1) <= len(value) <= spec.get("maxLength", 2048):
            raise ValueError(f"Seedance 2.5 参数 {name} 长度无效")
        if spec["type"] == "integer" and (value < spec.get("minimum", -(2**63)) or value > spec.get("maximum", 2**63 - 1)):
            raise ValueError(f"Seedance 2.5 参数 {name} 超出允许范围")
    if params.get("callback_url"):
        url = urlsplit(params["callback_url"])
        if url.scheme not in {"http", "https"} or not url.hostname or url.username or url.password:
            raise ValueError("callback_url 必须是 HTTP/HTTPS 地址")
    if params.get("safety_identifier") and not re.fullmatch(r"[!-~]{1,64}", params["safety_identifier"]):
        raise ValueError("safety_identifier 须为英文字符串")
    counts = {role: roles.count(role) for role in set(roles)}
    images = sum(counts.get(role, 0) for role in ("reference_image", "first_frame", "last_frame"))
    if (set(roles) - {r["role"] for r in file_rules()["roles"]} or len(roles) > 50 or images > 30
            or counts.get("reference_video", 0) > 10 or counts.get("reference_audio", 0) > 10):
        raise ValueError("Seedance 2.5 参考素材类型或数量超出限制")
    if counts.get("first_frame", 0) > 1 or counts.get("last_frame", 0) > 1:
        raise ValueError("首帧和尾帧各最多一张")
    if counts.get("last_frame") and not counts.get("first_frame"):
        raise ValueError("尾帧需要同时提供首帧")
    frames = counts.get("first_frame", 0) + counts.get("last_frame", 0)
    if frames and frames != len(roles):
        raise ValueError("首尾帧不能与全模态参考混用")
    if frames and params.get("ratio", "adaptive") != "adaptive":
        raise ValueError("首帧/首尾帧仅支持 ratio=adaptive")
    mode = params.get("omni_reference_task_type", "auto")
    if mode in {"edit", "extend"}:
        if not counts.get("reference_video") or params.get("ratio", "adaptive") != "adaptive":
            raise ValueError("编辑/延长需要参考视频及 ratio=adaptive")
        if mode == "edit" and params.get("duration", -1) != -1:
            raise ValueError("视频编辑需要 duration=-1")
    if params.get("web_search") and roles:
        raise ValueError("联网搜索仅支持纯文本生成")
    if params.get("draft") and params.get("resolution", "720p") != "480p":
        raise ValueError("Draft 样片仅支持 480p")
    if params.get("draft_task_id"):
        if roles or params.get("draft") or REUSE_FORBIDDEN.intersection(params):
            raise ValueError("Draft 复用不能重复传入提示词、素材或样片自动复用的参数")
        if params.get("resolution") not in {"1080p", "4k"}:
            raise ValueError("Draft 正式成片仅支持 1080p/4k")


def build_params(request, context):
    options = dict(request.provider_options or {})
    if set(options) - OPTION_FIELDS:
        raise ValueError("DreamKey 不支持指定的 Provider 参数")
    params = {name: getattr(request, name) for name in NATIVE_FIELDS if getattr(request, name) is not None}
    params.update(options)
    params.pop("callback_url", None)  # Never forward customer destinations.
    if not options.get("draft_task_id"):
        params = {**SUBMIT_DEFAULTS, **params}
        # Resolve weak flags only before quoting. A private/legacy caller must
        # never change an already priced job via unparsed prompt suffixes.
        if _FLAG.search(request.prompt):
            raise ValueError("请通过独立 JSON 字段传入视频参数")
    roles = [image.role for image in request.images] + ["reference_video"] * len(request.videos) + ["reference_audio"] * len(request.audios)
    # Existing Canvas clients predate the official adaptive-only frame rule.
    # HiSpeed validates explicit public parameters before reaching this seam.
    if any(role in {"first_frame", "last_frame"} for role in roles):
        params["ratio"] = "adaptive"
    validate(params, roles)
    if request.fps is not None or request.guidance_scale is not None:
        raise ValueError("Seedance 2.5 不支持 fps/guidance_scale")
    draft_id = params.pop("draft_task_id", None)
    content = []
    if draft_id:
        content = [{"type": "draft_task", "draft_task": {"id": draft_id}}]
    else:
        if request.prompt.strip() and request.prompt != EMPTY_PROMPT:
            content.append({"type": "text", "text": request.prompt})
        for kind, sources in (("image", request.images), ("video", request.videos), ("audio", request.audios)):
            for source in sources:
                url = source.url if kind == "image" else source
                parsed = urlsplit(url)
                if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                    raise ValueError("素材需先转换为可访问的 HTTP/HTTPS URL")
                content.append({"type": kind + "_url", kind + "_url": {"url": url},
                    "role": source.role if kind == "image" else "reference_" + kind})
    if params.pop("web_search", False):
        params["tools"] = [{"type": "web_search"}]
    return {"model": context.model_id, "content": content, **params}
