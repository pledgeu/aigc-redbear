"""Xiaojuzi Seedance 2.5 routes and their provider cost snapshots."""
from copy import deepcopy

MODEL_CODE = "xiaojuzi-seedance-2-5-c3"
MODEL_ID = "vip-seedance-2.5-c3"
MODEL_NAME = "SD2.5"
PRICES = {"480p": "4.8", "720p": "7.8"}
RATIOS = ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"]
DURATIONS = list(range(5, 31))
DEFAULT_PARAMS = {"resolution": "480p", "ratio": "16:9", "duration": 5}
SALE = {"mode": "multiplier", "multiplier": "2"}

FULL_MODEL_CODE = "xiaojuzi-seedance-2-5-full"
FULL_MODEL_ID = "新上-seedance-2.5-全参"
FULL_MODEL_NAME = "seedance2.5"
FULL_PRICES = {"480p": "0.28", "720p": "0.45", "1080p": "0.95"}
FULL_DURATIONS = list(range(4, 31))
FULL_DEFAULT_PARAMS = {"resolution": "480p", "ratio": "16:9", "duration": 4, "fps": 24}
FULL_SALE = {"mode": "multiplier", "multiplier": "1.6"}

A1_MODEL_CODE = "xiaojuzi-seedance-2-5-480p-a1"
A1_MODEL_ID = "特价seedance-2.5-480p-A1"
A1_MODEL_NAME = "seedance2--5"
A1_DEFAULT_PARAMS = {"resolution": "480p", "ratio": "16:9", "duration": 4}
A1_SALE = {"mode": "fixed", "unit_price_cny": "0.8", "billing_unit": "second"}

STABLE_MODEL_CODE = "xiaojuzi-seedance-2-5-stable"
STABLE_MODEL_ID = "稳定seedance-2.5"
STABLE_MODEL_NAME = "seedance2.5（备用）"
STABLE_PRICES = {"480p": "0.33", "720p": "0.38", "1080p": "1.7", "4k": "2.2"}
STABLE_DEFAULT_PARAMS = {"resolution": "720p", "ratio": "1:1", "duration": 5}
STABLE_SALE = {"mode": "multiplier", "multiplier": "2"}


def stable_pricing():
    rule = {"strategy": "video_duration", "resolution_parameter": "resolution",
            "default_resolution": "720p", "price_per_second": STABLE_PRICES.copy(),
            "request_duration_field": "duration",
            "usage_output_duration_field": "requested_video_duration"}
    return {"version": 1, "enabled": True, "currency": "CNY", "cost_basis": "list",
            "quote_rule": rule, "settlement_rule": deepcopy(rule),
            "provider_price_source": "https://api.xjzapi.cc/pricing",
            "provider_price_version": "2026-11-26-stable-seedance25-per-second-cny"}


def stable_capabilities():
    return {"modes": ["text_to_video", "reference_to_video"],
            "resolutions": list(STABLE_PRICES), "ratios": RATIOS.copy(),
            "durations": list(range(4, 31)), "qualities": None,
            "max_reference_images": 30, "max_reference_videos": 0,
            "max_reference_audios": 10, "max_reference_materials": 40,
            "supports_generate_audio": False, "prompt_max_length": 5000,
            "parameters": ["resolution", "ratio", "duration"],
            "usage_notes": ["成本×2计价：480p 66、720p 76、1080p 340、4K 440积分/秒；4–30秒",
                            "最多30张参考图、10个参考音频；不支持参考视频、首尾帧、编辑或延长"]}


def a1_pricing():
    rule = {"strategy": "video_duration", "resolution_parameter": "resolution",
            "default_resolution": "480p", "price_per_second": {"480p": "0.32"},
            "request_duration_field": "duration",
            "usage_output_duration_field": "requested_video_duration"}
    return {"version": 1, "enabled": True, "currency": "CNY", "cost_basis": "list",
            "quote_rule": rule, "settlement_rule": deepcopy(rule),
            "provider_price_source": "https://api.xjzapi.cc/pricing",
            "provider_price_version": "2026-11-25-480p-a1-resolution-price-cny"}


def a1_capabilities():
    return {"modes": ["text_to_video", "reference_to_video"],
            "resolutions": ["480p"], "ratios": ["16:9", "9:16"],
            "durations": list(range(4, 31)), "qualities": None,
            "max_reference_images": 30, "max_reference_videos": 0,
            "max_reference_audios": 10, "max_reference_materials": 40,
            "supports_generate_audio": False, "prompt_max_length": 5000,
            "parameters": ["resolution", "ratio", "duration"],
            "usage_notes": ["80积分/秒；480p；4–30秒；横屏或竖屏",
                            "最多30张参考图、10个参考音频；不支持参考视频、首尾帧、编辑或延长"]}


def pricing():
    rule = {"strategy": "video_per_call", "resolution_parameter": "resolution",
            "default_resolution": "480p", "price_per_call": PRICES.copy()}
    return {"version": 1, "enabled": True, "currency": "CNY", "cost_basis": "list",
            "quote_rule": rule, "settlement_rule": deepcopy(rule),
            "provider_price_source": "https://api.xjzapi.cc/pricing",
            "provider_price_version": "2026-11-21-c3-per-call-cny"}


def capabilities():
    return {"modes": ["text_to_video", "reference_to_video"],
            "resolutions": list(PRICES), "ratios": RATIOS.copy(), "durations": DURATIONS.copy(),
            "qualities": None, "max_reference_images": 30, "max_reference_videos": 0,
            "max_reference_audios": 10, "max_reference_materials": 40,
            "supports_generate_audio": False, "prompt_max_length": 5000,
            "parameters": ["resolution", "ratio", "duration"],
            "usage_notes": ["按条成本×2计价：480p 9.6元/条，720p 15.6元/条；5–30秒同价",
                            "最多30张参考图、10个参考音频；不支持参考视频、首尾帧、编辑或延长",
                            "素材须为可公开访问的HTTP/HTTPS地址；声音由上游默认生成"]}


def full_pricing():
    rule = {"strategy": "video_duration", "resolution_parameter": "resolution",
            "default_resolution": "480p", "price_per_second": FULL_PRICES.copy(),
            "request_duration_field": "duration",
            "usage_output_duration_field": "requested_video_duration"}
    return {"version": 1, "enabled": True, "currency": "CNY", "cost_basis": "list",
            "quote_rule": rule, "settlement_rule": deepcopy(rule),
            "provider_price_source": "https://api.xjzapi.cc/pricing",
            "provider_price_version": "2026-11-23-seedance-2-5-full-per-second-cny"}


def full_capabilities():
    return {"modes": ["text_to_video", "reference_to_video"],
            "resolutions": list(FULL_PRICES), "ratios": RATIOS.copy(),
            "durations": FULL_DURATIONS.copy(), "qualities": None,
            "max_reference_images": 30, "max_reference_videos": 10,
            "max_reference_audios": 10, "max_reference_materials": 50,
            "supports_generate_audio": False, "prompt_max_length": 5000,
            "parameters": ["resolution", "ratio", "duration"],
            "usage_notes": ["按秒计价：480p 0.8元/秒，720p 1.2元/秒，1080p 1.9元/秒；4–30秒",
                            "最多30张图片、10个参考视频、10个参考音频；仅支持普通参考，不支持编辑、延长或智能时长"]}
