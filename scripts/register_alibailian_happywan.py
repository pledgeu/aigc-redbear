"""Register the additional HappyWan route locally; preserve existing preference."""
import argparse
from copy import deepcopy
import json

from applications.hidata_backend.shared.providers import happywan, token6688_video as video


def register(apply=False):
    if not apply:
        print(json.dumps({code: {"provider": "alibailian", "capabilities": happywan.capabilities(code),
                                 "pricing": happywan.pricing(code), "sale": happywan.SALE}
                          for code in happywan.MODELS}, ensure_ascii=False, indent=2))
        return
    from django.db import connection, transaction
    from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
    from applications.hidata_backend.hidata_common_backend.src.service.ai_service import AiService
    from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import access_key, route_key, ProviderPolicy

    host = str(connection.settings_dict.get("HOST") or "")
    if host not in {"", "localhost", "127.0.0.1", "::1"} and not host.startswith("/"):
        raise ValueError("此命令仅初始化本地数据库；服务器配置需单独发布")
    with transaction.atomic():
        source = AiModel.objects.select_related("provider").get(code=happywan.SOURCE_CODE, status=1)
        if source.provider.code != video.STABLE_PROVIDER:
            raise ValueError("既有HappyWan模型服务商不匹配")
        provider = AiProvider.objects.get(code="alibailian", status=1)
        registered = []
        for code, spec in happywan.MODELS.items():
            existing = AiModel.objects.filter(code=code).first()
            if existing and (existing.provider_id != provider.pk or existing.model_type != "video"):
                raise ValueError("百炼HappyWan模型编码冲突")
            model, created = AiModel.objects.update_or_create(code=code, defaults={
                "name": spec["name"], "provider": provider, "model_type": "video",
                "input_types": deepcopy(source.input_types), "output_types": deepcopy(source.output_types),
                "default_params": deepcopy(video.STABLE_MODELS[happywan.SOURCE_CODE]["defaults"]),
                "pricing_config": happywan.pricing(code), "status": existing.status if existing else 1,
            })
            registered.append({"code": code, "id": model.pk, "created": created})
            acl = SystemConfig.objects.filter(config_key=access_key(happywan.SOURCE_CODE), status=1).first()
            if acl:
                SystemConfig.objects.get_or_create(config_key=access_key(code), defaults={
                    "config_value": deepcopy(acl.config_value), "status": 1, "is_public": False})
        for family, enabled, primary in [("happywan", ["alibailian", video.STABLE_PROVIDER], "alibailian"),
                                         ("happywan-prime", ["alibailian"], "alibailian")]:
            key = route_key(family)
            row = SystemConfig.objects.filter(config_key=key, status=1).first()
            value = row.config_value if row else None
            if isinstance(value, str):
                value = json.loads(value)
            policy = ProviderPolicy.model_validate(value or {
                "enabled_provider_codes": enabled, "primary_provider_code": primary,
            })
            policy = policy.model_copy(update={"primary_provider_code": "alibailian", "enabled_provider_codes": list(dict.fromkeys(["alibailian", *policy.enabled_provider_codes])), "strategy": "priority"})
            SystemConfig.objects.update_or_create(config_key=key, defaults={
                "config_value": policy.model_dump(mode="json"), "status": 1, "is_public": False})
        transaction.on_commit(AiService.clear_catalog_cache)
    print(json.dumps({"models": registered}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.apply:
        from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
        setup_django()
    register(args.apply)
