"""Suno generation contract, shared by quoting and submission.

One paid job delivers every returned track. Polling never creates another job.
Only the verified APM generate lane is enabled; editing operations cost separately.
"""
from decimal import Decimal

from .token6688 import Token6688Error, amount, request

MODEL = "suno-music"
PROVIDER = "token6688_audio"
UPSTREAM_MODEL = "sn-music"
LANE = "music@APM:default"
MAX_COST_CNY = Decimal("0.65")
SALE = {"mode": "fixed", "unit_price_cny": "1.20"}
MUSIC_FIELDS = {"music_mode", "lyrics", "music_style", "music_title", "vocal_gender"}


def call(method, path, **kwargs):
    return request(method, path, key_env="TOKEN6688_AUDIO_API_KEY", label="Suno 音乐", **kwargs)


def build_params(values):
    if values.get("provider_options") or values.get("reference_audio"):
        raise Token6688Error("Suno 当前接入仅支持全新歌曲与纯音乐生成，不支持参考音频或其他操作")
    prompt = values.get("text", values.get("prompt", ""))
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 5000:
        raise Token6688Error("音乐描述须为 1–5000 个字符")
    mode = values.get("music_mode") or "song"
    gender = values.get("vocal_gender") or "auto"
    if mode not in {"song", "instrumental"} or gender not in {"auto", "m", "f"}:
        raise Token6688Error("音乐模式或演唱声线无效")
    params = {"prompt": prompt.strip(), "operation": "generate", "mode": mode, "version": "chirp-v6"}
    for source, target, maximum in (("lyrics", "lyrics", 5000), ("music_style", "style", 1000),
                                     ("music_title", "title", 100)):
        value = values.get(source)
        if value is None or value == "":
            continue
        if not isinstance(value, str) or len(value) > maximum:
            raise Token6688Error(f"{source} 格式无效或超过 {maximum} 个字符")
        if value.strip():
            params[target] = value.strip()
    if mode == "instrumental" and params.get("lyrics"):
        raise Token6688Error("纯音乐模式不接受歌词，请清空歌词或切换歌曲模式")
    if mode == "song":
        params["vocal_gender"] = gender
    return params


def estimate(params):
    quote = call("POST", "/v1/pricing-estimate", json={
        "model": UPSTREAM_MODEL, "modality": "audio", "params": params,
        "pinned_lane_id": LANE, "include_all_channels": True, "strategy": "cost_first",
    })
    channels = quote.get("channels")
    if not isinstance(channels, list) or len(channels) != 1 or channels[0].get("lane") != LANE:
        raise Token6688Error("Suno 报价渠道与已验证渠道不一致", 503)
    cost = amount(quote.get("effective_total_rmb"))
    reserve = amount(quote.get("required_freeze_rmb"))
    ceiling = amount(quote.get("max_effective_total_rmb"))
    if cost <= 0 or ceiling < cost or reserve < ceiling or reserve > MAX_COST_CNY:
        raise Token6688Error("Suno 当前成本超过已设上限或报价不完整，暂停提交", 503)
    return reserve


def pricing():
    return {"version": 1, "enabled": True, "currency": "CNY", "cost_basis": "effective",
            "quote_rule": {"strategy": "provider_quote"}, "settlement_rule": {"strategy": "provider_quote"},
            "provider_price_source": "https://wxs.token6688.com/v1/pricing-estimate",
            "provider_price_version": "2026-12-02-suno-pinned-apm"}


def capabilities():
    return {"modes": ["text_to_audio"], "parameters": sorted(MUSIC_FIELDS),
            "max_reference_audios": 0, "max_reference_images": 0, "max_reference_videos": 0,
            "usage_notes": ["每次生成固定收取一次费用，与返回歌曲首数无关",
                "支持自动作词、自定义歌词及纯音乐；时长由模型决定",
                "失败退还冻结积分；刷新、查询和下载已有结果不再收取生成费",
                "重新生成是新任务；续写、翻唱、分轨不包含在本次生成中"]}
