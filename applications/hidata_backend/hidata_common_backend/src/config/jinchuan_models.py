"""FullCup account cost/capability snapshot, 2026-11-21; 1 provider point = CNY 1.

SD2.5 video surcharge seconds = max(sum(ceil(each verified reference second)), ceil(2T/3)).
Other video surcharges apply once to requested output seconds.
The catalog currently lists no image-count or audio surcharge for these models.
Retail tariffs are installed separately; SD2.5 retains existing module tariffs.
"""
from copy import deepcopy
from decimal import Decimal

RATIOS = ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"]
MODELS = {
    "jinchuan-seedance-2-5": dict(name="SD2.5", source="doubao-seedance-2-5", family="seedance2.5",
        prices={"480p": "0.80", "720p": "1.20", "1080p": "1.90"},
        video_surcharges={"480p": "0.4797", "720p": "0.7569", "1080p": "1.5990"},
        images=30, videos=10, audios=10, frames=True, durations=list(range(4, 31)), prompt_limit=15000, video_seconds=30),
    "jinchuan-seedance-2-0": dict(name="SD2.0", source="doubao-seedance-2-0", family="seedance2.0",
        prices={"480p": "0.3305", "720p": "0.4690", "1080p": "1.1086", "4k": "2.3452"}, frames=True, videos=3),
    "jinchuan-seedance-2-0-fast": dict(name="SD2.0-fast", source="doubao-seedance-2-0-fast", family="seedance2.0-fast",
        prices={"480p": "0.2990", "720p": "0.4290"}, video_surcharges={"480p": "0.091", "720p": "0.169"}, videos=3, text=False),
    "jinchuan-seedance-2-0-mini": dict(name="SD2.0-mini", source="doubao-seedance-2-0-mini", family="seedance2.0-mini",
        prices={"480p": "0.1690", "720p": "0.2600"}, video_surcharges={"480p": "0.065", "720p": "0.169"}, videos=3, text=False),
    "jinchuan-wan-3-0": dict(name="Wan 3.0（FullCup）", source="wan3-0-video", family="wan3.0",
        prices={"480p": "0.4290", "720p": "0.5200"}, images=10, videos=5, audios=5, durations=[5, 10, 15, 30],
        initial_status=0),  # Three live attempts failed upstream; enable only after a successful retest.
    "jinchuan-kling-4": dict(name="Kling4（FullCup）", source="kling-4-0", family="kling4",
        prices={"720p": "0.5200", "1080p": "0.9100", "4k": "1.9500"}, video_surcharges={"720p": "0.195", "1080p": "0.234"},
        images=10, videos=1, audios=0, frames=True, durations=list(range(3, 31)), prompt_limit=15000),
    "jinchuan-minimax-h3": dict(name="MiniMax H3 自部署（FullCup）", source="minimax-h3", family="minimax-h3",
        prices={"768p": "0.1040"}, ratios=["16:9", "9:16", "1:1"]),
}


def pricing(code):
    spec = MODELS[code]
    rates = dict(spec["prices"])
    rates.update({f"{resolution}_with_video_input": str(Decimal(rates[resolution]) + Decimal(extra))
                  for resolution, extra in spec.get("video_surcharges", {}).items()})
    if code == "jinchuan-seedance-2-5":
        rates = dict(spec["prices"])
    rule = dict(strategy="video_duration", price_per_second=rates,
                resolution_parameter="resolution", default_resolution="768p" if "768p" in rates else "720p",
                request_duration_field="duration", bill_input_duration=False, bill_output_duration=True,
                usage_output_duration_field="usage.requested_video_duration",
                included_input_image_count=0, additional_input_image_price="0")
    if code == "jinchuan-seedance-2-5":
        rule["reference_video_price_per_second"] = spec["video_surcharges"]
        rule["reference_video_billing"] = "max_reference_ceil_or_two_thirds_output"
    return dict(version=1, enabled=True, currency="CNY", cost_basis="list",
                quote_rule=rule, settlement_rule=deepcopy(rule),
                provider_price_source="https://ai.jinchuan.xin/api/v1/available-models",
                provider_price_version="2026-11-21-account-cny")


def capabilities(code):
    spec = MODELS[code]
    modes = ["reference_to_video"]
    if spec.get("text", True):
        modes.insert(0, "text_to_video")
    if spec.get("frames"):
        modes += ["image_to_video", "first_last_frame"]
    if spec.get("videos"):
        modes.append("video_to_video")
    notes = ["按提交时长计费；参考图不另收费；视频参考附加费已计入报价",
             "支持全模态参考；不支持原生视频编辑或延长；请使用 HTTP/HTTPS 素材地址"]
    if not spec.get("text", True):
        notes.append("当前渠道不支持纯文生视频；fast 必须提供至少一张参考图片")
    if spec.get("frames"):
        notes.append("首尾帧模式按首帧比例生成，不能混用其他参考素材")
    return dict(modes=modes, resolutions=list(spec["prices"]), ratios=spec.get("ratios", RATIOS).copy(),
                durations=spec.get("durations", list(range(4, 16))), qualities=None,
                max_reference_images=spec.get("images", 9), max_reference_videos=spec.get("videos", 0),
                max_reference_audios=spec.get("audios", 3),
                max_reference_materials=spec.get("images", 9) + spec.get("videos", 0) + spec.get("audios", 3),
                max_input_video_duration_seconds=spec.get("video_seconds", 15) if spec.get("videos") else None,
                max_reference_video_total_duration_seconds=spec.get("video_seconds", 15) if spec.get("videos") else None,
                prompt_max_length=spec.get("prompt_limit", 5000),
                supports_generate_audio=code != "jinchuan-kling-4",
                parameters=["resolution", "ratio", "duration"] + ([] if code == "jinchuan-kling-4" else ["generate_audio"]), usage_notes=notes)


def retail_sale(code):
    if code == "jinchuan-seedance-2-5":
        return {"mode": "multiplier", "multiplier": "1"}
    if code == "jinchuan-minimax-h3":
        return {"mode": "fixed", "billing_unit": "second", "unit_price_cny": "0.17"}
    return {"mode": "multiplier", "multiplier": "1.6"}
