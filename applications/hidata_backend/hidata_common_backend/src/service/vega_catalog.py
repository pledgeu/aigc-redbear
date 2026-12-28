"""Register Vega Pro with the approved 100-point price per generated video."""
from decimal import Decimal
from django.db import transaction
from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
from applications.hidata_backend.hidata_common_backend.src.service.module_pricing_service import MODULES, ModuleTariff, tariff_key
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService

VEGA_MODELS = {
    "wand-vega-video-1-0-pro": "Vega Video Pro 1.0",
    "wand-vega-video-1-5-pro": "Vega Video Pro 1.5",
}


def fixed_video_price(policy):
    sale = Decimal(100) * policy.point_value_cny
    # Existing pricing schema requires a cost basis. This is an effective
    # accounting basis derived from the approved sale, not a supplier quote.
    basis = sale * (Decimal(1) - policy.target_margin_rate)
    config = {"version": 1, "enabled": True, "currency": "CNY", "cost_basis": "effective",
              "quote_rule": {"strategy": "fixed", "price": str(basis)},
              "settlement_rule": {"strategy": "fixed", "price": str(basis)},
              "provider_price_source": "客户售价100积分反算内部计价基数；非供应商实际成本"}
    tariff = ModuleTariff(sale={"mode": "fixed", "unit_price_cny": str(sale)})
    return config, tariff


@transaction.atomic
def register_vega(*, apply=False):
    provider = AiProvider.objects.filter(code="tencent_vod").first()
    if apply and provider is None:
        provider = AiProvider.objects.create(code="tencent_vod", name="腾讯云 VOD", provider_type="api", config={}, status=1)
    if provider is not None and provider.status != 1:
        raise ValueError("腾讯云 VOD 供应商已停用")
    config, tariff = fixed_video_price(PricingService.get_global_policy())
    for code, name in VEGA_MODELS.items():
        existing = AiModel.objects.filter(code=code).first()
        if existing and (provider is None or existing.provider_id != provider.id):
            raise ValueError(f"模型编码已被其他供应商使用：{code}")
        if not apply:
            continue
        AiModel.objects.update_or_create(code=code, defaults={
            "provider": provider, "name": name, "model_type": "video", "input_types": ["text", "image", "video", "audio"],
            "output_types": ["video"], "default_params": {"resolution": "720p", "ratio": "16:9", "duration": 5, "generate_audio": True},
            "pricing_config": config, "status": 1,
        })
        for module in MODULES:
            key = tariff_key(module, code)
            previous = SystemConfig.objects.filter(config_key=key).first()
            value = tariff.model_dump(mode="json")
            value["revision"] = int((previous.config_value if previous else {}).get("revision", 0)) + 1
            SystemConfig.objects.update_or_create(config_key=key, defaults={
                "config_value": value, "description": f"{name} 每次生成100积分", "status": 1, "is_public": False,
            })
    if apply:
        from applications.hidata_backend.hidata_common_backend.src.service.ai_service import AiService
        transaction.on_commit(AiService.clear_catalog_cache)
    return {"applied": apply, "models": list(VEGA_MODELS), "points_per_video": 100, "modules": list(MODULES)}
