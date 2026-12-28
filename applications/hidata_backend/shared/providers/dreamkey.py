"""DreamKey Seedance 2.5 cost snapshot from its public model API, 2026-12-11."""
from copy import deepcopy

CODE = "dreamkey-seedance-2-5"
MODEL_ID = "doubao-seedance-2-5-260628"
NAME = "Seedance 2.5 · DreamKey"
ENDPOINT = "https://studio.dreamkey.cn/gateway/v1"
SALE = {"mode": "multiplier", "multiplier": "1.6"}
RATES = {"480p": "45.5", "720p": "45.5", "1080p": "50.05", "4k": "20.15"}
VIDEO_RATES = {"480p": "27.3", "720p": "27.3", "1080p": "29.9", "4k": "12.35"}
TOKENS_PER_SECOND = {"480p": "9608", "720p": "21600", "1080p": "48600", "4k": "194400"}
RATIOS = ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9", "adaptive"]
DEFAULT_PARAMS = {"resolution": "480p", "ratio": "16:9", "duration": 5, "generate_audio": False}


def pricing():
    rule = {"strategy": "video_token", "with_video_input_per_million": "27.3",
        "without_video_input_per_million": "45.5", "usage_token_field": "usage.total_tokens",
        "with_video_input_by_resolution": VIDEO_RATES.copy(),
        "without_video_input_by_resolution": RATES.copy(), "default_resolution": "480p",
        "estimated_tokens_per_second": TOKENS_PER_SECOND.copy(),
        "video_input_token_multiplier": "2", "default_duration": 5}
    return {"version": 1, "enabled": True, "currency": "CNY", "cost_basis": "effective",
        "quote_rule": deepcopy(rule), "settlement_rule": deepcopy(rule),
        "provider_price_source": ENDPOINT + "/models/" + MODEL_ID,
        "provider_price_version": "2026-12-11-dreamkey-65-percent-token-cny"}


def capabilities():
    return {"modes": ["text_to_video", "image_to_video", "first_last_frame", "reference_to_video"],
        "resolutions": list(RATES), "ratios": RATIOS.copy(), "durations": list(range(4, 31)),
        "qualities": None, "max_reference_images": 30, "max_reference_videos": 10,
        "max_reference_audios": 10, "max_reference_materials": 50,
        "supports_generate_audio": True,
        "parameters": ["resolution", "ratio", "duration", "seed", "generate_audio", "watermark"],
        "usage_notes": ["DreamKey 独立线路；按折后 Token 成本×1.6销售，完成后按实际 Token 结算",
            "报价按供应商公布的每秒 Token 数估算；实际费用随成片用量变化",
            "4–30秒；最多30张图片、10个视频、10个音频；首尾帧不能与其他参考混用",
            "首帧及首尾帧沿用首帧图片比例；参考视频使用全能参考模式"]}
