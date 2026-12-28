"""Register WaveSpeed variants with the existing Canvas tariff and account ACL."""

from copy import deepcopy

from django.db import transaction

from applications.hidata_backend.hidata_common_backend.src.model.ai_model import (
    AiModel,
    AiProvider,
)
from applications.hidata_backend.hidata_common_backend.src.model.system_model import (
    SystemConfig,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import (
    ModelPricingConfigSchema,
)
from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import (
    ModelAccess,
    access_key,
)
from applications.hidata_backend.hidata_common_backend.src.service.module_pricing_service import (
    ModuleTariff,
    tariff_key,
)

VARIANTS = {
    "ws-grok-image": (
        "grok-image",
        "Grok Image（WaveSpeed）",
        {"ratio": "1:1", "max_images": 1, "output_format": "png"},
    ),
    "ws-grok-image-quality": (
        "grok-image-quality",
        "Grok Image Quality（WaveSpeed）",
        {"size": "2k", "ratio": "1:1", "max_images": 1, "output_format": "png"},
    ),
    "ws-grok-video": (
        "grok-video",
        "Grok Video（WaveSpeed）",
        {"duration": 6, "resolution": "720p", "ratio": "16:9"},
    ),
}
HIDDEN_ACCOUNTS = ("sfba", "test")


def variant_defaults(code, source, provider):
    _, name, params = VARIANTS[code]
    pricing = deepcopy(source.pricing_config)
    parsed = ModelPricingConfigSchema.model_validate(pricing)
    if not parsed.enabled:
        raise ValueError(f"源模型{source.code}定价未启用")
    pricing["provider_price_source"] = (
        f"沿用Canvas {source.code}客户计价规则；非WaveSpeed供应商成本报价"
    )
    return dict(
        provider=provider,
        name=name,
        model_type=source.model_type,
        input_types=["text", "image"],
        output_types=deepcopy(source.output_types),
        default_params=deepcopy(params),
        pricing_config=pricing,
        status=1,
    )


@transaction.atomic
def register_wavespeed_grok(*, apply=False):
    """Default is a read-only preview. All catalog, tariff and ACL writes are atomic."""
    provider = AiProvider.objects.get(code="wavespeed", status=1)
    users = list(
        User.objects.filter(account__in=HIDDEN_ACCOUNTS).values("id", "account")
    )
    access = ModelAccess(hidden_user_ids=[u["id"] for u in users]).model_dump(
        mode="json"
    )
    plan = []
    for code, (source_code, _, _) in VARIANTS.items():
        source = AiModel.objects.get(code=source_code)
        defaults = variant_defaults(code, source, provider)
        existing = AiModel.objects.filter(code=code).first()
        if existing and existing.provider_id != provider.id:
            raise ValueError(f"模型编码已被其他服务商使用：{code}")
        tariff = SystemConfig.objects.filter(
            config_key=tariff_key("canvas", source_code), status=1
        ).first()
        if tariff:
            ModuleTariff.model_validate(tariff.config_value)
        plan.append((code, defaults, deepcopy(tariff.config_value) if tariff else None))
    if apply:
        for code, defaults, tariff in plan:
            # ACL is written in the same transaction before enabling the model.
            SystemConfig.objects.update_or_create(
                config_key=access_key(code),
                defaults={
                    "config_value": access,
                    "description": "WaveSpeed Grok：隐藏sfba/test（仅已存在账号）",
                    "is_public": False,
                    "status": 1,
                },
            )
            AiModel.objects.update_or_create(code=code, defaults=defaults)
            if tariff is not None:
                SystemConfig.objects.update_or_create(
                    config_key=tariff_key("canvas", code),
                    defaults={
                        "config_value": tariff,
                        "description": f"复制Canvas {VARIANTS[code][0]}定价",
                        "is_public": False,
                        "status": 1,
                    },
                )
            else:
                SystemConfig.objects.filter(
                    config_key=tariff_key("canvas", code)
                ).update(status=0)
        from applications.hidata_backend.hidata_common_backend.src.service.ai_service import (
            AiService,
        )

        transaction.on_commit(AiService.clear_catalog_cache)
    return {
        "applied": apply,
        "models": [code for code, _, _ in plan],
        "hidden_accounts": [u["account"] for u in users],
        "missing_accounts_skipped": sorted(
            set(HIDDEN_ACCOUNTS) - {u["account"] for u in users}
        ),
        "canvas_tariffs_copied": [
            code for code, _, tariff in plan if tariff is not None
        ],
    }
