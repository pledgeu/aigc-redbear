"""RedBear Hub discovery, metered video reservations and per-call tariffs."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
import json
import re

from applications.hidata_aiend.src.config.env import get_env
from applications.shared import redbearhub_video
from applications.hidata_aiend.src.utils.exception import BusinessException

_RATIOS = ("16:9", "9:16", "1:1", "4:3", "3:4", "21:9")
_VIDEO_SIZES = ("480p", "720p", "1080p", "4k")
_TASKS = ("auto", "reference", "edit", "extend")
_MB = 1024 * 1024


def _choice(*values, default=None):
    spec = {"type": "integer" if type(values[0]) is int else "string", "enum": list(values)}
    if default is not None:
        spec["default"] = default
    return spec


def _role(role, kind, count, *, required=False, max_bytes=None):
    rule = {"role": role, "type": kind, "max_count": count, "required": required}
    if max_bytes is not None:
        rule["max_bytes"] = max_bytes
    return rule


def _frames():
    return [_role("first_frame", "image", 1), _role("last_frame", "image", 1)]


def _references(images, videos, audio):
    return [
        _role("reference_image", "image", images, max_bytes=30 * _MB - 1),
        _role("reference_video", "video", videos, max_bytes=200 * _MB),
        _role("reference_audio", "audio", audio, max_bytes=15 * _MB),
    ]


def _card(model, name, params, roles=(), *, task="text_to_video", maximum=None, required=()):
    return {
        "id": model, "name": name, "description": f"RedBear Hub · {name}",
        "modality": task.split("_to_")[1], "task_type": task, "pricing_unit": "points",
        "file_inputs": {
            "roles": list(roles), "min_files": sum(role["required"] for role in roles),
            "max_files": maximum if maximum is not None else sum(role["max_count"] for role in roles),
        },
        "defaults": {k: v["default"] for k, v in params.items() if "default" in v},
        "parameters": params, "input_schema": {"required": list(required)},
        "protocols": {"native": {"available": True, "model": model}},
    }


def _video_settings(sizes, minimum, maximum, resolution, formats=("mp4", "mov")):
    return {
        "resolution": _choice(*sizes, default=resolution),
        "ratio": _choice(*_RATIOS, "adaptive", default="adaptive"),
        "duration": _choice(-1, *range(minimum, maximum + 1), default=-1),
        "generate_audio": {"type": "boolean", "default": True},
        "watermark": {"type": "boolean", "default": False},
        "return_last_frame": {"type": "boolean", "default": False},
        "output_format": _choice(*formats, default="mp4"),
    }


def _seedance():
    variants = {
        "seedance2.0": _VIDEO_SIZES,
        "seedance2.0-fast": _VIDEO_SIZES[:2],
        "seedance2.0-mini": _VIDEO_SIZES[:2],
        "seedance2.0-huoshan": _VIDEO_SIZES,
        "seedance2.0-mini-huoshan": _VIDEO_SIZES[:2],
        "seedance2.0-s": _VIDEO_SIZES,
        "seedance2.5": _VIDEO_SIZES,
        "seedance-2-5-flash": _VIDEO_SIZES[:2],
        "seedance2.5-huoshan": _VIDEO_SIZES,
        "seedance2.5-s": _VIDEO_SIZES,
        "seedance-2.5-flash-s": _VIDEO_SIZES[:2],
        "seedance2.6": _VIDEO_SIZES[1:],
        "seedance2.6-flash": _VIDEO_SIZES[:3],
        "seedance2.6-s": _VIDEO_SIZES[1:],
    }
    for model, sizes in variants.items():
        v20 = model.startswith("seedance2.0")
        formats = ("mp4",) if v20 else ("mp4", "mov")
        params = _video_settings(sizes, 4, 15 if v20 else 30, "720p", formats)
        params.update(
            priority={"type": "integer", "minimum": 0, "maximum": 9, "default": 0},
            execution_expires_after={"type": "integer", "minimum": 3600, "maximum": 259200,
                                     "default": 172800},
        )
        if not v20:
            params["omni_reference_task_type"] = _choice(*_TASKS, default="auto")
            if not model.startswith("seedance2.6"):
                params["draft"] = {"type": "boolean", "default": False}
        if model.endswith("-s"):
            del params["watermark"]
        limits = (9, 3, 3) if v20 else (10, 5, 5) if "flash" in model else (30, 10, 10)
        frames = [dict(role, max_bytes=30 * _MB - 1) for role in _frames()]
        yield _card(model, model.replace("seedance", "Seedance "), params,
                    frames + _references(*limits), maximum=sum(limits))


def _cards():
    yield _card("kling-image-4.0", "Kling 4.0 图片", {
        "resolution": _choice("2k", "4k", "8k", "1k", default="2k"),
        "ratio": _choice(*_RATIOS, "3:2", "2:3", "auto"),
        "result_type": _choice("single", "series"),
        "n": _choice(*range(1, 10)),
        "series_amount": {"enum": [*range(2, 11), "auto"]},
        "watermark": {"type": "boolean"},
        "skill": _choice("webpage", "ecommerce"),
        "length": _choice("short", "medium", "long"),
    }, [
        _role("reference_image", "image", 10),
        _role("supplier_style_refer_image", "image", 1),
        _role("supplier_subject_refer_image", "image", 1),
    ], task="text_to_image", maximum=10, required=("resolution",))
    # HappyHorse publishes examples, without an exhaustive size or duration menu.
    horse = {
        "resolution": {"type": "string", "default": "720p"},
        "ratio": {"type": "string", "default": "16:9"},
        "duration": {"type": "integer", "minimum": 1, "default": 5},
        "watermark": {"type": "boolean", "default": False},
    }
    yield _card("happyhorse-1.0-video-edit", "HappyHorse 1.0 视频编辑", horse,
                [_role("reference_video", "video", 1, required=True)], task="video_to_video")
    yield _card("happyhorse-1.1-i2v", "HappyHorse 1.1 图生视频", horse,
                [_role("reference_image", "image", 1)], task="image_to_video")
    yield _card("happyhorse-1.1-r2v", "HappyHorse 1.1 参考生视频", horse,
                [_role("reference_image", "image", 50, required=True)], task="image_to_video")
    yield _card("happyhorse-1.1-t2v", "HappyHorse 1.1 文生视频", horse)
    for model, name in (("happywan", "HappyWan"), ("happywan-prime", "HappyWan Prime")):
        # The live gateway rejects clips shorter than 4s despite the documented 2s.
        params = _video_settings(("480P", "720P", "1080P"), 4, 45, "1080P")
        params["reference_task_type"] = _choice(*_TASKS, default="auto")
        yield _card(model, name, params, _frames() + _references(50, 10, 10), maximum=70)
    yield _card("kling-4.5-preview", "Kling 4.5 Preview", {
        "resolution": _choice("480p", "1080p", default="1080p"),
        "ratio": _choice(*_RATIOS[:3], default="16:9"),
        "duration": {"type": "integer", "minimum": 1, "default": 5},
        "prompt_mode": _choice("director", "standard", default="director"),
        "watermark": {"type": "boolean", "default": False},
    }, _frames() + [_role("reference_image", "image", 2)], maximum=2)
    yield _card("magi-2", "MAGI-2", {
        "duration": _choice(*range(4, 31), default=5),
        "ratio": _choice(*_RATIOS, default="16:9"),
        "resolution": _choice("1080p", default="1080p"),
        "generate_audio": {"type": "boolean", "default": True},
        "seed": {"type": "integer", "minimum": -1, "maximum": 4294967295, "default": -1},
        "enhance_prompt": {"type": "boolean"},
    }, _references(10, 5, 5), required=("duration", "ratio"))
    yield from _seedance()
    yield _card("qwen3.6-flash", "Qwen 3.6 Flash", {
        "max_tokens": {"type": "integer", "minimum": 1, "maximum": 4096, "default": 1024},
    }, task="text_to_text")


_MODELS = {card["id"]: card for card in _cards()}
MODEL_IDS = frozenset(_MODELS)


def catalog() -> dict:
    return {"items": [deepcopy(card) for card in _MODELS.values()]}


def available_models() -> dict:
    """Intersect the application's supported payloads with this key's live catalogue."""
    import httpx
    from . import jobs, payloads

    if not (get_env("REDBEARHUB_API_KEY") or "").strip():
        return catalog()
    try:
        response = httpx.get(
            jobs.base_url().removesuffix("/v1") + "/v1/models",
            headers={"Authorization": "Bearer " + api_key()},
            timeout=15, follow_redirects=False, trust_env=False,
        )
        if response.status_code in {401, 403}:
            return {"items": []}
        response.raise_for_status()
        rows = response.json()["data"]
        if not isinstance(rows, list) or not all(
            isinstance(row, dict) and isinstance(row.get("id"), str) and row["id"] for row in rows
        ):
            raise ValueError
        ids = {row["id"] for row in rows}
    except (httpx.HTTPError, ValueError, TypeError, KeyError, RecursionError):
        raise _error("RedBear Hub 模型目录暂时不可用，已保留上次同步的目录", 502) from None
    return {"items": [card for card in catalog()["items"] if payloads.remote_model(card["id"]) in ids]}


def _error(message: str, status=422):
    return BusinessException(message, status, submission_rejected=True)


def api_key() -> str:
    key = (get_env("REDBEARHUB_API_KEY") or "").strip()
    if not re.fullmatch(r"[!-~]+", key):
        raise _error("请配置 REDBEARHUB_API_KEY", 503)
    return key


def check_configuration() -> None:
    from .jobs import base_url

    api_key()
    base_url()


def _points(model: str) -> int:
    try:
        rates = json.loads(get_env("REDBEARHUB_MODEL_POINTS_JSON") or "{}")
    except (ValueError, RecursionError):
        raise _error("REDBEARHUB_MODEL_POINTS_JSON 格式无效", 503) from None
    value = rates.get(model) if isinstance(rates, dict) else None
    if type(value) is not int or not 0 < value < 2**63:
        raise _error(f"请在 REDBEARHUB_MODEL_POINTS_JSON 为 {model} 配置每次调用的正整数积分", 503)
    return value


def _validate_inputs(card, files):
    spec = card["file_inputs"]
    if not isinstance(files, list) or not spec["min_files"] <= len(files) <= spec["max_files"]:
        raise _error("参考素材数量不符合模型要求")
    roles = {role["role"]: role for role in spec["roles"]}
    counts = Counter()
    for item in files:
        if not isinstance(item, dict) or item.keys() != {"role", "type", "url"}:
            raise _error("参考素材格式无效")
        name = item["role"]
        role = roles.get(name) if isinstance(name, str) else None
        if not role or item["type"] != role["type"]:
            raise _error("模型不支持该素材角色或类型")
        if not isinstance(item["url"], str) or not item["url"].startswith("https://"):
            raise _error("请使用可访问的 HTTPS 素材地址")
        counts[name] += 1
        if counts[name] > role["max_count"]:
            raise _error("参考素材数量超过模型限制")
    if any(rule["required"] and not counts[name] for name, rule in roles.items()):
        raise _error("请补充模型要求的参考素材")


def _parameters(card, supplied, files):
    fields = card["parameters"]
    if not isinstance(supplied, dict) or not supplied.keys() <= fields.keys():
        raise _error("该模型不支持指定的参数")
    for key, value in supplied.items():
        spec = fields[key]
        expected = {"string": str, "integer": int, "boolean": bool}.get(spec.get("type"))
        if ((expected and type(value) is not expected)
                or ("enum" in spec and not any(type(value) is type(v) and v == value for v in spec["enum"]))
                or ("minimum" in spec and value < spec["minimum"])
                or ("maximum" in spec and value > spec["maximum"])
                or (isinstance(value, str) and not 0 < len(value.strip()) <= 100)):
            raise _error(f"模型参数 {key} 无效")
    result = {**card["defaults"], **supplied}
    if card["id"].startswith("happywan") and any(f["role"].startswith("reference_") for f in files):
        if result["reference_task_type"] == "auto":
            result["reference_task_type"] = "reference"
    if result.get("draft") and "resolution" not in supplied:
        result["resolution"] = "480p"
    return result


def _prepare(body, *, submitting):
    from .payloads import build_submission

    check_configuration()
    media_key = "input_files" if submitting else "inputs"
    fields = {"model", "parameters", "prompt", media_key}
    model = body.get("model") if isinstance(body, dict) else None
    if not isinstance(model, str) or model not in MODEL_IDS:
        raise _error("RedBear Hub 模型编号无效")
    card = _MODELS[model]
    metered = redbearhub_video.enabled() and card["modality"] == "video"
    if metered:
        fields.add("video_meter")
    if submitting:
        fields.add("max_points")
    if not isinstance(body, dict) or not body.keys() <= fields or (submitting and body.keys() != fields):
        raise _error("RedBear Hub 请求字段无效")
    prompt = body.get("prompt", "")
    files = body.get(media_key, [])
    supplied = body.get("parameters", {})
    _validate_inputs(card, files)
    params = _parameters(card, supplied, files)
    if metered:
        meter = body.get("video_meter")
        if not isinstance(meter, dict):
            raise _error("请更新视频报价", 409)
        try:
            checked = redbearhub_video.reserve(model, params, files, meter.get("video_seconds"),
                                               meter.get("point_value_cny"))
        except ValueError as exc:
            raise _error(str(exc)) from None
        if checked != meter:
            raise _error("视频价格已更新，请重新报价", 409)
        points = checked["reservation"]["points"]
    else:
        points = _points(model)
    if submitting and (type(body.get("max_points")) is not int or body["max_points"] != points):
        raise _error("模型积分已变化，请重新报价", 409)
    try:
        submission = build_submission(model, prompt, params, files)
    except ValueError as exc:
        # Only static validation messages from the adapter may cross this boundary.
        raise _error(str(exc)) from None
    # Backend compares the authorizing request with its exact input. Apply the
    # same adapter defaults at both steps without mutating the caller's values.
    request = {"model": model, "prompt": prompt, "parameters": supplied,
               "input_files": files, "max_points": points}
    if metered:
        request["video_meter"] = checked
    return deepcopy(request), submission


def prepare_quote(body: dict) -> dict:
    request, _ = _prepare(body, submitting=False)
    return {"quoted_points": request["max_points"], "request": request}


def validate_submission(body: dict) -> tuple[str, dict]:
    """Recheck the current tariff and all media constraints immediately before submission."""
    _, submission = _prepare(body, submitting=True)
    return submission
