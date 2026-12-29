"""Versioned retail prices in CNY, shared by the application and the gateway adapter."""
from decimal import Decimal, ROUND_CEILING, InvalidOperation
import json
import os
from pathlib import Path

# Platform columns I and H. Identical channel rows are collapsed, never averaged.
RATES = json.loads(Path(__file__).with_name("redbearhub_video_rates.json").read_text(encoding="utf8"))
VERSION = "terminal_v1"
# Quotation only. The settlement meter is the provider's billed video token count.
_PIXELS = {
    "480p": {"16:9": 854*480, "4:3": 752*560, "1:1": 640*640, "21:9": 992*432},
    "720p": {"16:9": 1280*720, "4:3": 1112*834, "1:1": 960*960, "21:9": 1470*630},
    "1080p": {"16:9": 1920*1080, "4:3": 1664*1248, "1:1": 1440*1440, "21:9": 2206*946},
    "4K": {"16:9": 3840*2160, "4:3": 3326*2494, "1:1": 2880*2880, "21:9": 4398*1886},
}
_MILLION = Decimal(1_000_000)


def enabled():
    return os.getenv("REDBEARHUB_VIDEO_PRICING") == VERSION


def public_rows(visible):
    for model, card in RATES.items():
        code = "redbearhub-" + model
        if code in visible:
            for resolution, rates in card["tiers"].items():
                yield {"code": code, "resolution": resolution, "unit": card["unit"],
                       **{key: rates.get(key) for key in ("text", "image", "video", "input_video")}}


def _positive(value, label):
    try:
        number = Decimal(str(value))
        if number.is_finite() and Decimal("0.000000001") <= number <= 10**9:
            return number
    except InvalidOperation:
        pass
    raise ValueError(f"{label}缺失或无效")


def _charge(meter, quantity, reference):
    base = Decimal(meter["unit_price_cny"]) * quantity
    if meter["unit"] == "million_tokens":
        base /= _MILLION
    extra = Decimal(meter["input_rate_cny"]) * reference
    total = base + extra
    points = int((total / Decimal(meter["point_value_cny"])).to_integral_value(rounding=ROUND_CEILING))
    if not 0 < points < 2**63:
        raise ValueError("积分超出可结算范围")
    return {"quantity": str(quantity), "input_seconds": str(reference),
            "base_cny": str(base), "input_cny": str(extra), "total_cny": str(total), "points": points}


def reserve(model, params, files, video_seconds, point_value_cny):
    """Build the frozen tariff from normalized parameters and server-owned file durations."""
    card = RATES.get(model)
    if not card:
        raise ValueError("此型号暂未配置视频价格")
    tier = str(params.get("resolution", "")).lower()
    tier = "4K" if tier == "4k" else tier
    types = [f["type"] for f in files]
    lane = "video" if "video" in types else "image" if "image" in types else "text"
    rates = card["tiers"].get(tier, {})
    if lane not in rates:
        raise ValueError("当前分辨率或素材组合没有对应价格")
    if not isinstance(video_seconds, list) or len(video_seconds) != types.count("video"):
        raise ValueError("输入视频时长与素材不符")
    tokens = card["unit"] == "million_tokens"
    reference = Decimal(0)
    if lane == "video" and (tokens or "input_video" in rates):
        reference = sum(_positive(value, "参考视频时长") for value in video_seconds)
        if model.startswith("happywan") and reference > 45:
            raise ValueError("输入视频总时长不能超过 45 秒")
    duration = params.get("duration")
    if type(duration) is not int or not (duration == -1 or 0 < duration <= 86400):
        raise ValueError("请指定有效的生成时长")
    seconds = duration
    if duration == -1:
        # Reserve the longest permitted output. Never settle on this upper bound.
        seconds = (15 if model.startswith("seedance2.0") else 30) if tokens else 45
    meter = {
        "version": VERSION, "model": model, "unit": card["unit"], "resolution": tier, "lane": lane,
        "unit_price_cny": rates[lane], "input_rate_cny": rates.get("input_video", "0"),
        "point_value_cny": str(_positive(point_value_cny, "积分面值")),
        "duration": duration, "video_seconds": video_seconds,
    }
    quantity = Decimal(seconds)
    if tokens:
        if reference:
            quantity += max(reference, seconds)
        # Estimate with the documented sizes at 24 fps plus the initial frame.
        # Adaptive aspect ratios use the largest pixel count in the tier.
        sizes = _PIXELS[tier]
        if tier == "480p" and model.startswith("seedance2.0"):
            sizes = {**sizes, "16:9": 864*496}
        ratio = params.get("ratio", "adaptive")
        if not isinstance(ratio, str):
            raise ValueError("视频宽高比无效")
        orientation = {"9:16": "16:9", "3:4": "4:3"}.get(ratio, ratio)
        pixels = sizes.get(orientation, max(sizes.values()))
        quantity = ((quantity * 24 + 1) * pixels / 1024).to_integral_value(rounding=ROUND_CEILING)
    return {**meter, "reservation": _charge(meter, quantity, reference)}


def settle(meter, result):
    """Use only the accepted job's frozen prices. A quote is never a token receipt."""
    if (meter["version"] != VERSION or result.get("provider_name") != "redbearhub"
            or result.get("model") != meter["model"]):
        raise ValueError("视频回执与报价不匹配")
    usage = result.get("usage") or {}
    if not isinstance(usage, dict):
        raise ValueError("视频用量回执无效")
    reference = Decimal(0)
    if meter["unit"] == "million_tokens":
        count = usage.get("completion_tokens", usage.get("total_tokens"))
        if type(count) is not int or not 0 < count < 2**63:
            raise ValueError("缺少有效视频 Token 用量，需核对原任务")
        quantity = Decimal(count)
        source = "completion_tokens" if "completion_tokens" in usage else "total_tokens"
    elif meter["unit"] == "second":
        seconds = usage.get("output_video_duration") if meter["model"] != "magi-2" else None
        source = "output_video_duration" if seconds is not None else "request_duration"
        quantity = _positive(meter["duration"] if seconds is None else seconds, "输出视频时长")
        if meter["lane"] == "video" and Decimal(meter["input_rate_cny"]):
            value = usage.get("input_video_duration", meter["reservation"]["input_seconds"])
            reference = _positive(value, "输入视频时长")
    else:
        raise ValueError("未知视频计费单位")
    return {**_charge(meter, quantity, reference), "source": source}
