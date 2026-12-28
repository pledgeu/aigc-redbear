"""Map quoted public models to native RedBear Hub API contracts.

No URL, callback, or model name is taken from a free-form parameter. The
caller verifies file ownership, pricing, and the configured model catalogue.
"""
from collections import Counter
from ipaddress import ip_address
import json
import re
from urllib.parse import urlsplit

HAPPY_PATH = "/v1/video/generations"
MAGI_PATH = "/v2/generations"
SEEDANCE_PATH = "/api/v3/contents/generations/tasks"
RATIOS = ("16:9", "9:16", "1:1", "4:3", "3:4", "21:9")
FRAMES = ("first_frame", "last_frame")
REFERENCES = ("reference_image", "reference_video", "reference_audio")
ROLE_TYPES = {"first_frame": "image", "last_frame": "image", "reference_image": "image",
              "reference_video": "video", "reference_audio": "audio",
              "supplier_style_refer_image": "image", "supplier_subject_refer_image": "image"}
BOOLEAN_PARAMS = ("watermark", "generate_audio", "return_last_frame", "draft", "enhance_prompt")


def _require(condition, message="模型生成参数或素材组合无效"):
    if not condition:
        raise ValueError(message)


def media_url(value: str) -> str:
    """Check syntax and literal addresses; the media downloader also checks DNS at fetch time."""
    try:
        if not isinstance(value, str) or not 1 <= len(value) <= 8192 or re.search(r"[\s\x00-\x1f\x7f\\#]", value):
            raise ValueError
        url = urlsplit(value)
        host = url.hostname or ""
        if (url.scheme not in ("http", "https") or not host or url.username is not None
                or url.port not in (None, 80 if url.scheme == "http" else 443)
                or "%" in host or url.netloc.endswith(":")):
            raise ValueError
        try:
            address = ip_address(host)
        except ValueError:
            # Forbid alternate numeric IPv4 syntax, single-label and internal DNS names.
            if (len(host) > 253 or not re.fullmatch(
                    r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}", host)
                    or host.endswith((".local", ".internal", ".localhost", ".home.arpa", ".lan"))
                    or re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+))*", host)):
                raise ValueError
        else:
            if not address.is_global or address.is_multicast or address.is_reserved:
                raise ValueError
    except (TypeError, ValueError):
        raise ValueError("请使用有效的公网 HTTP 或 HTTPS 媒体地址") from None
    return value


def remote_model(model: str) -> str:
    return "Seedance 2.0" if model == "seedance2.0" else model


def poll_path(model: str, task_id: str) -> str:
    if model.startswith("kling-"):
        return f"/tasks?task_ids={task_id}"
    if model.startswith("happy"):
        return f"{HAPPY_PATH}/{task_id}"
    if model == "magi-2":
        return f"{MAGI_PATH}/{task_id}"
    if model.startswith("seedance"):
        return f"{SEEDANCE_PATH}/{task_id}"
    raise ValueError("不支持该模型")


def _parameters(params, *allowed):
    _require(params.keys() <= set(allowed), "该模型不支持指定的参数")
    for key in BOOLEAN_PARAMS:
        if key in params:
            _require(type(params[key]) is bool)
    for key in ("duration", "seed", "n", "priority", "execution_expires_after"):
        if key in params:
            _require(type(params[key]) is int)
    if "output_format" in params:
        _require(params["output_format"] in ("mp4", "mov"))


def _media_counts(files, limits, *, frames=False):
    counts = Counter(item["role"] for item in files)
    has_frames = any(counts[k] for k in FRAMES)
    if has_frames:
        _require(frames and counts.keys() <= set(FRAMES) and all(n == 1 for n in counts.values()),
                 "首尾帧不能与参考素材混用")
    else:
        _require(all(counts[role] <= limit for role, limit in zip(REFERENCES, limits, strict=True)),
                 "参考素材超过模型数量限制")
    return counts, has_frames


