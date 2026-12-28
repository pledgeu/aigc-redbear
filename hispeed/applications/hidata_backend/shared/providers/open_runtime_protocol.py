"""Compile supplier capability cards into a bounded HiSpeed publication contract.

No endpoint, credential, price or executable mapping comes from customer input.
The original supplier parameter names remain behind the publication boundary.
"""
from copy import deepcopy
import json
from math import isfinite
import re

PROTOCOL = "token6688_runtime_v1"
TASKS = {"image": "text_to_image", "video": "text_to_video", "audio": "text_to_audio",
         "chat": "text_to_text", "embedding": "text_to_text", "rerank": "text_to_text"}
RESERVED = {"prompt", "text", "negative_prompt", "model", "images", "videos", "audios", "audio", "reference_audio",
            "url", "endpoint", "headers", "method", "path", "parameters", "provider_options",
            "input_files", "api_key", "authorization", "max_points", "enable_sync_mode", "enable_base64_output",
            "first_frame", "last_frame", "image", "image_url", "image_urls"}

# Published snapshots predate frame_reference_exclusive. The supplier also
# prohibits audio in frame modes via max_items_by_mode on Kling and MAGI.
_AUDIO_NEEDS_VISUAL = {"wan-3-0", "minimax-h3", "seedance-2-0-promo", "seedance-2-0-special"}
_AUDIO_NEEDS_IMAGE = {"seedance-2-0-official", "seedance-2-5-special"}
_SEEDANCE_25 = {"seedance-2-5", "seedance-2-5-promo", "seedance-2-5-special"}
_COMBINED_LIMITS = {"kling-v4": 15, "magi-2": 17}
_KLING_FLASH_DURATIONS = {str(n) for n in range(3, 21)}
_FRAME_AUDIO_EXCLUSIVE = _AUDIO_NEEDS_VISUAL | _AUDIO_NEEDS_IMAGE | _SEEDANCE_25 | {
    "wan-3-0-special", "kling-v4", "magi-2", "magi-2-special"}


def parameter_schema(spec, _depth=0):
    if not isinstance(spec, dict) or _depth > 12:
        raise ValueError("Invalid supplier parameter structure")
    kind = spec.get("type", "string")
    choices = spec.get("enum")
    def enum_type(values):
        if not isinstance(values, list) or not values:
            raise ValueError("Invalid supplier enum")
        if all(type(x) is bool for x in values): return "boolean"
        if all(type(x) is int for x in values): return "integer"
        if all(type(x) in {int, float} for x in values): return "number"
        if all(isinstance(x, str) for x in values): return "string"
        raise ValueError("Mixed supplier enum types")
    if kind == "multi_enum":
        item = {"type": enum_type(choices), "enum": deepcopy(choices)} if choices else {"type": "string"}
        rule = {"type": "array", "items": item, "maxItems": min(spec.get("max_items", 50), 50)}
    else:
        types = {"int": "integer", "integer": "integer", "bool": "boolean", "boolean": "boolean",
            "number": "number", "float": "number", "double": "number", "string": "string", "str": "string",
            "text": "string", "textarea": "string", "enum": "string", "array": "array", "object": "object"}
        if kind not in types:
            raise ValueError("Unsupported supplier parameter type")
        datatype = types[kind]
        if choices:
            inferred = enum_type(choices)
            # Enum UI fields may contain typed numeric/boolean choices. Explicit
            # numeric/string fields keep their type; inconsistent cards are blocked.
            if kind == "enum": datatype = inferred
            elif inferred != datatype and not (datatype == "number" and inferred == "integer"):
                raise ValueError("Supplier enum does not match declared type")
        rule = {"type": datatype}
        if choices: rule["enum"] = deepcopy(choices)
        if datatype in {"integer", "number"}:
            for source, target in (("min", "minimum"), ("max", "maximum"), ("minimum", "minimum"), ("maximum", "maximum"), ("multipleOf", "multipleOf")):
                if type(spec.get(source)) in {int, float}: rule[target] = spec[source]
        elif datatype == "string":
            rule["maxLength"] = min(spec.get("max_length", spec.get("maxLength", 20000)), 20000)
            if "minLength" in spec: rule["minLength"] = spec["minLength"]
        elif datatype == "array":
            if not isinstance(spec.get("items"), dict): raise ValueError("Array items schema is required")
            rule["items"] = parameter_schema(spec["items"], _depth+1)
            rule["maxItems"] = min(spec.get("max_items", spec.get("maxItems", 50)), 50)
            if "minItems" in spec: rule["minItems"] = spec["minItems"]
        elif datatype == "object":
            fields = spec.get("properties", {})
            if not isinstance(fields, dict) or len(fields) > 100: raise ValueError("Invalid object properties")
            rule.update(properties={name: parameter_schema(value, _depth+1) for name, value in fields.items()},
                additionalProperties=spec.get("additionalProperties", False), maxProperties=min(spec.get("maxProperties", 100), 100))
            if "required" in spec: rule["required"] = deepcopy(spec["required"])
    label = spec.get("label") or ""
    rule["title"] = label.get("zh", label.get("en", "")) if isinstance(label, dict) else label
    if spec.get("description"): rule["description"] = spec["description"][:2000]
    default = spec.get("default")
    if default is None:
        default = next((x["value"] for x in spec.get("options", []) if x.get("is_default")), None)
    if default is not None: rule["default"] = deepcopy(default)
    return rule


