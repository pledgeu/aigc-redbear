"""Preview/register Token6688 MAGI in the local catalog without changing existing tariffs."""
import argparse
import json
from copy import deepcopy

from applications.hidata_backend.hidata_common_backend.src.config.magi_models import MODELS, SALE, pricing

# Token6688 retired this ID. Keep its adapter and old pricing snapshots intact.
RETIRED_CODE = "magi-2-special"


def register(apply=False):
    available = {code: spec for code, spec in MODELS.items() if code != RETIRED_CODE}
    if not apply:
        print(json.dumps({"provider": "token6688", "models": [
            {"code": code, "name": spec["name"], "pricing_config": pricing(), "sale": SALE}
            for code, spec in available.items()]}, ensure_ascii=False, indent=2))
        return
    from django.db import connection, transaction
    from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
    from applications.hidata_backend.hidata_common_backend.src.service.module_pricing_service import MODULES, tariff_key
    from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import access_key
    from applications.hidata_backend.hidata_common_backend.src.service.ai_service import AiService

    host = str(connection.settings_dict.get("HOST") or "")
    if host not in {"", "localhost", "127.0.0.1", "::1"} and not host.startswith("/"):
        raise ValueError("此工具仅初始化本地数据库；生产需另行批准发布")
    with transaction.atomic():
        provider, _ = AiProvider.objects.get_or_create(code="token6688", defaults={
            "name": "Token6688 AI 工坊", "provider_type": "api", "status": 1})
        AiModel.objects.filter(provider=provider, code=RETIRED_CODE, model_type="video", status=1).update(status=0)
        acl = SystemConfig.objects.filter(config_key=access_key("xiaojuzi-seedance-2-5-stable"), status=1).first()
        for code, spec in available.items():
            model, created = AiModel.objects.get_or_create(code=code, defaults={
                "provider": provider, "name": spec["name"], "model_type": "video",
                "input_types": ["text", "image", "video", "audio"], "output_types": ["video"],
                "default_params": {"resolution": "1080p", "ratio": "16:9", "duration": spec["duration"]},
                "pricing_config": pricing(), "status": 1})
            if model.provider_id != provider.pk or model.model_type != "video":
                raise ValueError(f"模型编码冲突：{code}")
            for module in MODULES:
                SystemConfig.objects.get_or_create(config_key=tariff_key(module, code), defaults={
                    "config_value": {"revision": 1, "sale": deepcopy(SALE)}, "status": 1, "is_public": False})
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
