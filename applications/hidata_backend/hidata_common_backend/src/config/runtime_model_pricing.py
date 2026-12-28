"""Bootstrap pricing defaults for model-catalog repair and migration tools.

Production quote, settlement and catalog responses normally read
``pricing_config`` from ``ai_models`` and the global policy from
``system_configs``.  Bootstrap values in this module must never override a
non-empty production database record unless
``resolve_runtime_model_pricing_config`` contains an explicit,
business-confirmed safety overlay for that model.

The legacy Canvas already exposed customer point prices for these models.  The
pricing service stores provider cost instead of points, so the bootstrap
values below are the exact inverse of the active platform policy:

    provider_cost = points * point_value_cny * (1 - target_margin_rate)

The V4 production policy is versioned here as deployable code so a repaired or
new environment does not silently fall back to the superseded pricing policy.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any


GENERATION_PRICING_POLICY: dict[str, Any] = {
    "version": 2,
    "enabled": True,
    "point_value_cny": "0.01",
    "target_margin_rate": "0.50",
    "usd_cny_rate": "7.20",
    "minimum_charge_points": 1,
    "rounding_mode": "ceiling",
    "settlement_overage_policy": "cap_at_quote",
}

_PRICE_SOURCE = (
    "画布既有积分价格表，按0.01元/积分和30%平台毛利反向折算"
)
_PRICE_VERSION = "2026-07-26"
_KIMI_K3_PRICE_SOURCE = (
    "Kimi开放平台K3官方定价："
    "https://platform.kimi.com/docs/pricing/chat-k3"
)
_KIMI_K3_PRICE_VERSION = "2026-07-30"
_MINIMAX_H3_PRICE_SOURCE = (
    "MiniMax开放平台H3官方按量计费："
    "https://platform.minimax.cn/docs/guides/pricing-paygo"
)
_MINIMAX_H3_PRICE_VERSION = "2026-10-09-official-cny"
MINIMAX_H3_MODEL_CODES = frozenset({"minimax-h3", "osprey-minimax-h3", "rayix-minimax-h3", "tencent-minimax-h3"})
_ALIBAILIAN_PRICE_SOURCE = (
    "阿里云百炼官方模型价格页："
    "https://help.aliyun.com/zh/model-studio/model-pricing"
)
_ALIBAILIAN_PRICE_VERSION = "2026-08-14"
_WAVESPEED_IMAGE_25_PRICE_SOURCE = (
    "WaveSpeed Image 2.5 Flare官方模型页："
    "https://wavespeed.ai/models/openai/gpt-image-2.5-flare/text-to-image；"
    "https://wavespeed.ai/models/openai/gpt-image-2.5-flare/edit；"
    "美元成本按1 USD = 7 CNY换算"
)
_WAVESPEED_IMAGE_25_PRICE_VERSION = "2026-09-18"
_SEEDANCE_2_PRICE_SOURCE = (
    "业务方确认的Seedance 2.0积分/输出秒价："
    "标准版无视频70/140/350、有视频80/170/420（480p/720p/1080p）；"
    "fast无视频60/120、有视频65/135；mini无视频45/80、有视频50/90；"
    "移动云和Oasis标准版同价"
)
_SEEDANCE_2_PRICE_VERSION = "2026-09-06-user-confirmed-per-second"
SEEDANCE_2_MODEL_CODES = frozenset({
    "doubao-seedance-2-0", "doubao-seedance-2-0-fast",
    "doubao-seedance-2-0-mini", "moma-seedance-2-0", "oasis-seedance-2-0", "rayix-seedance-2-0",
})
_SEEDANCE_25_PRICE_SOURCE = "火山引擎方舟官方模型价格页"
_SEEDANCE_25_PRICE_VERSION = "2026-09-01"
_SEEDREAM_5_PRO_PRICE_SOURCE = (
    "火山方舟Seedream 5.0 Pro官方定价："
    "https://console.volcengine.com/ark/region:cn-beijing/model/detail?Id=doubao-seedream-5-0-pro"
)
_SEEDREAM_5_PRO_PRICE_VERSION = "2026-10-21-1k-2k-reference-4-points"
SEEDREAM_5_PRO_MODEL_CODE = "doubao-seedream-5-0-pro"
SUBTITLE_ERASE_MODEL_CODE = "video-subtitle-erase"


def _image_price(
        columns: dict[str, str],
        default_column: str = "2k",
        *,
        additional_input_price: str = "0",
        request_parameter_surcharges: dict[str, dict[str, str]] | None = None,
        price_source: str = _PRICE_SOURCE,
        price_version: str = _PRICE_VERSION,
) -> dict[str, Any]:
    rule = {
        "strategy": "image",
        "price_matrix": {"default": columns},
        "default_row": "default",
        "column_parameter": "size",
        "default_column": default_column,
        "included_input_count": 0,
        "additional_input_price": additional_input_price,
        "request_count_field": "max_images",
        "usage_count_field": "output_count",
        "request_parameter_surcharges": request_parameter_surcharges or {},
    }
    return {
        "version": 1,
        "enabled": True,
        "currency": "CNY",
        "cost_basis": "effective",
        "quote_rule": deepcopy(rule),
        "settlement_rule": deepcopy(rule),
        "provider_price_source": price_source,
        "provider_price_version": price_version,
    }


def _video_price(
        columns: dict[str, str],
        *,
        default_resolution: str = "720p",
        bill_input_duration: bool = False,
        bill_output_duration: bool = True,
        usage_input_duration_field: str = "usage.input_video_duration",
        price_source: str = _PRICE_SOURCE,
        price_version: str = _PRICE_VERSION,
) -> dict[str, Any]:
    rule = {
        "strategy": "video_duration",
        "price_per_second": columns,
        "resolution_parameter": "resolution",
        "default_resolution": default_resolution,
        "request_duration_field": "duration",
        "bill_input_duration": bill_input_duration,
        "bill_output_duration": bill_output_duration,
        "usage_input_duration_field": usage_input_duration_field,
        "usage_output_duration_field": "usage.output_video_duration",
    }
    return {
        "version": 1,
        "enabled": True,
        "currency": "CNY",
        "cost_basis": "effective",
        "quote_rule": deepcopy(rule),
        "settlement_rule": deepcopy(rule),
        "provider_price_source": price_source,
        "provider_price_version": price_version,
    }


def _seedance_2_video_price(variant: str = "standard") -> dict[str, Any]:
    # Effective CNY costs at the V4 policy: points * 0.01 * (1 - 0.50).
    without_video, with_video = {
        "standard": (
            {"480p": "0.35", "720p": "0.70", "1080p": "1.75"},
            {"480p": "0.40", "720p": "0.85", "1080p": "2.10"},
        ),
        "fast": (
            {"480p": "0.30", "720p": "0.60"},
            {"480p": "0.325", "720p": "0.675"},
        ),
        "mini": (
            {"480p": "0.225", "720p": "0.40"},
            {"480p": "0.25", "720p": "0.45"},
        ),
    }[variant]
    config = _video_price(
        without_video,
        price_source=_SEEDANCE_2_PRICE_SOURCE,
        price_version=_SEEDANCE_2_PRICE_VERSION,
    )
    for phase in ("quote_rule", "settlement_rule"):
        # Keep the existing V4 map shape readable by older API/worker schemas.
        config[phase]["price_per_second"].update({
            f"{resolution}_with_video_input": cost
            for resolution, cost in with_video.items()
        })
    return config


def _kling_4_video_price() -> dict[str, Any]:
    config = _video_price(
        {"720p": "1.1304", "1080p": "1.692",
         "720p_with_video_input": "0.6768", "1080p_with_video_input": "1.0152"},
        bill_input_duration=True,
        price_source="可灵官方4.0预览价（待正式确认），USD按7.20换算：https://kling.ai/document-api/pricing/base/video",
        price_version="2026-10-26-preview",
    )
    for phase in ("quote_rule", "settlement_rule"):
        # Reference-video billing: max(input, output) + output seconds.
        config[phase]["minimum_input_duration_matches_output"] = True
    return config


def _subtitle_erase_price() -> dict[str, Any]:
    # Business-confirmed 40 points per source second at the active V4 policy:
    # 40 * 0.01 CNY/point * (1 - 0.50 margin) = 0.20 effective CNY.
    # This is the retail tariff expressed in our pricing engine's cost units,
    # not a statement of WaveSpeed's invoiced provider cost.
    config = _video_price(
        {"source": "0.20"}, default_resolution="source",
        bill_input_duration=True, bill_output_duration=False,
        price_source="业务方确认：视频去字幕按原视频实际时长40积分/秒，不重复计算输出时长",
        price_version="2026-09-08-user-confirmed-40-points-per-second",
    )
    for phase in ("quote_rule", "settlement_rule"):
        # Empty means a flat source-second tariff, independent of resolution.
        config[phase]["resolution_parameter"] = ""
    return config


def _minimax_h3_video_price() -> dict[str, Any]:
    rule = {
        "strategy": "video_duration",
        "price_per_second": {
            "768p": "0.50",
            "2k": "0.80",
        },
        "resolution_parameter": "resolution",
        "default_resolution": "2k",
        "request_duration_field": "duration",
        "bill_input_duration": True,
        "bill_output_duration": True,
        "usage_input_duration_field": (
            "usage.input_video_duration"
        ),
        "usage_output_duration_field": (
            "usage.output_video_duration"
        ),
        "included_input_image_count": 5,
        "additional_input_image_price": "0.20",
        "usage_input_image_count_field": (
            "usage.image_count"
        ),
    }
    return {
        "version": 1,
        "enabled": True,
        "currency": "CNY",
        "cost_basis": "list",
        "quote_rule": deepcopy(rule),
        "settlement_rule": deepcopy(rule),
        "provider_price_source": (
            _MINIMAX_H3_PRICE_SOURCE
        ),
        "provider_price_version": (
            _MINIMAX_H3_PRICE_VERSION
        ),
    }


def _seedance_25_video_price() -> dict[str, Any]:
    config = _video_price(
        {
            "480p": "0.44528",
            "720p": "1.00188",
            "1080p": "2.25423",
            "4k": "9.01692",
        },
        price_source=_SEEDANCE_25_PRICE_SOURCE,
        price_version=_SEEDANCE_25_PRICE_VERSION,
    )
    config["cost_basis"] = "list"
    config["quote_rule"].update({
        "included_input_image_count": 1,
        "additional_input_image_price": "0.03",
        "input_role_multipliers": {
            "input_video": "1.15",
            "reference_video": "1.15",
            "reference_audio": "1.10",
        },
        "request_parameter_multipliers": {
            "generate_audio": {"true": "1.25"},
        },
        "request_parameter_surcharges": {
            "provider_options.web_search": {"true": "0.05"},
        },
        "multiplier_mode": "maximum",
    })
    config["settlement_rule"] = {
        "strategy": "video_token",
        "with_video_input_per_million": "28",
        "without_video_input_per_million": "46",
        "usage_token_field": "usage.total_tokens",
        "video_input_roles": ["input_video", "reference_video"],
    }
    return config


def _jinchuan_seedance_25_video_price() -> dict[str, Any]:
    # Bootstrap only. Catalog SQL copies the destination's current SD2.5 price
    # and module tariffs, including administrator overrides.
    config = _seedance_25_video_price()
    config["settlement_rule"] = deepcopy(config["quote_rule"])
    config["settlement_rule"]["usage_output_duration_field"] = "usage.requested_video_duration"
    return config


def _seedream_5_pro_image_price() -> dict[str, Any]:
    """Official 1K/2K costs; first reference free, then 4 retail points each.

    Output prices follow the configured module tariff. Reference retail points
    are fixed independently so the canvas 2.5x markup cannot turn them into 5.
    """
    config = _image_price(
        {"1k": "0.30", "2k": "0.60"},
        "2k",
        additional_input_price="0.02",
        price_source=_SEEDREAM_5_PRO_PRICE_SOURCE,
        price_version=_SEEDREAM_5_PRO_PRICE_VERSION,
    )
    for phase in ("quote_rule", "settlement_rule"):
        config[phase]["included_input_count"] = 1
        config[phase]["additional_input_points"] = 4
    config["cost_basis"] = "list"
    return config


def _image_25_price(*, edit: bool) -> dict[str, Any]:
    """Price outputs at 2x cost; extra edit references at provider cost."""
    config = _image_price(
        (
            {"1k": "0.273", "2k": "0.385", "4k": "0.595"}
            if edit
            else {"1k": "0.168", "2k": "0.280", "4k": "0.490"}
        ),
        "1k",
        # Global 50% margin doubles effective cost. Half the 0.105 CNY
        # provider input charge therefore yields the requested cost-price
        # surcharge to the customer.
        additional_input_price="0.0525" if edit else "0",
        price_source=_WAVESPEED_IMAGE_25_PRICE_SOURCE,
        price_version=_WAVESPEED_IMAGE_25_PRICE_VERSION,
    )
    if edit:
        for phase in ("quote_rule", "settlement_rule"):
            config[phase]["included_input_count"] = 1
    return config


def _token_price(
        *,
        input_per_million: str,
        cached_input_per_million: str,
        output_per_million: str,
        request_max_output_tokens_field: str,
) -> dict[str, Any]:
    rule = {
        "strategy": "token",
        "input_per_million": input_per_million,
        "cached_input_per_million": (
            cached_input_per_million
        ),
        "output_per_million": output_per_million,
        "cache_write_per_million": "0",
        "cache_storage_per_million_hour": "0",
        "request_max_output_tokens_field": (
            request_max_output_tokens_field
        ),
        "quote_input_tokens_per_character": "1",
        "quote_output_tokens_multiplier": "1",
        "usage_input_tokens_field": "prompt_tokens",
        "usage_output_tokens_field": (
            "completion_tokens"
        ),
        "usage_cached_tokens_field": (
            "prompt_tokens_details.cached_tokens"
        ),
    }
    return {
        "version": 1,
        "enabled": True,
        "currency": "CNY",
        "cost_basis": "list",
        "quote_rule": deepcopy(rule),
        "settlement_rule": deepcopy(rule),
        "provider_price_source": (
            _KIMI_K3_PRICE_SOURCE
        ),
        "provider_price_version": (
            _KIMI_K3_PRICE_VERSION
        ),
    }


def _astra_token_price() -> dict[str, Any]:
    config = _token_price(input_per_million="10", cached_input_per_million="1",
                          output_per_million="50", request_max_output_tokens_field="max_tokens")
    config.update(currency="USD", cost_basis="effective",
                  provider_price_source="Azure GPT-6 Astra Global Standard short-context: https://azure.microsoft.com/en-us/blog/gpt-6-astra-sol-and-luna-for-production-agents-in-microsoft-foundry/",
                  provider_price_version="2026-09-29")
    for phase in ("quote_rule", "settlement_rule"):
        config[phase]["cache_write_per_million"] = "12.50"
        config[phase]["usage_input_tokens_field"] = "billing_input_tokens"
    return config


def _wavespeed_canvas_image_price(
        *, muse: bool = False, edit: bool = False,
) -> dict[str, Any]:
    # Published USD list cost * the existing WaveSpeed fixed 7.20 CNY rate.
    # Canvas module pricing applies its normal 2.5x sale rule and membership discount.
    config = _image_price(
        {"default": "0.0792"} if muse else {"1k": "0.288", "2k": "0.432", "4k": "0.972"},
        default_column="default" if muse else "1k",
        additional_input_price="0.0144" if edit and not muse else "0",
        request_parameter_surcharges={} if muse else {
            "provider_options.enable_web_search": {"true": "0.1008"},
            "provider_options.enable_image_search": {"true": "0.1008"},
        },
        price_source=("https://wavespeed.ai/docs/docs-api/meta/meta-muse-image-edit" if muse else
                      "https://wavespeed.ai/models/google/nano-banana-2.1/" + ("edit" if edit else "text-to-image"))
                     + "；按1 USD = 7.20 CNY折算",
        price_version="2026-10-21",
    )
    config["cost_basis"] = "list"
    if muse:
        for phase in ("quote_rule", "settlement_rule"):
            config[phase]["column_parameter"] = ""
    return config


def _midjourney_price() -> dict[str, Any]:
    # WaveSpeed charges per four-image request, never four times the run price.
    config = _image_price({"default": "0.72"}, "default",
        request_parameter_surcharges={"provider_options.hd": {"true": "0.36"}},
        price_source="https://wavespeed.ai/models/midjourney/text-to-image；1 USD = 7.20 CNY；每组4张",
        price_version="2026-10-21")
    config["cost_basis"] = "list"
    for phase in ("quote_rule", "settlement_rule"):
        config[phase].update(column_parameter="", request_count_field="request_count", usage_count_field="request_count")
    return config


RUNTIME_MODEL_PRICING_CONFIGS: dict[str, dict[str, Any]] = {
    "midjourney-text-to-image": _midjourney_price(),
    "midjourney-image-edit": _midjourney_price(),
    "nano-banana-2-1-text-to-image": _wavespeed_canvas_image_price(),
    "nano-banana-2-1-image-edit": _wavespeed_canvas_image_price(edit=True),
    "muse-image-text-to-image": _wavespeed_canvas_image_price(muse=True),
    "muse-image-image-edit": _wavespeed_canvas_image_price(muse=True),
    "hy-image-3-0": _image_price(
        {"1k": "0.20"}, "1k",
        price_source="腾讯TokenHub官方价格及接入截图：https://cloud.tencent.com/document/product/1823/130055",
        price_version="2026-10-13",
    ),
    "hy-image-3-5-preview": _image_price(
        {"1k": "0.15", "2k": "0.15", "4k": "0.20"}, "1k",
        price_source="腾讯TokenHub官方价格及接入截图：https://cloud.tencent.com/document/product/1823/130055",
        price_version="2026-10-13",
    ),
    "gpt-6-astra": _astra_token_price(),
    # Official CNY H3 costs; module-specific admin overrides remain authoritative.
    "rayix-minimax-h3": _minimax_h3_video_price(),
    "osprey-minimax-h3": _minimax_h3_video_price(),
    "doubao-seedream-5-5": {
        **_image_price(
            {"1k": "0.13", "1.5k": "0.13", "2k": "0.23"},
            "2k", additional_input_price="0.05",
            price_source="https://console.volcengine.com/ark/region:cn-beijing/model/detail?Id=doubao-seedream-5-5",
            price_version="2026-11-13",
        ),
        "cost_basis": "list",
    },
    SEEDREAM_5_PRO_MODEL_CODE: _seedream_5_pro_image_price(),
    "gpt-image-2-5-text-to-image": _image_25_price(edit=False),
    "gpt-image-2-5-image-edit": _image_25_price(edit=True),
    "doubao-seedance-2-0": _seedance_2_video_price(),
    "doubao-seedance-2-0-fast": _seedance_2_video_price("fast"),
    "doubao-seedance-2-0-mini": _seedance_2_video_price("mini"),
    "kimi-k3.1-pro": {
        **_token_price(input_per_million="13", cached_input_per_million="1.30",
                       output_per_million="68", request_max_output_tokens_field="max_completion_tokens"),
        "provider_price_source": "https://platform.kimi.com/",
        "provider_price_version": "2026-10-26",
    },
    "kimi-k3": _token_price(
        input_per_million="20",
        cached_input_per_million="2",
        output_per_million="100",
        request_max_output_tokens_field=(
            "max_completion_tokens"
        ),
    ),
    "grok-2-image": _image_price({"1k": "0.49", "2k": "0.49", "4k": "0.49"}),
    "kling-image-3-0": _image_price({"1k": "0.42", "2k": "0.63", "4k": "0.63"}),
    "grok-image": _image_price({"1k": "0.14", "2k": "0.14", "4k": "0.14"}),
    "grok-image-quality": _image_price({"1k": "0.35", "2k": "0.49", "4k": "0.49"}),
    "moma-seedance-2-0": _seedance_2_video_price(),
    "doubao-seedance-2-5": _seedance_25_video_price(),
    "jinchuan-seedance-2-5": _jinchuan_seedance_25_video_price(),
    "kling-4-0": _kling_4_video_price(),
    "kling-3-0": _video_price(
        {"720p": "0.63", "1080p": "0.84", "4k": "1.40"}
    ),
    "grok-video": _video_price({"480p": "0.35", "720p": "0.49"}),
    "minimax-h3": _minimax_h3_video_price(),
    "tencent-minimax-h3": {
        **_minimax_h3_video_price(),
        "provider_price_source": "https://cloud.tencent.com/document/product/1823/130055",
        "provider_price_version": "2026-10-13-tokenhub",
    },
    "hy-video-1-5": _video_price({"720p": "0.30"},
        price_source="https://cloud.tencent.com/document/product/1823/130055",
        price_version="2026-10-13-tokenhub"),
    "tencent-minimax-h3-max": _video_price({"480p": "0.33", "768p": "0.50"}, default_resolution="768p",
        price_source="https://cloud.tencent.com/document/product/1823/130055",
        price_version="2026-10-13-tokenhub"),
    "qwen-image-3-0": _image_price(
        {"1024x1024": "0.18", "2048x2048": "0.18"},
        "1024x1024",
        additional_input_price="0.02",
        price_source=_ALIBAILIAN_PRICE_SOURCE,
        price_version=_ALIBAILIAN_PRICE_VERSION,
    ),
    "qwen-image-3-0-pro": _image_price(
        {"1024x1024": "0.25", "2048x2048": "0.50"},
        "1024x1024",
        additional_input_price="0.02",
        price_source=_ALIBAILIAN_PRICE_SOURCE,
        price_version=_ALIBAILIAN_PRICE_VERSION,
    ),
    "z-image-turbo": _image_price(
        {"1024x1024": "0.10", "2048x2048": "0.10"},
        "1024x1024",
        request_parameter_surcharges={
            "provider_options.prompt_extend": {"true": "0.10"},
        },
        price_source=_ALIBAILIAN_PRICE_SOURCE,
        price_version=_ALIBAILIAN_PRICE_VERSION,
    ),
    "vidu-image": _image_price(
        {
            "1024x1024": "0.625",
            "2048x2048": "1.00",
            "2880x2880": "1.46875",
        },
        "1024x1024",
        price_source=_ALIBAILIAN_PRICE_SOURCE,
        price_version=_ALIBAILIAN_PRICE_VERSION,
    ),
    "vidu2-fast": _image_price(
        {"1024x1024": "0.28125"},
        "1024x1024",
        price_source=_ALIBAILIAN_PRICE_SOURCE,
        price_version=_ALIBAILIAN_PRICE_VERSION,
    ),
    "vidu2-pro": _image_price(
        {
            "1024x1024": "0.9375",
            "2048x2048": "0.9375",
            "4096x4096": "1.71875",
        },
        "1024x1024",
        price_source=_ALIBAILIAN_PRICE_SOURCE,
        price_version=_ALIBAILIAN_PRICE_VERSION,
    ),
    "vidu3-fast": _image_price(
        {
            "1024x1024": "0.46875",
            "2048x2048": "0.78125",
            "4096x4096": "1.09375",
        },
        "1024x1024",
        price_source=_ALIBAILIAN_PRICE_SOURCE,
        price_version=_ALIBAILIAN_PRICE_VERSION,
    ),
    # Use the highest documented audio/reference-video rate for quoting so a
    # later provider usage response can never turn a valid request into an
    # unpriced generation.
    "kling-v3": _video_price(
        {"720p": "0.9", "1080p": "1.2"},
        price_source=_ALIBAILIAN_PRICE_SOURCE,
        price_version=_ALIBAILIAN_PRICE_VERSION,
    ),
    "kling-v3-omni": _video_price(
        {"720p": "0.9", "1080p": "1.2"},
        price_source=_ALIBAILIAN_PRICE_SOURCE,
        price_version=_ALIBAILIAN_PRICE_VERSION,
    ),
    # The output duration follows the source video. Billing that duration via
    # the input-duration slot keeps both quote and settlement measurable.
    "wan3-0-video": _video_price(
        {"480p": "0.3", "720p": "0.6", "1080p": "1.2"},
        bill_input_duration=True,
        price_source="https://help.aliyun.com/zh/model-studio/wan3-0-video",
        price_version="2026-09-15",
    ),
    "wan2-2-animate-mix": _video_price(
        {"720p": "0.9"},
        bill_input_duration=True,
        bill_output_duration=False,
        usage_input_duration_field="usage.video_duration",
        price_source=_ALIBAILIAN_PRICE_SOURCE,
        price_version=_ALIBAILIAN_PRICE_VERSION,
    ),
    "rayix-seedance-2-0": {
        **_seedance_2_video_price(),
        "provider_price_source": "沿用 Seedance 2.0标准版积分规则；非RayiX供应商报价",
    },
    "oasis-seedance-2-0": _seedance_2_video_price(),
}


for tier, rates in (
    ("pro", {"540p": "0.3125", "720p": "0.78125", "1080p": "0.9375"}),
    ("turbo", {"540p": "0.25", "720p": "0.375", "1080p": "0.4375"}),
):
    for suffix in ("t2v", "i2v", "first-last"):
        RUNTIME_MODEL_PRICING_CONFIGS[f"vidu-q3-{tier}-{suffix}"] = _video_price(
            rates, price_source=_ALIBAILIAN_PRICE_SOURCE, price_version="2026-11-09"
        )


SUBTITLE_ERASE_PRICING_CONFIG = _subtitle_erase_price()
RUNTIME_MODEL_PRICING_CONFIGS[SUBTITLE_ERASE_MODEL_CODE] = deepcopy(SUBTITLE_ERASE_PRICING_CONFIG)


def resolve_runtime_model_pricing_config(
        model_code: str,
        pricing_config: dict[str, Any] | None,
) -> dict[str, Any]:
    """Return the effective code-owned pricing without mutating DB data.

    Seedance 2.0 variants and subtitle erasure have business-confirmed
    per-second point prices shared by catalog responses and task quotes.
    Returning the complete canonical config also repairs environments whose model
    still mixes a duration quote with a token settlement rule.
    """
    resolved = deepcopy(pricing_config or {})
    if model_code in {"jinchuan-seedance-2-5", "jinchuan-kling-4"}:
        return deepcopy(RUNTIME_MODEL_PRICING_CONFIGS[model_code])
    if model_code in MINIMAX_H3_MODEL_CODES:
        return deepcopy(RUNTIME_MODEL_PRICING_CONFIGS[model_code])
    if model_code == SUBTITLE_ERASE_MODEL_CODE:
        return deepcopy(SUBTITLE_ERASE_PRICING_CONFIG)
    if model_code == SEEDREAM_5_PRO_MODEL_CODE:
        return deepcopy(
            RUNTIME_MODEL_PRICING_CONFIGS[model_code]
        )
    if model_code not in SEEDANCE_2_MODEL_CODES:
        return resolved
    return deepcopy(
        RUNTIME_MODEL_PRICING_CONFIGS[model_code]
    )

# Production 5ee46f33 upscale cost; canonical policy supplies exchange rate/margin.
RUNTIME_MODEL_PRICING_CONFIGS["ws-image-upscale"] = {
    "enabled": True, "currency": "USD",
    "quote_rule": {"strategy": "fixed", "price": "0.01"},
    "settlement_rule": {"strategy": "fixed", "price": "0.01"},
}


# FullCup costs are independent of other providers and their historical tariffs.
from applications.hidata_backend.hidata_common_backend.src.config.jinchuan_models import (
    MODELS as JINCHUAN_MODELS, pricing as jinchuan_pricing,
)
RUNTIME_MODEL_PRICING_CONFIGS.update({code: jinchuan_pricing(code) for code in JINCHUAN_MODELS})

from applications.hidata_backend.hidata_common_backend.src.config.xiaojuzi_models import (
    FULL_MODEL_CODE as XIAOJUZI_FULL_MODEL_CODE, MODEL_CODE as XIAOJUZI_MODEL_CODE,
    full_pricing as xiaojuzi_full_pricing, pricing as xiaojuzi_pricing,
)
RUNTIME_MODEL_PRICING_CONFIGS[XIAOJUZI_MODEL_CODE] = xiaojuzi_pricing()
RUNTIME_MODEL_PRICING_CONFIGS[XIAOJUZI_FULL_MODEL_CODE] = xiaojuzi_full_pricing()

from applications.hidata_backend.hidata_common_backend.src.config.xiaojuzi_models import A1_MODEL_CODE, a1_pricing
RUNTIME_MODEL_PRICING_CONFIGS[A1_MODEL_CODE] = a1_pricing()

from applications.hidata_backend.hidata_common_backend.src.config.xiaojuzi_models import STABLE_MODEL_CODE, stable_pricing
RUNTIME_MODEL_PRICING_CONFIGS[STABLE_MODEL_CODE] = stable_pricing()

from applications.hidata_backend.hidata_common_backend.src.config.magi_models import MODELS as MAGI_MODELS, pricing as magi_pricing
RUNTIME_MODEL_PRICING_CONFIGS.update({code: magi_pricing() for code in MAGI_MODELS})

from applications.hidata_backend.shared.providers.token6688_video import ALL_MODELS as TOKEN_VIDEO_MODELS, pricing as token_video_pricing
RUNTIME_MODEL_PRICING_CONFIGS.update({code: token_video_pricing(code) for code in TOKEN_VIDEO_MODELS})

from applications.hidata_backend.shared.providers import happywan
RUNTIME_MODEL_PRICING_CONFIGS.update({code: happywan.pricing(code) for code in happywan.MODELS})

from applications.hidata_backend.shared.providers.token6688_audio import pricing as suno_pricing
RUNTIME_MODEL_PRICING_CONFIGS["suno-music"] = suno_pricing()

from applications.hidata_backend.shared.providers import nano_banana_3
RUNTIME_MODEL_PRICING_CONFIGS.update({code: nano_banana_3.pricing(code) for code in nano_banana_3.CODES})

from applications.hidata_backend.shared.providers import dreamkey, hispeed
RUNTIME_MODEL_PRICING_CONFIGS[dreamkey.CODE] = dreamkey.pricing()
RUNTIME_MODEL_PRICING_CONFIGS[hispeed.CODE] = hispeed.pricing()
