"""WaveSpeed Nano Banana 3 contracts, verified against model/price on 2026-12-09."""
from copy import deepcopy
from decimal import Decimal
from urllib.parse import urlsplit

TEXT = "nano-banana-3-text-to-image"
EDIT = "nano-banana-3-image-edit"
CODES = (TEXT, EDIT)
NAME = "Nano Banana 3"
MODEL_IDS = {TEXT: "google/nano-banana-3/text-to-image", EDIT: "google/nano-banana-3/edit"}
RATIOS = ["1:1", "3:2", "2:3", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9", "1:4", "4:1", "1:8", "8:1"]
RESOLUTIONS = ["1k", "2k", "4k", "8k"]
USD_RATES = dict(zip(RESOLUTIONS, ["0.05", "0.07", "0.14", "0.40"]))
USD_REFERENCE = Decimal("0.005")
USD_SEARCH = Decimal("0.014")
ACCOUNT_DISCOUNT = Decimal("0.9")
USD_CNY = Decimal("7.20")
SALE = {"mode": "multiplier", "multiplier": "1"}
VERSION = "2026-12-09-wavespeed-account-cost"


def cny(usd):
    return str(Decimal(str(usd)) * ACCOUNT_DISCOUNT * USD_CNY)


def pricing(code):
    assert code in CODES
    rule = {"strategy": "image", "price_matrix": {"default": {k: cny(v) for k,v in USD_RATES.items()}},
        "default_row": "default", "column_parameter": "size", "default_column": "1k",
        "included_input_count": 0, "additional_input_price": cny(USD_REFERENCE) if code == EDIT else "0",
        "request_count_field": "max_images", "usage_count_field": "output_count",
        "request_parameter_surcharges": {"provider_options."+key: {"true": cny(USD_SEARCH)}
            for key in ("enable_web_search", "enable_image_search")}}
    return {"version": 1, "enabled": True, "currency": "CNY", "cost_basis": "effective",
        "quote_rule": deepcopy(rule), "settlement_rule": deepcopy(rule),
        "provider_price_source": "https://wavespeed.ai/docs/pricing-api；现有账户折后成本，1 USD = 7.20 CNY",
        "provider_price_version": VERSION,
        "provider_price_snapshot": {"model_id": MODEL_IDS[code], "official_usd": USD_RATES,
            "reference_usd_per_image": str(USD_REFERENCE), "search_usd_per_option": str(USD_SEARCH),
            "discount": str(ACCOUNT_DISCOUNT), "usd_cny_rate": str(USD_CNY), "retail_multiplier": "1"}}


def capabilities(code):
    assert code in CODES
    return {"modes": ["image_edit" if code == EDIT else "text_to_image"],
        "resolutions": RESOLUTIONS.copy(), "ratios": RATIOS.copy(), "qualities": None,
        "max_reference_images": 14 if code == EDIT else 0, "output_formats": ["png", "jpeg"],
        "parameters": ["size", "ratio", "max_images", "output_format", "provider_options"],
        "usage_notes": ["1K/2K/4K/8K；单次输出1张图片", "有参考图自动编辑，最多14张；无参考图自动文生图",
                        "透明背景仅支持PNG；支持网络搜索和图片搜索"]}


def runtime_code(has_reference):
    return EDIT if has_reference else TEXT


def build_body(values, *, edit):
    """Build only fields declared by the current official inference schema."""
    from .token6688 import Token6688Error
    def reject(message):
        raise Token6688Error(message, 422)
    if not str(values.get("prompt") or "").strip():reject("Nano Banana 3需要提示词")
    for field in ("negative_prompt", "seed", "guidance_scale", "quality"):
        if values.get(field) is not None:reject("Nano Banana 3不支持"+field)
    if values.get("watermark"):reject("Nano Banana 3不支持watermark")
    if values.get("max_images", 1) != 1:reject("Nano Banana 3单次输出1张图片")
    images = list(values.get("images") or [])
    if (edit and not 1 <= len(images) <= 14) or (not edit and images):reject("Nano Banana 3编辑需1–14张参考图，文生图不接受参考图")
    for url in images:
        parsed = urlsplit(str(url))
        if parsed.scheme not in {"https", "http"} or not parsed.netloc:reject("Nano Banana 3参考图需要HTTP/HTTPS地址")
    size = values.get("size") or "1k"
    if size not in RESOLUTIONS:reject("Nano Banana 3不支持该分辨率")
    ratio = values.get("ratio")
    if ratio is not None and ratio not in RATIOS:reject("Nano Banana 3不支持该比例")
    fmt = values.get("output_format") or "png"
    if fmt not in {"png", "jpeg"}:reject("Nano Banana 3仅支持PNG/JPEG")
    options = dict(values.get("provider_options") or {})
    if set(options) - {"background", "enable_web_search", "enable_image_search"}:reject("Nano Banana 3存在不支持的Provider参数")
    background = options.get("background", "auto")
    if background not in {"auto", "opaque", "transparent"}:reject("Nano Banana 3背景参数无效")
    if background == "transparent" and fmt != "png":reject("透明背景必须使用PNG")
    result = {"prompt": values["prompt"], "resolution": size, "output_format": fmt, "background": background}
    if ratio is not None:result["aspect_ratio"] = ratio
    if edit:result["images"] = images
    for key in ("enable_web_search", "enable_image_search"):
        if key in options:
            if not isinstance(options[key], bool):reject(key+"必须为布尔值")
            result[key] = options[key]
    return result
