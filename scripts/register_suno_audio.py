"""Preview or register Suno in the local catalogue; never updates servers."""
import argparse
from copy import deepcopy
import json

from applications.hidata_backend.shared.providers.token6688_audio import MODEL, PROVIDER, SALE, capabilities, pricing


def register(apply=False):
    spec = {"name": "Suno 音乐", "capabilities": capabilities(), "pricing_config": pricing(),
            "default_params": {"music_mode": "song", "vocal_gender": "auto"}, "sale": SALE}
    if not apply:
        print(json.dumps(spec, ensure_ascii=False, indent=2))
        return
    from django.db import connection, transaction
    from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
    from applications.hidata_backend.hidata_common_backend.src.service.module_pricing_service import MODULES, tariff_key
    from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import access_key
    from applications.hidata_backend.hidata_common_backend.src.service.ai_service import AiService

    host = str(connection.settings_dict.get("HOST") or "")
    if host not in {"", "localhost", "127.0.0.1", "::1"} and not host.startswith("/"):
        raise ValueError("只允许本地数据库；线上目录需单独发布")
    with transaction.atomic():
        provider, _ = AiProvider.objects.get_or_create(code=PROVIDER, defaults={
            "name": "AI工坊 · 音频", "provider_type": "api", "status": 1,
            "config": {"credential_env": "TOKEN6688_AUDIO_API_KEY", "key_name": "音频"}})
        existing = AiModel.objects.filter(code=MODEL).first()
        if existing and (existing.provider_id != provider.pk or existing.model_type != "audio"):
            raise ValueError("Suno 模型编码已被其他模型占用")
        _, created = AiModel.objects.get_or_create(code=MODEL, defaults={"provider": provider,
            "name": spec["name"], "model_type": "audio", "input_types": ["text"], "output_types": ["audio"],
            "default_params": spec["default_params"], "pricing_config": pricing(), "status": 1})
        for module in MODULES:
            SystemConfig.objects.get_or_create(config_key=tariff_key(module, MODEL), defaults={
                "config_value": {"revision": 1, "sale": deepcopy(SALE)}, "status": 1, "is_public": False})
        acl = SystemConfig.objects.filter(config_key=access_key("doubao-seed-tts-2-0"), status=1).first()
        if acl:
            SystemConfig.objects.get_or_create(config_key=access_key(MODEL), defaults={
                "config_value": deepcopy(acl.config_value), "status": 1, "is_public": False})
        transaction.on_commit(AiService.clear_catalog_cache)
    print(MODEL, "created" if created else "already present; existing settings preserved", "default: CNY 1.20 / job")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.apply:
        from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
        setup_django()
    register(args.apply)
