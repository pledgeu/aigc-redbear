"""Publishable operations are the intersection of the DB catalog and configured AIEND handlers."""
from copy import deepcopy

from pydantic import ValidationError

from applications.hidata_backend.hidata_common_backend.src.config.aiend_client import AiendClientError, aiend_client
from applications.hidata_backend.hidata_common_backend.src.config.model_capabilities import get_model_capabilities
from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel
from applications.hidata_backend.hidata_common_backend.src.schema.open_platform_schema import (
    PARAMETERS_BY_TASK, resolve_parameters, validate_publication_parameters,
)
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import ModelPricingConfigSchema
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.providers import token6688, token6688_audio, token6688_video
from applications.hidata_backend.shared.providers.open_image_protocol import PROTOCOL

TTS = "doubao-seed-tts-2-0"
SYSTEM_VOICES = ("zh_female_vv_uranus_bigtts", "zh_male_m191_uranus_bigtts")
ENUM_FIELDS = {"resolution": "resolutions", "ratio": "ratios", "duration": "durations",
               "size": "resolutions", "quality": "qualities"}


def registered_models():
    return (AiModel.objects.select_related("provider")
            .filter(status=1, provider__status=1, model_type__in=("image", "audio", "video"))
            .exclude(provider__code__in=(PROTOCOL, "open_media_v1")).order_by("code"))


def _rules(model, task, caps):
    allowed = PARAMETERS_BY_TASK[task]
    if model.code == TTS:
        # Only system voices belong to a cross-tenant published model.
        voices = list(SYSTEM_VOICES)
        configured = (model.default_params or {}).get("speaker")
        if isinstance(configured, str) and configured.endswith("_bigtts") and configured not in voices:
            voices.append(configured)
        return {
            "speaker": {"type": "string", "enum": voices},
            "output_format": {"type": "string", "enum": ["mp3", "ogg", "opus", "pcm"]},
            "sample_rate": {"type": "integer", "enum": [8000, 16000, 24000, 48000]},
            "bit_rate": {"type": "integer", "minimum": 8000, "maximum": 512000},
            "speed": {"type": "number", "minimum": 0.5, "maximum": 2},
            "volume": {"type": "number", "minimum": 0.5, "maximum": 2},
            "pitch": {"type": "number", "minimum": -12, "maximum": 12},
        }
    if model.code == token6688_audio.MODEL:
        music = {key: {"type": allowed[key]} for key in sorted(token6688_audio.MUSIC_FIELDS)}
        music["music_mode"]["enum"] = ["song", "instrumental"]
        music["vocal_gender"]["enum"] = ["auto", "m", "f"]
        return music
    rules = {}
    for key, options in ENUM_FIELDS.items():
        choices = caps.get(options)
        if key in allowed and key in caps.get("parameters", ()) and choices:
            rules[key] = {"type": allowed[key], "enum": list(choices)}
    # Some edit adapters derive the ratio from the input. Keep input-based operations portable.
    if task.startswith("image_to_"):
        rules.pop("ratio", None)
    supports_image_format = (model.provider.code == "huoshanfangzhou" or model.code == "ws-grok-image-quality"
                             or (model.code == "ws-grok-image" and task == "text_to_image"))
    if task.endswith("_to_image") and supports_image_format and "output_format" in caps.get("parameters", ()):
        rules["output_format"] = {"type": "string", "enum": ["png", "jpeg"]}
    if model.provider.code == "alibailian" and model.code.startswith("vidu-q3-"):
        rules["generate_audio"] = {"type": "boolean"}
    return rules


def _video_defaults(model, rules):
    # Pass the same explicit duration/resolution to pricing and to the supplier.
    if model.code in token6688_video.MODELS:
        options = token6688_video.MODELS[model.code]["defaults"]
    elif model.code in token6688.MODELS:
        options = {"resolution": "1080p", "duration": token6688.MODELS[model.code]["duration"]}
    else:
        options = {"resolution": "720p", "duration": 6 if model.code.startswith("ws-grok") else 5}
    defaults = {}
    for key in ("duration", "resolution"):
        if key in rules:
            choices = rules[key]["enum"]
            defaults[key] = options[key] if options[key] in choices else choices[0]
    return defaults


def _candidate(model, task):
    if model.code == "dreamkey-seedance-2-5" and task == "text_to_video":
        from applications.hidata_backend.shared.providers import dreamkey
        return {"model_code": model.code, "name": model.name, "task_type": task, "modality": "video",
            "parameters": deepcopy(dreamkey.PARAMETERS), "defaults": {}, "input_schema": dreamkey.input_schema()}
    caps = get_model_capabilities(model.code, model.provider.code)
    modes = set(caps.get("modes", ()))
    if task not in PARAMETERS_BY_TASK:
        return None
    input_type, output_type = task.split("_to_")
    aliases = {"image_to_image": {"image_edit"}, "image_to_video": {"reference_to_video"}}
    if not (modes & ({task} | aliases.get(task, set()))):
        return None
    if (input_type not in (model.input_types or []) or output_type != model.model_type
            or output_type not in (model.output_types or [])):
        return None
    rules = _rules(model, task, caps)
    defaults = _video_defaults(model, rules) if output_type == "video" else {}
    saved = model.default_params or {}
    for key, rule in rules.items():
        if key in saved:
            value = saved[key]
            try:
                resolve_parameters({key: rule}, {}, {key: value})
            except ValueError:
                continue
            defaults[key] = value
    if model.code == TTS:
        defaults.setdefault("speaker", SYSTEM_VOICES[0])
        defaults.setdefault("output_format", "mp3")
    return {"model_code": model.code, "name": model.name, "task_type": task, "modality": model.model_type,
            "parameters": rules, "defaults": defaults}


