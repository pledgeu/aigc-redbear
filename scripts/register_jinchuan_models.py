"""Register current FullCup routes; preview unless --apply (local DB only)."""
import argparse
from copy import deepcopy

from applications.hidata_backend.hidata_common_backend.src.config.jinchuan_models import MODELS, pricing, retail_sale
from applications.hidata_backend.shared.providers.retired_models import RETIRED_MODELS


def register(apply=False):
    if not apply:
        for code, spec in MODELS.items():
            if code in RETIRED_MODELS:
                continue
            print(code, spec["name"], spec["prices"], retail_sale(code))
        return
    from django.db import connection, transaction
    from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
    from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import access_key
    from applications.hidata_backend.hidata_common_backend.src.service.module_pricing_service import MODULES, tariff_key
    from applications.hidata_backend.hidata_common_backend.src.service.ai_service import AiService

    host = str(connection.settings_dict.get("HOST") or "")
    if host not in {"", "localhost", "127.0.0.1", "::1"} and not host.startswith("/"):
        raise ValueError("仅允许初始化本地数据库；生产请使用发布 SQL")
    with transaction.atomic():
        provider, _ = AiProvider.objects.get_or_create(code="jinchuan", defaults={
            "name": "FullCup AI", "provider_type": "api", "status": 1})
        AiModel.objects.filter(provider=provider, code__in=RETIRED_MODELS, status=1).update(status=0)
        for code, spec in MODELS.items():
            if code in RETIRED_MODELS:
                continue
            inputs = ["text", "image", "audio"] + (["video"] if spec.get("videos") else [])
            model, created = AiModel.objects.get_or_create(code=code, defaults={
                "provider": provider, "name": spec["name"], "model_type": "video",
                "input_types": inputs, "output_types": ["video"], "status": spec.get("initial_status", 1),
                "default_params": {"duration": 5, "resolution": "768p" if "768p" in spec["prices"] else "720p",
                                   "ratio": "16:9", "generate_audio": True},
                "pricing_config": pricing(code)})
            if model.provider_id != provider.pk:
                raise ValueError(f"{code} 已绑定其他服务商，拒绝覆盖")
            for module in MODULES:
                tariff, tariff_created = SystemConfig.objects.get_or_create(config_key=tariff_key(module, code), defaults={
                    "config_value": {"revision": 1, "sale": retail_sale(code)},
                    "status": 1, "is_public": False})
                if (
                    not tariff_created
                    and code == "jinchuan-seedance-2-5"
                    and tariff.config_value.get("revision") == 1
                    and tariff.config_value.get("sale") in (
                        {"mode": "multiplier", "multiplier": "2.5"},
                        {"mode": "multiplier", "multiplier": "1.6"},
                    )
                ):
                    tariff.config_value = {"revision": 1, "sale": retail_sale(code)}
                    tariff.save(update_fields=["config_value", "updated_at"])
            acl = SystemConfig.objects.filter(config_key=access_key(spec["source"]), status=1).first()
            if acl:
                SystemConfig.objects.get_or_create(config_key=access_key(code), defaults={
                    "config_value": deepcopy(acl.config_value), "status": 1, "is_public": False})
            print(code, "created" if created else "preserved")
        # Do not silently change the administrator's current primary provider.
        transaction.on_commit(AiService.clear_catalog_cache)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.apply:
        from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
        setup_django()
    register(args.apply)
