"""预览小橘子目录。全部线路下架后，--apply 只停用本地仍启用的旧型号。"""
import argparse
import json
from copy import deepcopy
from applications.hidata_backend.shared.providers.retired_models import RETIRED_MODELS, RETIRED_PROVIDERS

from applications.hidata_backend.hidata_common_backend.src.config.xiaojuzi_models import (
    STABLE_MODEL_CODE, STABLE_MODEL_NAME, STABLE_DEFAULT_PARAMS, STABLE_SALE, stable_pricing,
    A1_DEFAULT_PARAMS, A1_MODEL_CODE, A1_MODEL_NAME, A1_SALE, a1_pricing,
    DEFAULT_PARAMS, FULL_DEFAULT_PARAMS, FULL_MODEL_CODE, FULL_MODEL_NAME, FULL_SALE,
    MODEL_CODE, MODEL_NAME, SALE, full_pricing, pricing,
)


def register(apply=False):
    retired = "xiaojuzi" in RETIRED_PROVIDERS
    if not apply:
        if retired:
            print(json.dumps({"models": []}))
            return
        models = [
            {"code": STABLE_MODEL_CODE, "name": STABLE_MODEL_NAME, "pricing_config": stable_pricing(), "sale": STABLE_SALE},
            {"code": A1_MODEL_CODE, "name": A1_MODEL_NAME, "pricing_config": a1_pricing(), "sale": A1_SALE},
            {"code": MODEL_CODE, "name": MODEL_NAME, "pricing_config": pricing(), "sale": SALE},
            {"code": FULL_MODEL_CODE, "name": FULL_MODEL_NAME, "pricing_config": full_pricing(), "sale": FULL_SALE},
        ]
        print(json.dumps({"models": [model for model in models if model['code'] not in RETIRED_MODELS]}, ensure_ascii=False, indent=2))
        return
    from django.db import connection, transaction
    from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
    from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import access_key
    from applications.hidata_backend.hidata_common_backend.src.service.module_pricing_service import MODULES, tariff_key
    from applications.hidata_backend.hidata_common_backend.src.service.ai_service import AiService

    host = str(connection.settings_dict.get("HOST") or "")
    if host not in {"", "localhost", "127.0.0.1", "::1"} and not host.startswith("/"):
        raise ValueError("仅允许初始化本地数据库；生产请使用发布SQL")
    with transaction.atomic():
        if retired:
            # Do not recreate a missing provider or overwrite archived rows.
            changed = AiModel.objects.filter(
                provider__code="xiaojuzi", status=1,
                code__in=(MODEL_CODE, FULL_MODEL_CODE, A1_MODEL_CODE, STABLE_MODEL_CODE),
            ).update(status=0)
            if changed:
                transaction.on_commit(AiService.clear_catalog_cache)
            print(f"小橘子已退役，停用 {changed} 个旧型号。")
            return
        provider, _ = AiProvider.objects.get_or_create(code="xiaojuzi", defaults={
            "name": "小橘子API", "provider_type": "api", "status": 1})
        AiModel.objects.filter(provider=provider, code__in=RETIRED_MODELS, status=1).update(status=0)
        acl = SystemConfig.objects.filter(config_key=access_key("doubao-seedance-2-5"), status=1).first()
        for code, name, defaults, cost_config, sale in (
            (STABLE_MODEL_CODE, STABLE_MODEL_NAME, STABLE_DEFAULT_PARAMS, stable_pricing(), STABLE_SALE),
            (A1_MODEL_CODE, A1_MODEL_NAME, A1_DEFAULT_PARAMS, a1_pricing(), A1_SALE),
            (MODEL_CODE, MODEL_NAME, DEFAULT_PARAMS, pricing(), SALE),
            (FULL_MODEL_CODE, FULL_MODEL_NAME, FULL_DEFAULT_PARAMS, full_pricing(), FULL_SALE),
        ):
            if code in RETIRED_MODELS:
                continue
            model, created = AiModel.objects.get_or_create(code=code, defaults={
                "provider": provider, "name": name, "model_type": "video",
                "input_types": (["text", "image", "audio"] if code == STABLE_MODEL_CODE else ["text", "image", "video", "audio"]), "output_types": ["video"],
                "default_params": deepcopy(defaults), "pricing_config": cost_config, "status": 1})
            if model.provider_id != provider.pk:
                raise ValueError(f"{code}编码已绑定其他服务商，拒绝覆盖")
            if not created:
                model.name = name
                model.default_params = deepcopy(defaults)
                model.pricing_config = deepcopy(cost_config)
                model.save(update_fields=["name", "default_params", "pricing_config", "updated_at"])
            for module in MODULES:
                tariff, tariff_created = SystemConfig.objects.get_or_create(config_key=tariff_key(module, code), defaults={
                    "config_value": {"revision": 1, "sale": deepcopy(sale)}, "status": 1, "is_public": False})
                if (
                    not tariff_created
                    and tariff.config_value.get("revision") == 1
                    and tariff.config_value.get("sale") == {"mode": "multiplier", "multiplier": "1"}
                ):
                    tariff.config_value = {"revision": 1, "sale": deepcopy(sale)}
                    tariff.save(update_fields=["config_value", "updated_at"])
            if acl:
                SystemConfig.objects.get_or_create(config_key=access_key(code), defaults={
                    "config_value": deepcopy(acl.config_value), "status": 1, "is_public": False})
            print(code, "created" if created else "preserved")
        transaction.on_commit(AiService.clear_catalog_cache)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.apply:
        from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
        setup_django()
    register(args.apply)
