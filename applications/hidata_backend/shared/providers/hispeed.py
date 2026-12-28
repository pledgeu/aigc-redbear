"""Map gateway models to stable application IDs and Canvas capabilities."""
from decimal import Decimal
from hashlib import sha256
import re

from applications.shared.model_gateway import DISPLAY_NAME, PROVIDER_CODE, REDBEARHUB, REQUEST_KEY

PREFIX = PROVIDER_CODE + "-"


def uses_hispeed_catalog():
    """The standalone installation has no legacy provider switch."""
    return True


def is_allowed(provider_code, model_code=None):
    return not uses_hispeed_catalog() or (
        provider_code == PROVIDER_CODE
        and (model_code is None or isinstance(model_code, str) and model_code.startswith(PREFIX))
    )


def local_code(public_id):
    if not isinstance(public_id, str) or not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,99}", public_id):
        raise ValueError("模型编号无效")
    if not REDBEARHUB and public_id == MODEL_ID:
        return CODE
    code = PREFIX + public_id
    if len(code) > 100 or code == CODE:
        return PREFIX + public_id[:70] + "-" + sha256(public_id.encode()).hexdigest()[:20]
    return code


def catalog_model(item):
    """Persist only the fields required for the native generation protocol."""
    public_id = item["id"]
    model_type = item["modality"]
    if model_type not in ("text", "image", "video", "audio"):
        return None
    protocols = item.get("protocols") or {}
    if (protocols.get("native") or {}).get("available") is False:
        return None
    # Speech recognition and voice enrollment require dedicated workflows.
    if model_type == "text" and (item.get("supplier") or {}).get("category") == "audio":
        return None
    files = item["file_inputs"]
    params = {k: v for k, v in item["parameters"].items()
              if k not in {"callback_url", "draft_task_id", "safety_identifier"}}
    metadata = {
        "id": public_id, "file_inputs": files, "parameters": params,
        "required": (item.get("input_schema") or {}).get("required", []),
        "version": item.get("model_version"), "task_type": item["task_type"],
    }
    return {
        "code": local_code(public_id), "name": (item.get("name") or public_id)[:100],
        "model_type": model_type, "input_types": list(dict.fromkeys(
            ["text", *(r["type"] for r in files["roles"])])),
        "output_types": [model_type],
        "default_params": {k: v for k, v in item["defaults"].items() if k in params},
        "pricing_config": {
            "version": 1, "enabled": True, "currency": "CNY", "cost_basis": "effective",
            "quote_rule": {"strategy": "provider_quote"},
            "settlement_rule": {"strategy": "provider_quote", "sale_basis": "actual_receipt"},
            PROVIDER_CODE: metadata,
        },
    }


def catalog_capabilities(metadata, model_type):
    files, params = metadata["file_inputs"], metadata["parameters"]
    roles = files["roles"]
    max_files = files["max_files"]
    counts = {kind: min(max_files, sum(r["max_count"] for r in roles if r["type"] == kind))
              for kind in ("image", "video", "audio")}
    if REDBEARHUB and any(r["role"] == "first_frame" for r in roles):
        frames = sum(r["max_count"] for r in roles if r["role"] in ("first_frame", "last_frame"))
        counts["image"] = min(max_files, max(frames, counts["image"] - frames))
    modes = [] if files["min_files"] else [metadata["task_type"]]
    if model_type == "image" and counts["image"]:
        modes.append("image_edit")
    if model_type == "video":
        if counts["image"]:
            modes.extend(["image_to_video", "reference_to_video"])
            if counts["image"] > 1:
                modes.append("first_last_frame")
        if counts["video"]:
            modes.append("video_to_video")
    def choices(*names):
        return next((params[name]["enum"] for name in names if params.get(name, {}).get("enum")), [])
    ratios = choices("ratio", "aspect_ratio")
    sizes = choices("size")
    if not ratios:
        ratios = [s for s in sizes if ":" in str(s)]
    return {
        "modes": list(dict.fromkeys(modes)), "parameters": list(params),
        "parameter_schema": params, "required_parameters": metadata["required"],
        "file_inputs": files, "max_reference_materials": max_files,
        "max_reference_images": counts["image"], "max_reference_videos": counts["video"],
        "max_reference_audios": counts["audio"], "ratios": ratios, "sizes": sizes,
        "resolutions": choices("resolution"), "qualities": choices("quality"),
        "durations": [int(v) for v in choices("duration") if str(v).isdigit() and int(v) > 0],
        "supports_generate_audio": "generate_audio" in params,
        "output_formats": choices("output_format", "response_format"),
    }

CODE = "hispeed-seedance-2-5"
NAME = "HiSpeed seedance2.5"
MODEL_ID = "doubao-seedance-2-5-260628"
ENDPOINT = "https://hispeed.hidata.art/api/open/v1"
DEFAULT_PARAMS = {"resolution": "480p", "ratio": "16:9", "duration": 5, "generate_audio": False}
RATIOS = ("16:9", "9:16", "1:1", "4:3", "3:4", "21:9", "adaptive")

# HiSpeed fb5a197d: scripts/register_dreamkey.py and shared/providers/dreamkey.py.
# Published defaults (including the 1.6 factor), used only for the reservation.
RATES = {"480p": "72.8", "720p": "72.8", "1080p": "80.08", "4k": "32.24"}
VIDEO_RATES = {"480p": "43.68", "720p": "43.68", "1080p": "47.84", "4k": "19.76"}
TOKENS_PER_SECOND = {"480p": 9608, "720p": 21600, "1080p": 48600, "4k": 194400}
SALE = {"mode": "multiplier", "multiplier": "1"}


def pricing():
    # Older open Canvas clients understand per-second estimates. Only the
    # server computes the exact rounded reservation for a specific request.
    prices = {
        resolution + suffix: str(Decimal(rate) * TOKENS_PER_SECOND[resolution] * Decimal("1.1") / 1_000_000)
        for suffix, rates in (("", RATES), ("_with_video_input", VIDEO_RATES))
        for resolution, rate in rates.items()
    }
    return {
        "version": 1, "enabled": True, "currency": "CNY", "cost_basis": "effective",
        "quote_rule": {
            "strategy": "video_duration", "resolution_parameter": "resolution", "default_resolution": "480p",
            "price_per_second": prices, "bill_input_duration": True, "bill_output_duration": True,
            "minimum_input_duration_matches_output": True,
        },
        "settlement_rule": {"strategy": "provider_quote", "sale_basis": "actual_receipt"},
        "provider_price_source": "HiSpeed Seedance 2.5 预估价格表",
        "provider_price_version": "hispeed-seedance25-fb5a197d",
    }


def capabilities():
    return {
        "modes": ["text_to_video", "image_to_video", "first_last_frame", "reference_to_video"],
        "resolutions": list(RATES), "ratios": list(RATIOS), "durations": list(range(4, 31)),
        "qualities": None, "max_reference_images": 30, "max_reference_videos": 10,
        "max_reference_audios": 10, "max_reference_materials": 50,
        "supports_generate_audio": True,
        "parameters": ["resolution", "ratio", "duration", "seed", "generate_audio", "watermark", "return_last_frame"],
        "usage_notes": [
            "HiSpeed 独立线路，生成 4–30 秒视频。预估积分按分辨率和时长计算，完成后按实扣回执结算。",
            "首帧和首尾帧自动沿用首帧比例，不能与其他参考素材混用。",
            "全能参考支持最多 30 张图片、10 个视频和 10 个音频。视频、音频各限 2–30 秒，同类总时长不超过 30 秒。",
        ],
    }