def compile_card(card, price=None):
    category = card.get("type", card.get("category"))
    name = card.get("id", card.get("name"))
    if category not in TASKS or not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,150}", name):
        raise ValueError("Invalid supplier capability card")
    original = card.get("param_schema") or {x["name"]: x for x in card.get("params", [])}
    properties, defaults, mapping, required, bindings, required_groups = {}, {}, {}, [], [], []
    prompt_field = "input" if category == "audio" and name not in {"music", "voice-design", "voice-clone", "whisper-1"} else "prompt"
    for field, definition in original.items():
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", field) or not isinstance(definition, dict):
            raise ValueError("Invalid supplier parameter")
        if field in {"prompt", "text", "input"}:
            prompt_field = field
            continue
        if definition.get("type") == "upload" or definition.get("value_format") == "media_url":
            kind = "audio" if any(x in field for x in ("audio", "sample")) else "video" if "video" in field or field == "url" and category == "video" else "image"
            role = "supplier_" + field
            label = definition.get("label") or field
            binding = {"role": role, "field": field, "type": kind,
                "label": label.get("zh", field) if isinstance(label, dict) else label,
                "required": bool(definition.get("required") and not definition.get("available_when")),
                "max_count": min(definition.get("max_items", 1), 50),
                "max_bytes": min(definition.get("max_bytes", 200 * 1024 * 1024), 200 * 1024 * 1024),
                "array": definition.get("type") == "upload" and field in {"images", "videos", "audios", "attachments"}}
            if field == "attachments":
                group = []
                for media_type, title in (("image", "图片"), ("video", "视频"), ("audio", "音频")):
                    group.append(role + "_" + media_type)
                    bindings.append({**binding, "role": group[-1], "type": media_type,
                                     "label": binding["label"] + " · " + title, "required": False})
                if binding["required"]: required_groups.append(group)
            else:
                bindings.append(binding)
            continue
        public = "supplier_" + field if field in RESERVED else field
        rule = parameter_schema(definition)
        properties[public], mapping[public] = rule, field
        if "default" in rule:
            defaults[public] = deepcopy(rule["default"])
        if definition.get("required") and not definition.get("available_when"):
            required.append(public)
    if category == "chat":
        properties.update(max_tokens={"type": "integer", "minimum": 1, "maximum": 8192, "default": 512},
            temperature={"type": "number", "minimum": 0, "maximum": 2})
        mapping.update(max_tokens="max_tokens", temperature="temperature")
        defaults["max_tokens"] = 512
    if category == "embedding":
        properties["dimensions"] = {"type": "integer", "minimum": 32, "maximum": 4096}
        mapping["dimensions"] = "dimensions"
    if category == "rerank":
        properties.update(documents={"type": "array", "minItems": 1, "maxItems": 64,
            "items": {"type": "string", "minLength": 1, "maxLength": 4096}},
            top_n={"type": "integer", "minimum": 1, "maximum": 64}, return_documents={"type": "boolean"})
        mapping.update(documents="documents", top_n="top_n", return_documents="return_documents"); required.append("documents")
    if name == "voice-clone":
        properties.update(consent_agreed={"type": "boolean", "enum": [True]},
                          consent_statement_version={"type": "string", "minLength": 1, "maxLength": 100})
        mapping.update(consent_agreed="consent_agreed", consent_statement_version="consent_statement_version")
        required.extend(["consent_agreed", "consent_statement_version"])
    kind = "text" if category in {"chat", "embedding", "rerank"} or name in {"whisper-1", "voice-clone"} else category
    task = TASKS[category] if kind != "text" else "text_to_text"
    mode = properties.get("mode", {})
    text_mode = "text-to-video" if category == "video" else "text-to-image"
    if text_mode in mode.get("enum", []) and not any(x["required"] for x in bindings) and not required_groups:
        mode["default"] = defaults["mode"] = text_mode
    pricing = deepcopy(price or {})
    for channel in pricing.get("channel_groups", []):
        # Health samples do not change a model's API or price contract.
        for metric in ("avg_response_seconds", "stats_source", "success_rate_24h", "lane_no"):
            channel.pop(metric, None)
        # For token models this is a rolling representative request cost, not a
        # tariff. The supplier's per-million token prices are authoritative.
        if any(key.startswith("user_price_per_million_") for key in channel):
            channel.pop("user_price_rmb", None)
    if pricing.get("channel_groups"):
        pricing["channel_groups"].sort(key=lambda channel: json.dumps(channel, sort_keys=True))
    catalog = {"name": name, "category": category, "kind": kind, "task_type": task,
        "contract_source": card.get("contract_source", "supplier_capability_card"),
        "prompt_field": prompt_field, "parameter_map": mapping, "defaults": defaults,
        "input_schema": {"type": "object", "properties": properties, "required": required, "additionalProperties": False},
        "file_inputs": {"min_files": len(required_groups) + sum(1 for x in bindings if x["required"]),
            "max_files": min(50, sum({x["field"]: x["max_count"] for x in bindings}.values())), "roles": bindings,
            "required_groups": required_groups},
        "display_name": card.get("display_name_zh") or card.get("display_name") or name,
        "description": (card.get("description_zh") or card.get("description") or "")[:2000],
        "pricing": pricing,
        "max_prompt_chars": min(card.get("max_prompt_chars", 20000), 1600 if category == "rerank" else 20000)}
    # Only store overrides so reimporting unchanged cards does not create
    # publication revisions for models already covered by the legacy rule.
    exclusive = card.get("frame_reference_exclusive")
    if (category == "video" and any(x["type"] == "audio" for x in bindings)
            and type(exclusive) is bool and exclusive != (name in _FRAME_AUDIO_EXCLUSIVE)):
        catalog["frame_reference_exclusive"] = exclusive
    return catalog


