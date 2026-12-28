"""Offline reservation for HiSpeed. Settlement uses only the paid job receipt."""
from decimal import Decimal, InvalidOperation, ROUND_CEILING

from applications.hidata_backend.shared.providers import hispeed
from ..utils.exception import BusinessException

_MIME_TYPES = {
    "image": {"image/jpeg", "image/png", "image/webp", "image/bmp", "image/tiff", "image/gif", "image/heic", "image/heif"},
    "video": {"video/mp4", "video/quicktime"},
    "audio": {"audio/wav", "audio/x-wav", "audio/mpeg"},
}
_MAX_BYTES = {"image": 30 * 1024**2 - 1, "video": 200 * 1024**2, "audio": 15 * 1024**2}


def _reference_seconds(files):
    totals = {"video": Decimal(0), "audio": Decimal(0)}
    unknown_video = False
    for item in files:
        kind = item["role"].split("_")[-1]
        if kind == "frame":
            kind = "image"
        if kind not in _MIME_TYPES or (item.get("mime_type") and item["mime_type"] not in _MIME_TYPES[kind]):
            raise BusinessException("参考素材格式不符合 Seedance 2.5 要求", 422)
        if item.get("file_size") is not None and not 0 < item["file_size"] <= _MAX_BYTES[kind]:
            raise BusinessException("参考素材超过 Seedance 2.5 文件大小限制", 413)
        if kind == "image":
            continue
        # Some older uploads have no probed duration. Reserve the full video
        # allowance and let HiSpeed validate the original media before admission.
        if item.get("duration") is None:
            unknown_video |= kind == "video"
            continue
        try:
            seconds = Decimal(str(item["duration"]))
            if not seconds.is_finite() or not 2 <= seconds <= 30:
                raise ValueError
        except (ValueError, InvalidOperation):
            raise BusinessException("参考音频和视频的单段时长需为 2–30 秒", 422) from None
        totals[kind] += seconds
        if totals[kind] > 30:
            label = "视频" if kind == "video" else "音频"
            raise BusinessException(f"参考{label}总时长超过30秒，请裁剪后重试。", 422)
    return 30 if unknown_video else totals["video"]


def quoted_config(params, input_files):
    values = {**hispeed.DEFAULT_PARAMS, **{k: v for k, v in params.items() if v is not None}}
    resolution = values["resolution"]
    duration = values["duration"]
    if isinstance(duration, str) and duration.strip().isdecimal() and len(duration.strip()) <= 2:
        duration = int(duration.strip())
    if isinstance(duration, float) and duration.is_integer():
        duration = int(duration)
    if (type(duration) is not int or not 4 <= duration <= 30
            or not isinstance(resolution, str) or resolution not in hispeed.RATES
            or values["ratio"] not in hispeed.RATIOS or params.get("provider_options")
            or params.get("generation_mode") in ("video_edit", "video_extend", "edit", "extend")
            or params.get("fps") is not None or params.get("guidance_scale") is not None):
        raise BusinessException("已选渠道不支持当前比例、时长、清晰度或素材组合，请调整参数", 422)
    reference = _reference_seconds(input_files)
    # Match HiSpeed's 10% reserve and minimum input length for video references.
    seconds = duration + (max(duration, reference) if reference else 0)
    tokens = (hispeed.TOKENS_PER_SECOND[resolution] * seconds * Decimal("1.1")).to_integral_value(rounding=ROUND_CEILING)
    rate = (hispeed.VIDEO_RATES if reference else hispeed.RATES)[resolution]
    cost = (tokens * Decimal(rate) / 1_000_000).quantize(Decimal("0.01"), rounding=ROUND_CEILING)
    config = hispeed.pricing()
    config["quote_rule"] = {"strategy": "provider_quote", "quote_amount_cny": str(cost)}
    config["provider_price_snapshot"] = {"estimated_tokens": int(tokens), "cny_per_million": rate}
    return config
