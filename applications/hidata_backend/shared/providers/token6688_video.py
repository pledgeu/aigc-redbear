"""Explicitly selected 视频 lanes and validated model parameters.

Quote and submit share this envelope builder. Never widen the saved lane set
when a vendor removes a capability or a lane becomes unavailable.
"""
from copy import deepcopy
from collections import ChainMap
import json
from pathlib import Path
from urllib.parse import urlparse

from .token6688 import Token6688Error, amount, request

CATALOG = json.loads(Path(__file__).with_name("token6688_video_catalog.json").read_text())
MODELS = CATALOG["models"]
STABLE_CATALOG = json.loads(Path(__file__).with_name("token6688_stable_video_catalog.json").read_text())
STABLE_MODELS = STABLE_CATALOG["models"]
ALL_MODELS = ChainMap(STABLE_MODELS, MODELS)
PROVIDER = "token6688_video"
STABLE_PROVIDER = STABLE_CATALOG["provider_code"]
SALE = {"mode": "multiplier", "multiplier": "1.6"}


def call(method, path, **kwargs):
    return request(method, path, key_env="TOKEN6688_VIDEO_API_KEY", label="AI工坊视频", **kwargs)


def call_for_provider(provider, method, path, **kwargs):
    if provider == STABLE_PROVIDER:
        return request(method, path, key_env=STABLE_CATALOG["credential_env"], label="视频稳定", **kwargs)
    if provider != PROVIDER:
        _fail("未知视频供应商")
    return call(method, path, **kwargs)


def provider_for_model(code):
    return STABLE_PROVIDER if code in STABLE_MODELS else PROVIDER


def _fail(message):
    raise Token6688Error(message)


def _durations(values, media, rules, mode):
    urls = values.get(media) or []
    if not urls:
        return 0
    durations = values.get(f"{media}_durations") or []
    if len(durations) != len(urls):
        _fail("参考音视频缺少时长，请重新上传素材")
    seconds = [amount(v) for v in durations]
    minimum = rules.get("min_duration_sec_by_mode", {}).get(mode, rules.get("min_duration_sec", 0))
    if any(v <= 0 or v < minimum for v in seconds):
        _fail(f"参考{media}单段时长不符合模型要求")
    total = sum(seconds)
    limit = rules.get("max_total_duration_sec", float("inf"))
    if total > limit:
        kind = "音频" if media == "audios" else "视频"
        _fail(f"参考{kind}总时长超过{limit:g}秒，请裁剪后重试。")
    return total