def _kling_image(prompt, params, files):
    _parameters(params, "ratio", "resolution", "n", "result_type", "series_amount", "skill", "length")
    _require(prompt.strip() and len(prompt) <= (50000 if prompt.isascii() else 21000))
    settings = dict(params)
    skill = settings.get("skill")
    if skill != "webpage":
        _require(all(item["role"] == "reference_image" for item in files))
    resolution = settings.setdefault("resolution", "2k")
    roles = ["refer_image"] * len(files)
    if skill:
        _require(skill in ("webpage", "ecommerce") and resolution in ("1k", "2k"))
        _require(settings.keys() <= {"skill", "resolution", "length"})
        if skill == "webpage":
            _require("length" not in settings and len(files) <= 2)
            roles = [item["role"].removeprefix("supplier_") for item in files]
            _require(set(roles) <= {"style_refer_image", "subject_refer_image"} and len(set(roles)) == len(roles))
        else:
            _require(settings.get("length") in ("short", "medium", "long") and 1 <= len(files) <= 3)
        path = "/long-image-generation/kling-image-4.0"
    else:
        _require("length" not in settings and resolution in ("2k", "4k", "8k") and len(files) <= 10)
        if "ratio" in settings:
            _require(settings["ratio"] in (*RATIOS, "3:2", "2:3", "auto"))
            settings["aspect_ratio"] = settings.pop("ratio")
        result_type = settings.get("result_type", "single")
        if result_type == "series":
            amount = settings.get("series_amount", "auto")
            _require("n" not in settings and (amount == "auto" or type(amount) is int and 2 <= amount <= 10))
        else:
            _require(result_type == "single" and "series_amount" not in settings and 1 <= settings.get("n", 1) <= 9)
        path = "/image-generation/kling-image-4.0"
    contents = [{"type": "prompt", "text": prompt}]
    contents.extend({"type": role, "url": item["url"]} for role, item in zip(roles, files, strict=True))
    return path, {"settings": settings, "contents": contents}


def _kling_video(prompt, params, files):
    _parameters(params, "ratio", "resolution", "duration", "prompt_mode")
    _require(params.get("resolution", "1080p") in ("480p", "1080p"))
    _require(params.get("prompt_mode", "standard") in ("standard", "director"))
    _require(params.get("duration", 5) > 0)
    settings = dict(params)
    if "ratio" in settings:
        _require(settings["ratio"] in ("16:9", "9:16", "1:1"))
        settings["aspect_ratio"] = settings.pop("ratio")
    if not files:
        _require(prompt.strip())
        return "/text-to-video/kling-4.5-preview", {"prompt": prompt, "settings": settings}
    _require(len(files) <= 2 and all(item["type"] == "image" for item in files))
    roles = [item["role"] for item in files]
    _require(roles == list(FRAMES[:len(files)]) or roles == ["reference_image"] * len(files))
    contents = [{"type": FRAMES[index], "url": item["url"]} for index, item in enumerate(files)]
    if prompt.strip():
        contents.append({"type": "prompt", "text": prompt})
    return "/image-to-video/kling-4.5-preview", {"contents": contents, "settings": settings}


def _happyhorse(model, prompt, params, files):
    _parameters(params, "ratio", "resolution", "duration", "watermark")
    _require(prompt.strip() and params.get("duration", 5) > 0)
    _require(params.get("ratio", "16:9") in (*RATIOS, "adaptive"))
    metadata = {k: v for k, v in params.items() if k != "duration"}
    if "watermark" in metadata:
        metadata["watermark"] = str(metadata["watermark"]).lower()
    body = {"model": model, "prompt": prompt, "metadata": metadata}
    if "duration" in params:
        body["duration"] = params["duration"]
    if model == "happyhorse-1.0-video-edit":
        _require(len(files) == 1 and files[0]["type"] == "video")
        metadata["video_urls"] = json.dumps([files[0]["url"]])
    elif model in ("happyhorse-1.1-i2v", "happyhorse-1.1-r2v"):
        _require((files or model.endswith("-i2v")) and all(f["role"] == "reference_image" for f in files))
        if files:
            body["images"] = [item["url"] for item in files]
    else:
        _require(model == "happyhorse-1.1-t2v" and not files)
    return HAPPY_PATH, body


def _check_mode(mode, params, counts):
    _require(mode in ("auto", "reference", "edit", "extend"))
    if mode in ("edit", "extend"):
        _require(counts["reference_video"] and params.get("ratio", "adaptive") == "adaptive")
        _require(mode != "edit" or params.get("duration", -1) == -1)
    if mode == "reference":
        _require(any(counts[role] for role in REFERENCES))


def _happywan(model, prompt, params, files):
    _parameters(params, "ratio", "resolution", "duration", "generate_audio", "watermark", "return_last_frame",
                "output_format", "reference_task_type")
    counts, frames = _media_counts(files, (50, 10, 10), frames=True)
    mode = params.setdefault("reference_task_type", "reference" if files and not frames else "auto")
    _check_mode(mode, params, counts)
    _require((files and not frames) or mode == "auto")
    _require(params.get("resolution", "1080P") in ("480P", "720P", "1080P"))
    _require(params.get("ratio", "adaptive") in (*RATIOS, "adaptive"))
    duration = params.get("duration", -1)
    _require(duration == -1 or 4 <= duration <= 45)
    if "generate_audio" in params:
        params["audio"] = params.pop("generate_audio")
    inputs = {"prompt": prompt} if prompt.strip() else {}
    if files:
        inputs["media"] = [{"type": item["role"], "url": item["url"]} for item in files]
    return HAPPY_PATH, {"model": model, "input": inputs, "parameters": params}


