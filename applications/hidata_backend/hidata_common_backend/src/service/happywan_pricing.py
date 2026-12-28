"""Official discount quotes, with unchanged settlement for historical snapshots."""
from copy import deepcopy

from applications.hidata_backend.shared.providers import happywan, token6688_video as video


def quote(params, files, prompt, usd_cny_rate, commercial, *, code=happywan.MODEL_CODE):
    # Validate the existing product profile locally; official requests no
    # longer depend on another supplier's price-estimate endpoint.
    from ..utils.exception import BusinessException
    from applications.hidata_backend.shared.providers.token6688 import Token6688Error
    values = {**params, "prompt": prompt, "images": [], "videos": [], "audios": []}
    options = dict(params.get("provider_options") or {})
    options.update(videos_durations=[], audios_durations=[])
    values["provider_options"] = options
    for item in files:
        role, url = item.get("role"), item.get("public_url") or ""
        if not url and item.get("storage_path"):
            # Production snapshots deliberately defer signed URLs until use.
            # Validate the owned stored asset without changing its snapshot.
            from types import SimpleNamespace
            from .files_service import FileService
            record = SimpleNamespace(**{**item, "storage_type": "oss", "metadata": item.get("metadata") or {}})
            url = FileService.build_access_url(record) or ""
        if role in {"reference_image", "first_frame", "last_frame"}:
            values["images"].append({"url": url, "role": role})
        elif role in {"input_video", "reference_video", "reference_audio"}:
            field = "audios" if role == "reference_audio" else "videos"
            values[field].append(url)
            options[field + "_durations"].append(item.get("duration"))
        else:
            raise BusinessException("HappyWan不支持该素材角色", 400)
    try:
        happywan.build_body(values, happywan.MODELS[code]["model_id"])
    except Token6688Error as exc:
        raise BusinessException(str(exc), exc.status) from exc
    return happywan.pricing(code), {**deepcopy(commercial or {}), "model_code": code, "media_type": "video",
        "sale": deepcopy(happywan.SALE), "happywan_pricing_version": happywan.PRICE_VERSION}


def settlement_context(snapshot, usage, model_pricing):
    """A safe fallback changes provider cost, never the accepted retail quote."""
    from ..schema.pricing_schema import ModelPricingConfigSchema
    from ..utils.exception import BusinessException

    commercial = snapshot.get("commercial") or {}
    code = commercial.get("model_code")
    provider = usage.get("provider_name")
    if code not in {*happywan.MODEL_CODES, happywan.SOURCE_CODE}:
        return model_pricing, commercial
    if provider not in {None, "alibailian", video.STABLE_PROVIDER}:
        raise BusinessException("HappyWan结算服务商与报价不匹配", 502)
    if code == happywan.SOURCE_CODE and provider == "alibailian":
        config = commercial.get("happywan_cost_config")
        if not config:
            raise BusinessException("HappyWan缺少百炼成本快照", 502)
        model_pricing = ModelPricingConfigSchema.model_validate(config)
    elif code in happywan.MODEL_CODES and provider == video.STABLE_PROVIDER:
        if "retail_basis" not in commercial:
            raise BusinessException("百炼折扣价任务不可自动切换为第三方计价渠道", 502)
        basis = commercial["retail_basis"]["quote_rule"]
        config = video.pricing(happywan.SOURCE_CODE)
        config.update(quote_rule=deepcopy(basis), settlement_rule=deepcopy(basis))
        model_pricing = ModelPricingConfigSchema.model_validate(config)
    else:
        return model_pricing, commercial
    return model_pricing, {**commercial, "sale": {
        "mode": "fixed", "unit_price_cny": snapshot["quote_result"]["sale_amount_cny"],
    }}