def eligible_operations(models):
    sources = {}
    for model in models:
        if not model.provider or model.provider.code == PROTOCOL:
            continue
        try:
            pricing = ModelPricingConfigSchema.model_validate(model.pricing_config or {})
        except ValidationError:
            continue
        if not pricing.enabled:
            continue
        if model.code in token6688.MODELS and pricing.quote_rule.strategy != "provider_quote":
            # MAGI rejects stale fixed tariffs before any supplier estimate can be obtained.
            continue
        sources[(model.provider.code, model.code, model.model_type)] = model
    refs = list(sources)
    result = []
    for offset in range(0, len(refs), 256):
        batch = [{"provider": p, "model": c, "modality": m} for p, c, m in refs[offset:offset + 256]]
        try:
            response = aiend_client.describe_models(batch)
        except AiendClientError:
            raise BusinessException("当前无法向执行服务核实模型，请稍后再试", 503) from None
        if not isinstance(response.get("items"), list):
            raise BusinessException("模型执行服务返回的能力信息无效", 503)
        for item in response["items"]:
            model = sources.get((item["provider"], item["model"], item["modality"]))
            if model:
                for task in item["task_types"]:
                    candidate = _candidate(model, task)
                    if candidate:
                        result.append(candidate)
    return result


def _restrict_rules(parameters, available):
    for key, rule in parameters.items():
        actual = available.get(key)
        if actual is None:
            raise BusinessException(f"此模型未开放参数 {key}", 422)
        choices = rule.get("enum")
        if "enum" in actual and (not choices or not set(choices).issubset(actual["enum"])):
            raise BusinessException(f"参数 {key} 须使用模型公布的枚举", 422)
        for bound in ("minimum", "maximum"):
            if bound not in actual:
                continue
            limit = actual[bound]
            if choices:
                values = choices
            elif bound in rule:
                values = [rule[bound]]
            else:
                raise BusinessException(f"参数 {key} 缺少模型要求的范围", 422)
            if (bound == "minimum" and min(values) < limit) or (bound == "maximum" and max(values) > limit):
                raise BusinessException(f"参数 {key} 超出模型能力范围", 422)


def registered_contract(model, task, requested_rules, requested_defaults):
    ready = next((row for row in eligible_operations([model]) if row["task_type"] == task), None)
    if ready is None:
        raise BusinessException("模型未就绪或不支持此公开任务类型", 422)
    rules, defaults = deepcopy(requested_rules), deepcopy(requested_defaults)
    available = ready["parameters"]
    if model.code == "dreamkey-seedance-2-5":
        from jsonschema import Draft202012Validator
        from applications.hidata_backend.shared.providers import dreamkey
        _restrict_rules(rules, available)
        if any(spec.get("type") != available[name]["type"] for name, spec in rules.items()):
            raise BusinessException("Seedance 参数类型不可修改", 422)
        if not Draft202012Validator(dreamkey.input_schema()).is_valid(defaults):
            raise BusinessException("Seedance 默认参数无效", 422)
        return rules, defaults
    if model.code == TTS:
        for key, fallback in (("speaker", (model.default_params or {}).get("speaker")), ("output_format", "mp3")):
            value = defaults.get(key, rules.get(key, {}).get("default", fallback))
            if not isinstance(value, str) or value not in available[key]["enum"]:
                raise BusinessException("请设置可用的系统音色与输出格式", 422)
            rules.setdefault(key, {"type": "string", "enum": [value]})
            defaults[key] = value
    if model.model_type == "video":
        for key in ("duration", "resolution"):
            if key not in ready["defaults"]:
                continue
            value = defaults.get(key, rules.get(key, {}).get("default", ready["defaults"][key]))
            if key in rules and "enum" in rules[key] and value not in rules[key]["enum"]:
                value = rules[key]["enum"][0]
            rules.setdefault(key, {"type": available[key]["type"], "enum": [value]})
            defaults[key] = value
    _restrict_rules(rules, available)
    try:
        validate_publication_parameters(rules, defaults, task)
        values = {**(model.default_params or {}), **resolve_parameters(rules, defaults, {})}
        if model.code == token6688_audio.MODEL:
            token6688_audio.build_params({**values, "text": "示例"})
        if model.code in token6688.MODELS or model.code in token6688_video.MODELS:
            # Build the same envelope as quote/submit without making a pricing or generation call.
            images = []
            if task == "image_to_video":
                modes = get_model_capabilities(model.code, model.provider.code).get("modes", ())
                role = "first_frame" if task in modes else "reference_image"
                images = [{"role": role, "url": "https://example.invalid/frame"}]
            builder = token6688.build_body if model.code in token6688.MODELS else token6688_video.build_body
            builder(model.code, {**values, "prompt": "示例", "images": images})
    except (ValueError, token6688_audio.Token6688Error):
        raise BusinessException("公开参数与模型默认配置不兼容", 422) from None
    return rules, defaults