def build_body(code, values):
    if code not in ALL_MODELS:
        _fail("未知 AI工坊视频模型")
    spec = ALL_MODELS[code]
    stable = code in STABLE_MODELS
    if stable and len(values.get("prompt") or "") > spec["max_prompt_chars"]:
        _fail("提示词超过当前视频模型长度上限")
    options = dict(values.get("provider_options") or {})
    quoted_lanes = options.pop("_quoted_lane_ids", None)
    allowed = {"mode", "quality", "videos_durations", "audios_durations", "_quoted_lane_ids"}
    if spec["model"] == "mu-video":
        allowed |= {"style_preset", "skill_preset", "mute_voice"}
    if set(options) - allowed:
        _fail("当前视频模型不支持这些供应商参数")
    for field in ("negative_prompt", "fps", "seed", "guidance_scale", "watermark", "return_last_frame"):
        if values.get(field) is not None:
            _fail(f"当前视频渠道不支持 {field}")
    images = list(values.get("images") or [])
    videos = list(values.get("videos") or [])
    audios = list(values.get("audios") or [])
    first = [i for i in images if i.get("role") == "first_frame"]
    last = [i for i in images if i.get("role") == "last_frame"]
    refs = [i for i in images if i.get("role", "reference_image") == "reference_image"]
    if len(first) + len(last) + len(refs) != len(images):
        _fail("视频图片角色无效")
    if first or last:
        if len(first) != 1 or len(last) > 1 or refs or videos or audios:
            _fail("首帧或首尾帧不能混用其他参考素材")
        mode = "first-last" if last else "first-frame"
        images = first + last
    else:
        mode = "reference" if images or videos or audios else "text-to-video"
    declared = options.pop("mode", None) or values.get("generation_mode")
    if declared == "first_last_frame":
        declared = "first-last" if last else "first-frame"
    declared = {"video_extend": "extend", "video_edit": "edit", "omni_reference": "reference",
                "text_to_video": "text-to-video", "first_frame": "first-frame", "first_last": "first-last",
                "first_last_frame": "first-last", "reference_to_video": "reference"}.get(declared, declared)
    if declared in {"extend", "director", "edit"}:
        if first or last:
            _fail("此生成模式不能使用首尾帧角色")
        mode = declared
    elif declared and declared != mode and not (declared == "reference" and mode == "text-to-video"):
        _fail("所选生成模式与参考素材角色不一致")
    extending_mu = spec["model"] == "mu-video" and mode == "extend"
    default_duration = 20 if extending_mu else spec["defaults"]["duration"]
    params = {"duration": values.get("duration") if values.get("duration") is not None else default_duration,
              "resolution": values.get("resolution") or spec["defaults"]["resolution"],
              "aspect_ratio": values.get("ratio") or spec["defaults"]["ratio"], "mode": mode, "count": 1,
              "images": [i["url"] for i in images], "videos": videos, "audios": audios}
    # These modes derive geometry from the input. Do not advertise or route on
    # a user ratio that the vendor silently ignores.
    if extending_mu or (mode == "first-frame" and spec["model"] in {"viduq4", "seedance-2-5-promo"}):
        params.pop("aspect_ratio")
    if extending_mu:
        params.pop("resolution")
    # Canvas's typed compatibility envelope represents whole seconds as float.
    # Normalize the outgoing envelope only; keep stored params and hashes stable.
    if isinstance(params["duration"], float) and params["duration"].is_integer():
        params["duration"] = int(params["duration"])
    if isinstance(params["duration"], bool) or not isinstance(params["duration"], int):
        _fail("视频时长必须是整数秒")
    qualities = spec["params"].get("quality", {}).get("enum")
    if qualities:
        params["quality"] = options.pop("quality", None) or spec.get("fixed_quality") or ("flash" if spec["model"] == "seedance-2-5-special" and params["resolution"] == "480p" else qualities[0])
    elif options.pop("quality", None) is not None:
        _fail("当前视频模型不支持版本档位")
    duration_values = {media: options.pop(f"{media}_durations", None) for media in ("videos", "audios")}
    for field, value in options.items():
        rule = spec["params"].get(field, {})
        if mode not in rule.get("available_when", {}).get("mode", [mode]):
            _fail(f"当前生成模式不支持 {field}")
        if field == "mute_voice" and not isinstance(value, bool):
            _fail("静音选项必须为布尔值")
        if field == "skill_preset":
            if not isinstance(value, list) or not value or len(value) > rule["max_items"]:
                _fail("镜头技能必须为非空列表且不超过16项")
            if any(v not in rule["enum"] for v in value) or len(set(value)) != len(value):
                _fail("镜头技能无效或重复")
            if len(value) > 1 and any(v in rule["exclusive_options"] for v in value):
                _fail("不使用技能不能与其他技能混选")
    params.update(options)
    if stable and spec["model"] in {"seedance-2-0-official", "seedance-2-0-promo"}:
        audio = values.get("generate_audio")
        if audio is not None and not isinstance(audio, bool):
            _fail("生成音轨选项必须为布尔值")
        params["generate_audio"] = True if audio is None else audio
    if stable and spec["model"] == "seedance-2-0-official":
        if mode == "extend" and len(videos) != 1:
            _fail("视频延续需要且仅接受一段参考视频")
        if mode == "edit" and not (videos and refs):
            _fail("视频编辑需要参考视频和参考图片")
        if mode == "edit":
            seconds = _durations({"videos": videos, "videos_durations": duration_values["videos"]}, "videos", spec["params"]["videos"], mode)
            params["duration"] = min(map(int, spec["params"]["duration"]["enum"]), key=lambda n: (abs(n - seconds), n))
    if stable and params.get("aspect_ratio") == "adaptive" and not images:
        _fail("跟随参考图比例需要提供图片")
    for field, value in params.items():
        rule = spec["params"].get(field, {})
        if rule.get("enum") and field != "skill_preset" and str(value) not in rule["enum"]:
            _fail(f"当前模型不支持 {field}={value}")
    for field in ("images", "videos", "audios"):
        rule = spec["params"].get(field, {})
        limit = min(rule.get("max_items", 0), rule.get("max_items_by_mode", {}).get(mode, rule.get("max_items", 0)),
                    rule.get("max_items_by_quality", {}).get(params.get("quality"), rule.get("max_items", 0)))
        if len(params[field]) > limit:
            _fail(f"当前模式的{field}素材数量超过上限")
        if rule.get("max_combined_items") and len(images) + len(videos) + len(audios) > rule["max_combined_items"]:
            _fail("参考素材总数超过模型上限")
        for url in params[field]:
            parsed = urlparse(url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                _fail("视频参考素材必须使用 HTTP/HTTPS 地址")
    if mode in {"reference", "first-frame", "first-last"} and not (images or videos or audios):
        _fail("当前模式需要参考素材")
    if spec["model"] == "viduq4" and not images:
        _fail("Vidu Q4 必须提供首帧或参考图片")
    if audios and not (images or videos):
        _fail("参考音频必须同时提供图片或视频")
    if audios and spec["model"] == "seedance-2-5-special" and not images:
        _fail("Seedance 2.5 按次渠道的参考音频须同时提供参考图")
    if spec["model"] == "mu-video":
        if mode == "director" and (params["duration"] not in {10, 20, 30, 60} or params.get("aspect_ratio") not in {"16:9", "9:16", "1:1"}):
            _fail("MU 导演模式仅支持 10/20/30/60 秒和 16:9、9:16、1:1")
        if params.get("aspect_ratio") in {"3:2", "2:3"} and (params["duration"] != 10 or mode not in {"text-to-video", "reference"}):
            _fail("MU 3:2 / 2:3 仅支持 10 秒文生或参考生")
        if len(images) > 4 and mode == "reference" and params["duration"] != 10:
            _fail("MU 超过四张参考图仅支持 10 秒")
        if mode == "extend" and (len(videos) != 1 or params["duration"] != 20):
            _fail("MU 视频续写需一段不超过 10 秒的源视频，成片固定 20 秒")
    for media in ("videos", "audios"):
        seconds = _durations({media: params[media], f"{media}_durations": duration_values[media]}, media, spec["params"].get(media, {}), mode)
        if seconds:
            params[f"{media[:-1]}_total_duration_sec"] = float(seconds)
        combined = spec["params"].get(media, {}).get("max_ref_plus_output_sec")
        if combined and seconds and seconds + params["duration"] > combined:
            _fail("参考视频与生成视频时长之和超过模型上限")
    if stable and all(spec["params"].get(media, {}).get("combined_duration_budget") for media in ("videos", "audios")):
        if params.get("video_total_duration_sec", 0) + params.get("audio_total_duration_sec", 0) > 15:
            _fail("参考视频与音频总时长不能超过15秒")
    candidates = []
    for lane, schema in spec["channels"].items():
        valid = True
        for field, value in params.items():
            if field in schema and field not in {"video_total_duration_sec", "audio_total_duration_sec"}:
                values_to_check = value if isinstance(value, list) else [value]
                if any((str(v).lower() if isinstance(v, bool) else str(v)) not in schema[field] for v in values_to_check):
                    valid = False
        for media in ("images", "videos", "audios"):
            cap = max(map(int, schema.get(f"max_{media}", [spec["params"].get(media, {}).get("max_items", 0)])))
            if len(params[media]) > cap:
                valid = False
        if "max_ref_materials" in schema and len(images) + len(videos) + len(audios) > max(map(int, schema["max_ref_materials"])):
            valid = False
        if "ref_video_over_output_sec" in schema and params.get("video_total_duration_sec", 0) > params["duration"] + float(schema["ref_video_over_output_sec"][0]):
            valid = False
        if "ref_media_total_duration_sec" in schema and params.get("video_total_duration_sec", 0) + params.get("audio_total_duration_sec", 0) > float(schema["ref_media_total_duration_sec"][0]):
            valid = False
        if stable and "video_total_duration_sec" in schema and params.get("video_total_duration_sec", 0) > max(map(float, schema["video_total_duration_sec"])):
            valid = False
        if valid:
            candidates.append(lane)
    if not candidates:
        _fail("已选渠道不支持当前比例、时长、清晰度或素材组合，请调整参数")
    if quoted_lanes is not None:
        if not isinstance(quoted_lanes, list) or not quoted_lanes or any(lane not in spec["channels"] for lane in quoted_lanes):
            _fail("报价渠道快照无效，请重新报价")
        candidates = [lane for lane in quoted_lanes if lane in candidates]
        if not candidates:
            _fail("报价渠道不支持当前参数，请重新报价")
    params["lane_ids"] = candidates
    return {"model": spec["model"], "prompt": values.get("prompt") or "", "params": params}


def pricing(code):
    catalog = STABLE_CATALOG if code in STABLE_MODELS else CATALOG
    catalog = {**catalog, "captured_at": ALL_MODELS[code].get("captured_at", catalog["captured_at"])}
    receipt_settlement = code == "token6688-viduq4"
    basis = "actual_receipt" if receipt_settlement else "selected_channel_max"
    return {"version": 1, "enabled": True, "currency": "CNY", "cost_basis": "effective",
            "quote_rule": {"strategy": "provider_quote", "sale_basis": basis},
            "settlement_rule": {"strategy": "provider_quote", "sale_basis": basis},
            "provider_price_source": "https://wxs.token6688.com/v1/pricing-estimate",
            "provider_price_version": catalog["captured_at"],
            "provider_price_snapshot": {"key_name": catalog["key_name"], "captured_at": catalog["captured_at"],
                "channels": list(ALL_MODELS[code]["channels"]), "samples": deepcopy(ALL_MODELS[code]["price_samples"]),
                "sale_basis": "唯一已选 BB6 实扣 × 1.6；按供应商冻结上限预留，多余退回" if receipt_settlement else "相同参数下所选渠道最高成本 × 1.6；实际支出单独记录",
                **({"billing_basis": "single_selected_channel_actual_receipt",
                    "verified_receipts": deepcopy(ALL_MODELS[code].get("verified_receipts", []))} if receipt_settlement else {})}}


def capabilities(code):
    spec = ALL_MODELS[code]
    def union(field):
        advertised = spec["params"].get(field, {}).get("enum")
        return list(dict.fromkeys(v for s in spec["channels"].values() for v in s.get(field, [])
            if not advertised or v in advertised))
    modes = union("mode")
    mapped = {"text-to-video": "text_to_video", "first-frame": "image_to_video", "first-last": "first_last",
              "reference": "reference_to_video", "extend": "video_extend", "edit": "video_edit", "director": "director"}
    result = {"modes": [mapped[m] for m in modes if m in mapped], "resolutions": union("resolution"),
              "ratios": union("aspect_ratio"), "durations": sorted(map(int, union("duration"))),
              "qualities": None, "parameters": ["resolution", "ratio", "duration", "provider_options"],
              "supports_generate_audio": False,
              "video_parameter_rules": {"model": spec["model"], "channels": deepcopy(spec["channels"]),
                  **({"fixed_quality": spec["fixed_quality"]} if spec.get("fixed_quality") else {}),
                  "media": {media: {key: deepcopy(value) for key, value in spec["params"].get(media, {}).items()
                      if key in {"max_items", "max_items_by_mode", "max_items_by_quality", "max_total_duration_sec", "max_ref_plus_output_sec"}}
                      for media in ("images", "videos", "audios")}},
              "usage_notes": ["所选渠道中相同参数最高成本×1.6定价，实际支出另记",
                "各渠道支持组合不同，提交前校验；原生音轨由模型生成",
                "参考音视频必须有时长；首尾帧不能混用其他参考素材"]}
    if "first-last" in modes and "image_to_video" not in result["modes"]:
        result["modes"].append("image_to_video")
    for media in ("images", "videos", "audios"):
        result[f"max_reference_{media}"] = max(int(v) for s in spec["channels"].values() for v in s.get(f"max_{media}", [spec["params"].get(media, {}).get("max_items", 0)]))
    if result["max_reference_videos"]:
        result["modes"].append("video_to_video")
    if code in STABLE_MODELS:
        audio = spec["model"] in {"seedance-2-0-official", "seedance-2-0-promo"}
        result["supports_generate_audio"] = audio
        if audio:
            result["parameters"].append("generate_audio")
        result["usage_notes"].append("版本档位随所选模型固定，不会自动更换版本")
        if spec["model"] == "seedance-2-0-official":
            result["usage_notes"].append("编辑时长按参考视频总长就近取4–15秒；延续时长为新增部分；参考视频另计成本")
        if spec["model"] == "seedance-2-5-special":
            result["usage_notes"].append("标准和Flash均为720p、固定30秒；首帧模式仅标准版支持")
        if spec["model"] == "happywan":
            result["usage_notes"].extend([
                "5–45秒逐秒可选；当前已选渠道仅16:9和21:9，480p/720p/1080p",
                "参考图片最多40张；视频和音频各最多10段、单段至少2秒、各合计不超过45秒；素材合计最多50项",
                "带参考视频时供应商成本翻倍，售价仍为实时成本×1.6；原生音轨自动生成",
            ])
    elif spec["model"] == "seedance-2-5-special":
        result["usage_notes"].append("480p 为 Flash（不支持参考视频），720p 为标准版；均固定30秒")
    if spec["model"] == "mu-video":
        result["usage_notes"].append("3:2/2:3 和超过4张参考图仅10秒；续写固定20秒；导演模式最多6张参考图")
    if spec["model"] == "viduq4":
        result["usage_notes"].append("按供应商费用上限预留积分；完成后按唯一已选 BB6 实扣×1.6结算，多余积分退回")
    return result