def suggested_image_mode(choices, count):
    modes = ("image-edit", "image-to-image")
    modes = ("multi-reference", *modes) if count > 1 else (*modes, "multi-reference")
    return next((mode for mode in modes if mode in choices), None)


# These cards expose a source clip for continuation only. Their "reference"
# option combines stills, unlike the multimodal models with the same option.
EXTEND_ONLY_VIDEO = {"muse-video", "flux-3-video", "grok-imagine-video", "veo-4-omni"}
_MUSE_PRESETS = ("style_preset", "skill_preset", "mute_voice")
_MUSE_INACTIVE = {
    "director": _MUSE_PRESETS,
    "extend": (*_MUSE_PRESETS, "duration", "resolution", "aspect_ratio"),
}


def _muse_parameters(catalog, mode, supplied, defaults, images):
    # Existing clients send the defaults even for controls hidden in this mode.
    # Accept those, but do not silently discard an explicit incompatible choice.
    initial = {**catalog["defaults"], **defaults}
    for field in _MUSE_INACTIVE.get(mode, ()):
        if field not in supplied or supplied[field] == initial.get(field):
            continue
        if field == "duration" and supplied[field] in ("10", "20"):
            continue
        raise ValueError(f"当前生成方式不支持 {field}，请移除该参数")
    if mode == "extend":
        rule = catalog["input_schema"]["properties"].get("duration", {})
        if "20" in rule.get("enum", ()):
            # Extension has a fixed final length. Record it in task history.
            return {**supplied, "duration": "20"}
        return supplied
    duration = supplied.get("duration", initial.get("duration"))
    ratio = supplied.get("aspect_ratio", initial.get("aspect_ratio"))
    if mode == "director":
        if images > 6:
            raise ValueError("导演模式最多支持 6 张参考图片")
        if duration not in ("10", "20", "30", "60") or ratio not in ("16:9", "9:16", "1:1"):
            raise ValueError("导演模式时长请选择 10、20、30 或 60 秒，比例请选择 16:9、9:16 或 1:1")
    if mode == "reference" and images > 4 and duration != "10":
        raise ValueError("参考图片超过 4 张时，请选择 10 秒")
    if ratio in ("3:2", "2:3") and (duration != "10" or mode not in ("text-to-video", "reference")):
        raise ValueError("3:2 和 2:3 仅支持 10 秒的文生视频或参考素材生成")
    skills = supplied.get("skill_preset", initial.get("skill_preset"))
    if isinstance(skills, list) and "none" in skills and len(skills) > 1:
        raise ValueError("关闭技能（none）不能与其他技能同时选择")
    return supplied


