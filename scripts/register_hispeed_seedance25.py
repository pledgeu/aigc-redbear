"""预览或注册 HiSpeed Seedance 2.5。首次注册默认停用，已有配置保持不变。"""

import argparse
import json
from copy import deepcopy

from applications.hidata_backend.shared.providers import dreamkey, hispeed


def _initial_access(model_cls):
    """Copy this site's DreamKey ACL once. An unknown scope starts hidden."""
    source = model_cls.objects.filter(
        code=dreamkey.CODE, provider__code="dreamkey", model_type="video"
    ).first()
    if hasattr(model_cls, "access_control_configured"):
        # The combined site stores access directly on ai_models.
        if source and source.access_control_configured:
            return {key: deepcopy(getattr(source, key)) for key in (
                "is_hidden", "allowed_user_ids", "hidden_user_ids", "access_control_configured"
            )}
        return {"is_hidden": True, "access_control_configured": True}

    from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
    from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import (
        ModelAccess, access_key,
    )

    row = source and SystemConfig.objects.filter(config_key=access_key(source.code), status=1).first()
    access = ModelAccess.model_validate(row.config_value) if row else ModelAccess(is_hidden=True)
    SystemConfig.objects.get_or_create(
        config_key=access_key(hispeed.CODE),
        defaults={"config_value": access.model_dump(), "status": 1, "is_public": False},
    )
    return {}


def register(apply=False, *, enabled=None):
    if hispeed.uses_hispeed_catalog():
        if apply:
            raise ValueError("模型通过 HiSpeed 目录同步，禁止手动注册或启用静态线路")
        print("请在管理后台的模型管理页面同步 HiSpeed 目录。")
        return
    defaults = {
        "name": hispeed.NAME, "model_type": "video",
        "input_types": ["text", "image", "video", "audio"], "output_types": ["video"],
        "default_params": deepcopy(hispeed.DEFAULT_PARAMS), "pricing_config": hispeed.pricing(),
        "status": int(bool(enabled)),
    }
    if not apply:
        print(json.dumps({"code": hispeed.CODE, "provider": "hispeed", **defaults}, ensure_ascii=False, indent=2))
        print("仅预览。首次注册继承本站 DreamKey 的访问范围，未配置时默认隐藏。")
        return

    from django.db import connection, transaction
    from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
    from applications.hidata_backend.hidata_common_backend.src.service.ai_service import AiService

    host = str(connection.settings_dict.get("HOST") or "")
    if host not in {"", "localhost", "127.0.0.1", "::1"} and not host.startswith("/"):
        raise ValueError("仅允许初始化本地数据库")
    with transaction.atomic():
        provider, _ = AiProvider.objects.select_for_update().get_or_create(
            code="hispeed", defaults={"name": "HiSpeed", "provider_type": "api",
                                      "status": 1, "config": {"endpoint": hispeed.ENDPOINT}},
        )
        if enabled and provider.status != 1:
            raise ValueError("HiSpeed 服务商已停用，请先在管理后台确认")
        model = AiModel.objects.select_for_update().filter(code=hispeed.CODE).first()
        if model is None:
            model = AiModel.objects.create(
                code=hispeed.CODE, provider=provider, **defaults, **_initial_access(AiModel)
            )
        elif model.provider_id != provider.pk or model.model_type != "video":
            raise ValueError(f"{hispeed.CODE} 已绑定其他服务商或模型类型，拒绝覆盖")
        elif enabled is not None and model.status != int(enabled):
            model.status = int(enabled)
            model.save(update_fields=["status", "updated_at"])
        transaction.on_commit(AiService.clear_catalog_cache)
    print(hispeed.CODE, "已启用" if model.status == 1 else "已停用")
    print("首次注册时若无 DreamKey 访问配置，模型默认隐藏。请在管理后台确认用户可见性。")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="写入本地数据库")
    status = parser.add_mutually_exclusive_group()
    status.add_argument("--enable", dest="enabled", action="store_true", help="显式启用模型")
    status.add_argument("--disable", dest="enabled", action="store_false", help="显式停用模型")
    parser.set_defaults(enabled=None)
    args = parser.parse_args(argv)
    if args.enabled is not None and not args.apply:
        parser.error("--enable 和 --disable 需要同时指定 --apply")
    if args.apply:
        from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
        setup_django()
    register(args.apply, enabled=args.enabled)


if __name__ == "__main__":
    main()