def _magi(prompt, params, files):
    _parameters(params, "ratio", "duration", "resolution", "seed", "generate_audio", "enhance_prompt")
    _media_counts(files, (10, 5, 5))
    _require(prompt.strip() and len(prompt) <= 15000 and 4 <= params.get("duration", 0) <= 30)
    _require(params.get("ratio") in RATIOS and params.get("resolution", "1080p") == "1080p")
    _require(-1 <= params.get("seed", -1) <= 4294967295)
    parts = [{"type": "text", "text": prompt}]
    parts.extend({"type": item["role"], item["type"]: {"url": item["url"]}} for item in files)
    keys = {"ratio": "aspectRatio", "generate_audio": "generateAudio", "enhance_prompt": "enhancePrompt"}
    return MAGI_PATH, {"model": "magi-2", "parts": parts, **{keys.get(k, k): v for k, v in params.items()}}


def _seedance(model, prompt, params, files):
    _parameters(params, "resolution", "ratio", "duration", "generate_audio", "watermark", "output_format",
                "return_last_frame", "omni_reference_task_type", "draft", "priority",
                "execution_expires_after")
    v2 = model.startswith("seedance2.0")
    v25 = "2.5" in model or "2-5" in model
    flash = "flash" in model
    counts, frames = _media_counts(files, (9, 3, 3) if v2 else (10, 5, 5) if flash else (30, 10, 10), frames=True)
    _require(not v2 or not files or counts["reference_audio"] != len(files), "该型号不能仅使用参考音频")
    _require(not frames or counts["first_frame"])
    _require(params.get("ratio", "adaptive") in (*RATIOS, "adaptive"))
    if frames and not v2:
        _require(params.get("ratio", "adaptive") == "adaptive", "首尾帧模式需要自适应比例")
    if "omni_reference_task_type" in params:
        _require(not v2)
        _check_mode(params["omni_reference_task_type"], params, counts)
    duration = params.get("duration", -1)
    _require(duration == -1 or 4 <= duration <= (15 if v2 else 30))
    resolutions = ("480p", "720p", "1080p", "4k")
    if "mini" in model or "fast" in model or (flash and v25):
        resolutions = resolutions[:2]
    elif not v2 and not v25:
        resolutions = resolutions[:3] if flash else resolutions[1:]
    _require(params.get("resolution", "720p") in resolutions)
    _require("watermark" not in params or not model.endswith("-s"))
    _require(params.get("output_format") != "mov" or not v2)
    _require(0 <= params.get("priority", 0) <= 9 and 3600 <= params.get("execution_expires_after", 172800) <= 259200)
    if "draft" in params:
        _require(v25 and (not params["draft"] or params.setdefault("resolution", "480p") == "480p"))
    content = [{"type": "text", "text": prompt}] if prompt.strip() else []
    for item in files:
        kind = item["type"] + "_url"
        content.append({"type": kind, kind: {"url": item["url"]}, "role": item["role"]})
    return SEEDANCE_PATH, {"model": remote_model(model), "content": content, **params}


def build_submission(model: str, prompt: str, parameters: dict, input_files: list[dict]) -> tuple[str, dict]:
    _require(isinstance(model, str) and isinstance(prompt, str) and isinstance(parameters, dict))
    _require(len(prompt) <= (50000 if model == "kling-image-4.0" else 25000))
    _require(isinstance(input_files, list) and len(input_files) <= 70)
    _require(prompt.strip() or input_files)
    for item in input_files:
        _require(isinstance(item, dict) and isinstance(item.get("role"), str)
                 and item.get("role") in ROLE_TYPES and item.get("type") == ROLE_TYPES[item["role"]])
        media_url(item.get("url"))
    params = dict(parameters)
    if model == "qwen3.6-flash":
        _parameters(params, "max_tokens")
        limit = params.get("max_tokens", 1024)
        _require(not input_files and type(limit) is int and 1 <= limit <= 4096)
        return "/v1/chat/completions", {
            "model": model, "messages": [{"role": "user", "content": prompt}],
            "max_tokens": limit, "enable_thinking": False, "stream": False,
        }
    if model in ("kling-image-4.0", "kling-4.5-preview"):
        watermark = params.pop("watermark", None)
        builder = _kling_image if model == "kling-image-4.0" else _kling_video
        path, body = builder(prompt, params, input_files)
        if "watermark" in parameters:
            _require(type(watermark) is bool)
            body["options"] = {"watermark_info": {"enabled": watermark}}
        return path, body
    if model.startswith("happyhorse-"):
        return _happyhorse(model, prompt, params, input_files)
    if model in ("happywan", "happywan-prime"):
        return _happywan(model, prompt, params, input_files)
    if model == "magi-2":
        return _magi(prompt, params, input_files)
    if model.startswith("seedance"):
        return _seedance(model, prompt, params, input_files)
    raise ValueError("不支持该模型")