def _unavailable_video_modes(name, quality, resolution):
    # Pinned publications contain the union of the supplier's quality tiers.
    # Filter this union both for automatic mode selection and explicit requests.
    if name == "kling-v4" and quality == "flash":
        return ("first-last", "keyframes")
    if ((name in {"seedance-2-5-promo", "seedance-2-5-special"} and quality == "flash")
            or (name == "seedance-2-5-special" and quality == "标准" and resolution in ("480p", "1080p"))
            or (name == "seedance-2-0-special" and quality == "高清")):
        return ("first-frame",)
    return ()


def _video_mode(choices, images, videos, total, extend_only):
    if videos and extend_only:
        return "extend"
    if not videos and (images == total or "reference" not in choices):
        if images == 1:
            for option in ("first-frame", "image-to-video"):
                if option in choices:
                    return option
        if images == 2 and "first-last" in choices:
            return "first-last"
    if "reference" in choices:
        return "reference"
    if videos == total == 1 and "extend" in choices:
        return "extend"
    return None


def _validate_reference_audio(catalog, mode, quality, images, videos):
    name = catalog["name"]
    exclusive = catalog.get("frame_reference_exclusive", name in _FRAME_AUDIO_EXCLUSIVE)
    if exclusive and mode in {"first-frame", "image-to-video", "first-last"}:
        raise ValueError("此模型的首帧或首尾帧模式不支持参考音频，请切换到参考生成模式")
    if mode == "reference":
        if name in _AUDIO_NEEDS_VISUAL and not (images or videos):
            raise ValueError("此模型的参考音频需搭配至少一张图片或一段视频")
        if name in _AUDIO_NEEDS_IMAGE and not images:
            raise ValueError("此模型的参考音频需搭配至少一张图片")
    if name == "kling-v4" and (mode != "reference" or quality == "flash"):
        raise ValueError("可灵 4.0 仅标准版参考生成模式支持参考音频")


