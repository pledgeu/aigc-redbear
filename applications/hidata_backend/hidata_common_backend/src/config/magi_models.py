"""MAGI catalogue snapshot from Token6688 /v1/logical-models, 2026-11-30.

Prices are deliberately fetched for the exact request rather than guessed.
"""
from applications.hidata_backend.shared.providers.token6688 import MODELS, RATIOS

SALE = {"mode": "multiplier", "multiplier": "1.6"}


def pricing():
    rule = {"strategy": "provider_quote"}
    return {"version": 1, "enabled": True, "currency": "CNY", "cost_basis": "effective",
            "quote_rule": rule.copy(), "settlement_rule": rule.copy(),
            "provider_price_source": "https://wxs.token6688.com/v1/pricing-estimate",
            "provider_price_version": "2026-11-30-live-request-estimate"}


def capabilities(code):
    spec = MODELS[code]
    return {"modes": ["text_to_video", "image_to_video", "reference_to_video", "video_to_video"] +
                    (["first_last"] if code == "magi-2" else []),
            "resolutions": ["1080p"], "ratios": RATIOS.copy(), "durations": list(range(4, 31)),
            "qualities": None, "parameters": ["resolution", "ratio", "duration"],
            "max_reference_images": spec["images"], "max_reference_videos": spec["videos"],
            "max_reference_audios": spec["audios"], "max_reference_materials": spec["total"],
            "supports_generate_audio": False,
            "usage_notes": ["按服务商实时成本×1.6计价；成片默认包含同步音轨",
                "标准版按秒、特价版按条计费；4–30秒，1080p",
                "首帧不能混用参考素材；特价版不支持首尾帧",
                "特价版全模态参考使用图片时至少需要两张图；单张图请使用首帧模式",
                "参考视频需有时长信息；特价版参考音视频每段至少2秒",
                "特价版高峰期可能长时间排队或失败，失败按平台规则退款"]}
