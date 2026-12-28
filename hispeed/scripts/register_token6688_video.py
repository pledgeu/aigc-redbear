"""Register the selected 视频 models, lane costs and 1.6 tariffs locally."""
import argparse
from copy import deepcopy
import json

from applications.hidata_backend.shared.providers.token6688_video import MODELS, PROVIDER, SALE, capabilities, pricing


def register(apply=False, *, models=MODELS, provider_code=PROVIDER, key_name="视频", credential_env="TOKEN6688_VIDEO_API_KEY"):
    MODELS = models
    PROVIDER = provider_code
    if not apply:
        print(json.dumps({code: {"name": m["name"], "capabilities": capabilities(code), "pricing_config": pricing(code), "sale": SALE}
                          for code, m in MODELS.items()}, ensure_ascii=False, indent=2))
        return
    from django.db import connection, transaction
    from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
    from applications.hidata_backend.hidata_common_backend.src.service.module_pricing_service import MODULES, tariff_key
    from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import access_key
    from applications.hidata_backend.hidata_common_backend.src.service.ai_service import AiService

    host = str(connection.settings_dict.get("HOST") or "")
    if host not in {"", "localhost", "127.0.0.1", "::1"} and not host.startswith("/"):
        raise ValueError("此命令仅初始化本地数据库；服务器配置需另行发布")
    with transaction.atomic():
        provider, _ = AiProvider.objects.get_or_create(code=PROVIDER, defaults={
            "name": "AI工坊 · " + key_name, "provider_type": "api", "status": 1,
            "config": {"credential_env": credential_env, "key_name": key_name}})
        acl = SystemConfig.objects.filter(config_key=access_key("magi-2"), status=1).first()
        for code, spec in MODELS.items():
            existing = AiModel.objects.filter(code=code).first()
            if existing and (existing.provider_id != provider.pk or existing.model_type != "video"):
                raise ValueError(f"模型编码冲突：{code}")
            caps = capabilities(code)
            inputs = ["text", "image"] + (["video"] if caps["max_reference_videos"] else []) + (["audio"] if caps["max_reference_audios"] else [])
            AiModel.objects.update_or_create(code=code, defaults={"provider": provider, "name": spec["name"],
                "model_type": "video", "input_types": inputs, "output_types": ["video"],
                "default_params": deepcopy(spec["defaults"]), "pricing_config": pricing(code), "status": 1})
            for module in MODULES:
                row = SystemConfig.objects.filter(config_key=tariff_key(module, code)).first()
                revision = int((row.config_value or {}).get("revision", 0)) + 1 if row else 1
                SystemConfig.objects.update_or_create(config_key=tariff_key(module, code), defaults={
                    "config_value": {"revision": revision, "sale": deepcopy(SALE)}, "status": 1, "is_public": False})
            if acl:
                SystemConfig.objects.get_or_create(config_key=access_key(code), defaults={
                    "config_value": deepcopy(acl.config_value), "status": 1, "is_public": False})
            print(code, "registered", len(spec["channels"]), "lanes; max cost × 1.6")
        transaction.on_commit(AiService.clear_catalog_cache)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.apply:
        from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
        setup_django()
    register(args.apply)