def _validate_video_inputs(catalog, mode, params, images, videos, audios):
    name = catalog["name"]
    quality = params.get("quality")
    resolution = params.get("resolution")
    if audios:
        _validate_reference_audio(catalog, mode, quality, images, videos)
    total = images + videos + audios
    if name in _COMBINED_LIMITS and total > _COMBINED_LIMITS[name]:
        raise ValueError(f"此模型的图片、视频和音频合计最多支持 {_COMBINED_LIMITS[name]} 份")
    if mode == "extend" and name in {"seedance-2-5", "seedance-2-0-official", "kling-v4"} and videos != 1:
        raise ValueError("视频续写需要且仅支持一段源视频")
    if name == "kling-v4":
        if mode == "keyframes" and (not 2 <= images <= 10 or images != total):
            raise ValueError("多关键帧模式仅支持按顺序上传 2 至 10 张图片")
        if mode == "extend" and images:
            raise ValueError("可灵 4.0 续写不支持额外参考图")
        if params.get("keep_original_audio") is True and (mode != "reference" or not videos):
            raise ValueError("保留原声需要使用参考生成模式并上传参考视频")
        if quality == "flash" and total:
            if resolution is not None and resolution != "720p":
                raise ValueError("可灵 4.0 Flash 档位仅支持 720p")
            duration = params.get("duration")
            if mode != "edit" and duration is not None and str(duration) not in _KLING_FLASH_DURATIONS:
                raise ValueError("可灵 4.0 Flash 档位时长请选择 3 至 20 秒")
    if not total:
        return
    flash = name in _SEEDANCE_25 and quality == "flash"
    if flash and (images > 10 or videos > 5 or audios > 5):
        raise ValueError("Seedance 2.5 Flash 最多支持 10 张参考图、5 段参考视频和 5 段参考音频")
    if name == "seedance-2-5-special" and quality == "标准" and resolution == "480p" and (videos or audios):
        raise ValueError("标准档 480p 仅支持参考图片，使用视频或音频时请选择 720p 或切换到 Flash 档")
    fast = name in {"seedance-2-0-official", "seedance-2-0-promo"} and quality in ("mini", "fast")
    if (flash or fast) and resolution not in (None, "480p", "720p"):
        raise ValueError("当前档位仅支持 480p 或 720p，请切换清晰度或档位")
    ratio = params.get("aspect_ratio")
    if name == "seedance-2-0-special":
        if quality == "高清" and ratio not in (None, "16:9", "21:9", "9:16"):
            raise ValueError("高清档参考生成请选择 16:9、21:9 或 9:16")
        if quality == "标准" and audios and resolution == "480p":
            raise ValueError("标准档使用参考音频时，请选择 720p")
    if name == "seedance-2-0-promo" and quality == "标准" and ratio == "adaptive":
        raise ValueError("标准档不支持自适应比例，请指定画面比例")
    if name == "wan-3-0-special" and (videos or audios) and resolution == "480p":
        raise ValueError("此模型的 480p 档不支持参考视频或音频，请选择 720p 或 1080p")


def media_parameters(catalog, supplied, inputs, defaults):
    """Choose the media mode before schema validation, quoting and reservation.

    Keep the original request intact for idempotent replays. Explicit modes
    always take precedence, including when they conflict with the inputs.
    """
    category = catalog["category"]
    if category == "chat" and inputs and supplied.get("messages"):
        raise ValueError("带参考素材时请使用 prompt 和 input_files，不能同时传入 messages")
    if category not in {"image", "video"}:
        return supplied
    mode_field = next((name for name, target in catalog["parameter_map"].items() if target == "mode"), None)
    if not mode_field:
        return supplied
    spec = catalog["input_schema"]["properties"][mode_field]
    choices = spec.get("enum", [])
    mode = supplied.get(mode_field, defaults.get(mode_field, spec.get("default")))
    types = {spec["role"]: spec["type"] for spec in catalog["file_inputs"]["roles"]}
    kinds = [types.get(item.role if hasattr(item, "role") else item.get("role")) for item in inputs]
    images, videos = kinds.count("image"), kinds.count("video")
    extend_only = catalog["name"] in EXTEND_ONLY_VIDEO and "extend" in choices
    if category == "video":
        params = {**catalog.get("defaults", {}), **defaults, **supplied}
        unavailable = _unavailable_video_modes(catalog["name"], params.get("quality"), params.get("resolution"))
        choices = [option for option in choices if option not in unavailable]
    text_modes = ("text-to-image", "text-to-video")
    if inputs and mode_field not in supplied and (mode is None or mode in text_modes):
        if category == "image":
            inferred = suggested_image_mode(choices, images) if images == len(inputs) else None
        else:
            inferred = _video_mode(choices, images, videos, len(inputs), extend_only)
        if inferred:
            mode = inferred
            supplied = {**supplied, mode_field: mode}
    if not isinstance(mode, str):
        return supplied  # Parameter type errors belong to the publication schema.
    if mode in text_modes and inputs:
        raise ValueError("纯文本生成模式不能带参考素材，请切换生成模式或移除素材")
    if category == "video" and mode in unavailable:
        if catalog["name"] == "seedance-2-5-special" and params.get("quality") == "标准":
            raise ValueError("标准档位的首帧模式请选择 720p，或切换到参考生成模式")
        raise ValueError("当前档位不支持所选生成模式，请切换档位或使用参考生成模式")
    if mode in {"image-edit", "image-to-image", "multi-reference", "layer-decompose"} and not images:
        raise ValueError("当前图生图模式至少需要一张输入图片")
    if catalog["name"] == "kling-v4" and mode == "first-frame":
        if not 1 <= images <= 10:
            raise ValueError("可灵 4.0 首帧模式需要一张首帧图，可另加最多 9 张参考图")
    elif mode in {"first-frame", "image-to-video"} and images != 1:
        raise ValueError("当前图生视频模式需要一张首帧图片")
    if mode == "first-last" and images != 2:
        raise ValueError("首尾帧模式需要两张图片，按首帧、尾帧顺序上传")
    if mode in {"first-frame", "image-to-video", "first-last"} and videos:
        raise ValueError("首帧或首尾帧模式不能同时使用参考视频")
    if category == "video":
        _validate_video_inputs(catalog, mode, params, images, videos, kinds.count("audio"))
    if category == "video" and mode in {"edit", "extend"} and "video" in types.values() and not videos:
        raise ValueError("视频编辑或续写模式需要提供源视频")
    if extend_only and videos:
        if catalog["name"] == "muse-video":
            if mode != "extend" or videos != 1 or images > 1 or videos + images != len(inputs):
                raise ValueError("此模型的源视频仅用于续写，需要一段视频，可另加一张参考图")
        elif mode != "extend" or len(inputs) != 1:
            raise ValueError("此模型的源视频仅用于续写，请选择续写模式并只上传一段视频")
    if mode == "reference" and not inputs:
        raise ValueError("参考生成模式至少需要一个输入素材")
    if catalog["name"] == "muse-video":
        return _muse_parameters(catalog, mode, supplied, defaults, images)
    return supplied


