"""HappyWan variants, official Beijing rates and the agreed 20% discount."""
from copy import deepcopy
from decimal import Decimal

from . import token6688_video as video

MODEL_CODE = "alibailian-happywan"
PRIME_MODEL_CODE = "alibailian-happywan-prime"
SOURCE_CODE = "token6688-stable-happywan"
PRICE_VERSION = "2026-12-09-cn-beijing-retail-80pct"
DISCOUNT = Decimal("0.8")
SALE = {"mode": "multiplier", "multiplier": "1"}
MODELS = {
    MODEL_CODE: {"model_id": "happywan", "name": "HappyWan", "input": ["0.3", "0.6", "1.2"], "output": ["0.3", "0.6", "1.2"]},
    PRIME_MODEL_CODE: {"model_id": "happywan-prime", "name": "HappyWan 快速版", "input": ["0.27", "0.54", "1.08"], "output": ["0.45", "0.9", "1.8"]},
}
MODEL_CODES = frozenset(MODELS)


def pricing(code=MODEL_CODE):
    # Beijing/global deployment list prices. Input and output use the OUTPUT
    # resolution; images/audio and the native audio track have no extra charge.
    spec = MODELS[code]
    rates = {kind: dict(zip(("480p", "720p", "1080p"), spec[kind])) for kind in ("input", "output")}
    effective = {kind: {resolution: str(Decimal(rate) * DISCOUNT) for resolution, rate in table.items()} for kind, table in rates.items()}
    rule = {
        "strategy": "video_duration",
        "price_per_second": effective["output"],
        "input_price_per_second": effective["input"],
        "resolution_parameter": "resolution", "default_resolution": "480p",
        "request_duration_field": "duration", "bill_input_duration": True,
        "bill_output_duration": True,
        "usage_input_duration_field": "usage.input_video_duration",
        "usage_output_duration_field": "usage.output_video_duration",
    }
    return {
        "version": 1, "enabled": True, "currency": "CNY", "cost_basis": "effective",
        "quote_rule": deepcopy(rule), "settlement_rule": deepcopy(rule),
        "provider_price_source": "https://help.aliyun.com/zh/model-studio/" + spec["model_id"], "provider_price_version": PRICE_VERSION,
        "provider_price_snapshot": {
            "model_id": spec["model_id"], "official_price_per_second": rates,
            "discount": str(DISCOUNT), "retail_multiplier": SALE["multiplier"],
            "sale_basis": "百炼官方输入成本与输出成本分别计价，合计×0.8",
        },
    }


def capabilities(code=MODEL_CODE):
    result = video.capabilities(SOURCE_CODE)
    result["usage_notes"] = [
        "HappyWan 快速版（happywan-prime）" if code == PRIME_MODEL_CODE else "HappyWan 标准版（happywan）",
        "5–45秒；480p/720p/1080p；16:9、21:9；原生音轨自动生成",
        "最多40图、10视频、10音频，合计50项；音频须配图或视频",
        "参考视频和音频单段2–45秒，各类总长不超过45秒",
        "参考输入和生成输出分别按官方单价计费，售价为百炼官方价8折",
    ]
    return result


def build_body(values, model_id="happywan"):
    # Both routes deliberately expose the same accepted product parameters.
    # This also validates reference duration metadata before a paid submission.
    params = video.build_body(SOURCE_CODE, values)["params"]
    media = [{"type": image.get("role", "reference_image"), "url": image["url"]}
             for image in values.get("images", [])]
    media.extend({"type": "reference_video", "url": url} for url in params["videos"])
    media.extend({"type": "reference_audio", "url": url} for url in params["audios"])
    return {
        "model": model_id,
        "input": {"prompt": values.get("prompt", ""), **({"media": media} if media else {})},
        "parameters": {
            "resolution": params["resolution"].upper(), "ratio": params["aspect_ratio"],
            "duration": params["duration"], "audio": True,
            "reference_task_type": "reference" if media else "auto",
        },
    }
