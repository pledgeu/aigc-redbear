"""Register the HiSpeed Seedance publication. No inference or deployment."""
import argparse
import json

from applications.hidata_backend.shared.providers import dreamkey as contract


def register(apply=False):
    definition = {"model": contract.CODE, "supplier_model": contract.MODEL_ID, "multiplier": "1.6",
        "input_schema": contract.input_schema(), "file_inputs": contract.file_rules(), "cost": contract.RATES,
        "cost_with_video": contract.VIDEO_RATES}
    if not apply:
        return definition
    from django.db import connection
    host = str(connection.settings_dict.get("HOST") or "")
    if host not in {"", "localhost", "127.0.0.1", "::1"} and not host.startswith("/"):
        raise ValueError("仅允许初始化本地数据库；生产请使用增量发布流程")
    return {**definition, **install_publication()}


def install_publication():
    """Called by fresh standalone database bootstrap or the guarded local CLI."""
    from django.db import transaction
    from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiProvider, AiModel
    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenModelPublication
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
    from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import access_key
    from applications.hidata_backend.hidata_common_backend.src.service.open_publication_contract import validate_input_schema
    from applications.hidata_backend.hidata_common_backend.src.service import open_publication_version_service as versions
    from applications.hidata_backend.hidata_common_backend.src.service.ai_service import AiService
    schema = validate_input_schema(contract.input_schema(), {}, {}, "text_to_video")
    with transaction.atomic():
        provider, _ = AiProvider.objects.get_or_create(code="dreamkey", defaults={"name": "DreamKey", "provider_type": "api", "status": 1})
        model, created = AiModel.objects.get_or_create(code=contract.CODE, defaults={"provider": provider,
            "name": contract.NAME, "model_type": "video", "input_types": ["text", "image", "video", "audio"],
            "output_types": ["video"], "default_params": {}, "pricing_config": contract.pricing(), "status": 1})
        if model.provider_id != provider.pk or model.model_type != "video":
            raise ValueError("模型编码已属于其他供应商")
        if not created and model.pricing_config != contract.pricing():
            raise ValueError("已有模型采用不同定价，请通过版本发布更新，不能覆盖旧配置")
        SystemConfig.objects.get_or_create(config_key=access_key(contract.CODE), defaults={
            "config_value": {"is_hidden": False}, "is_public": False, "status": 1})
        row, created = OpenModelPublication.objects.get_or_create(public_id=contract.CODE, defaults={
            "model": model, "display_name": "Seedance 2.5", "description": "Seedance 2.5 视频生成、纯音频/全模态参考、编辑、延长、Draft、MOV；按实际 Token 结算。",
            "task_type": "text_to_video", "input_schema": schema, "parameters": {}, "defaults": {}, "enabled": True})
        if row.model_id != model.pk or row.input_schema != schema or row.defaults:
            raise ValueError("已有发布合同不同，请显式发布新版本")
        version = versions.record_initial(row, retail_multiplier="1.6")
        if version.snapshot.get("retail_multiplier") != "1.6":
            raise ValueError("已有版本倍率不同，请显式发布新版本")
        transaction.on_commit(AiService.clear_catalog_cache)
    return {"registered": True, "version": row.active_version}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.apply:
        from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
        setup_django()
    print(json.dumps(register(args.apply), ensure_ascii=False, indent=2))