def _media_seconds(item):
    metadata = item.get("media_info")
    for value in (item.get("duration"), metadata.get("duration") if isinstance(metadata, dict) else None):
        if isinstance(value, bool):
            continue
        try:
            seconds = float(value)
        except (TypeError, ValueError, OverflowError):
            continue
        if isfinite(seconds) and seconds > 0:
            return seconds
    return 0


def runtime_payload(catalog, model_id, prompt, parameters, inputs, client_id=""):
    params = {target: deepcopy(parameters[source]) for source, target in catalog["parameter_map"].items() if source in parameters}
    params[catalog["prompt_field"]] = prompt
    roles = catalog["file_inputs"]["roles"]
    visited = set()
    for spec in roles:
        if spec["field"] in visited: continue
        visited.add(spec["field"])
        accepted_roles = {x["role"] for x in roles if x["field"] == spec["field"]}
        files = [x for x in inputs if x.get("role") in accepted_roles]
        if files:
            params[spec["field"]] = [x["public_url"] for x in files] if spec["array"] else files[0]["public_url"]
    # Older fragmented MP4 uploads may only have a duration in the probe.
    video_seconds = sum(_media_seconds(x) for x in inputs if x.get("file_type") == "video")
    if video_seconds:
        params["video_total_duration_sec"] = video_seconds
    category = catalog["category"]
    if category == "video":
        if model_id == "muse-video":
            for field in _MUSE_INACTIVE.get(params.get("mode"), ()):
                params.pop(field, None)
        # Both estimate and submit derive this from the same verified files.
        # Never quote a partial total when a legacy input has no duration.
        params.pop("audio_total_duration_sec", None)
        audio_roles = {spec["role"] for spec in roles if spec["type"] == "audio"}
        durations = [_media_seconds(x) for x in inputs
                     if x.get("role") in audio_roles and x.get("file_type") == "audio"]
        seconds = round(sum(durations), 6)
        if seconds and isfinite(seconds) and all(durations):
            params["audio_total_duration_sec"] = seconds
    body = {"model_id": model_id, "modality": category, "params": params}
    if category == "image":
        image_roles = {spec["role"] for spec in roles if spec["type"] == "image"}
        images = [item["public_url"] for item in inputs if item.get("role") in image_roles]
        body["operation"] = "edit" if images else "generate"
        if images:
            # Runtime's edit envelope requires source URLs in attachments even
            # when the model capability card names its parameter "images".
            body["attachments"] = images
    elif category == "audio":
        body["operation"] = "generate" if model_id == "music" else "transcribe" if model_id == "whisper-1" else "speech"
        if model_id == "voice-design": body["operation"] = "voice_design"
    elif category == "chat":
        from .open_chat_protocol import CHAT_FIELDS
        params.update({name: deepcopy(value) for name, value in parameters.items() if name in CHAT_FIELDS})
        params.setdefault("messages", [{"role": "user", "content": prompt}])
        body["async"] = True
    if client_id: body["client_request_id"] = client_id
    return body
