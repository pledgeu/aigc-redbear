from __future__ import annotations

from applications.hidata_backend.shared.providers import hispeed
from typing import Any
from applications.hidata_backend.hidata_common_backend.src.utils.model_display import model_display_name

from django.db import transaction
from django.db.models import Q

from applications.hidata_backend.hidata_common_backend.src.model.ai_model import (
    AiModel,
    AiProvider,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_manage_backend.src.service.common_service import (
    AdminCommonService,
)


class AiConfigManageService:
    @staticmethod
    def models():
        models = AiModel.objects.all()
        if hispeed.uses_hispeed_catalog():
            from applications.hidata_backend.hidata_common_backend.src.service.hispeed_catalog_sync import UNAVAILABLE_STATUSES
            models = models.filter(provider__code=hispeed.PROVIDER_CODE, code__startswith=hispeed.PREFIX,
                                   pricing_config__has_key=hispeed.PROVIDER_CODE).exclude(status__in=UNAVAILABLE_STATUSES)
        return models

    @staticmethod
    def providers():
        providers = AiProvider.objects.all()
        return providers.filter(code=hispeed.PROVIDER_CODE) if hispeed.uses_hispeed_catalog() else providers

    @staticmethod
    def invalidate():
        from applications.hidata_backend.hidata_common_backend.src.service.ai_service import AiService
        transaction.on_commit(AiService.clear_catalog_cache)

    @staticmethod
    def serialize_provider(provider: AiProvider) -> dict[str, Any]:
        return {
            "id": provider.id,
            "code": provider.code,
            "name": provider.name,
            "provider_type": provider.provider_type or "",
            "enabled": provider.status == 1,
        }

    @staticmethod
    def list_providers(
        offset: int = 0, limit: int = 20, keyword: str = ""
    ) -> dict[str, Any]:
        qs = AiConfigManageService.providers().order_by("code")
        kw = (keyword or "").strip()
        if kw:
            qs = qs.filter(Q(code__icontains=kw) | Q(name__icontains=kw))
        total = qs.count()
        return {
            "items": [
                AiConfigManageService.serialize_provider(p)
                for p in qs[offset : offset + limit]
            ],
            "total": total,
        }

    @staticmethod
    def save_provider(
        code: str,
        *,
        name: str,
        provider_type: str | None,
        config: dict[str, Any] | None,
    ) -> dict[str, Any]:
        raise BusinessException("服务商由当前部署配置管理", 403)

    @staticmethod
    @transaction.atomic
    def toggle_provider(code: str) -> dict[str, Any]:
        provider = AiConfigManageService.providers().select_for_update().filter(code=code).first()
        if provider is None:
            raise BusinessException("服务商不存在", status_code=404)
        provider.status = 3 if provider.status == 1 else 1
        provider.save()
        AiConfigManageService.invalidate()
        return AiConfigManageService.serialize_provider(provider)

    @staticmethod
    @transaction.atomic
    def delete_provider(code: str) -> None:
        provider = AiConfigManageService.providers().select_for_update().filter(code=code).first()
        if provider is None:
            raise BusinessException("服务商不存在", status_code=404)
        provider.status = 3
        provider.save()
        AiConfigManageService.invalidate()

    # ================= AI 模型 =================

    @staticmethod
    def serialize_model(model: AiModel) -> dict[str, Any]:
        provider = model.provider
        from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import read_access
        access = read_access(model.code).model_dump()
        return {
            **access,
            "id": model.id,
            "code": model.code,
            "name": model.name if hispeed.uses_hispeed_catalog() else model_display_name(model.name),
            "model_type": model.model_type,
            "provider_code": provider.code if provider is not None else "",
            "provider_name": provider.name if provider is not None else "",
            "input_types": list(model.input_types or []),
            "output_types": list(model.output_types or []),
            "default_params": model.default_params or {},
            "pricing_config": {k: v for k, v in (model.pricing_config or {}).items() if k != hispeed.PROVIDER_CODE},
            "enabled": model.status == 1,
            "created_at": AdminCommonService.format_time(model.created_at),
        }

    @staticmethod
    def list_models(
        offset: int = 0, limit: int = 20, keyword: str = ""
    ) -> dict[str, Any]:
        qs = AiConfigManageService.models().select_related("provider").order_by("-id")
        kw = (keyword or "").strip()
        if kw:
            unbranded = kw[3:].strip() if kw.startswith("Hi ") else kw
            qs = qs.filter(Q(code__icontains=kw) | Q(name__icontains=unbranded) | Q(provider__name__icontains=kw) | Q(provider__code__icontains=kw))
        total = qs.count()
        return {
            "items": [
                AiConfigManageService.serialize_model(m)
                for m in qs[offset : offset + limit]
            ],
            "total": total,
        }

    @staticmethod
    def save_model(
        code: str,
        *,
        provider_code: str | None,
        name: str,
        model_type: str,
        input_types: list[str] | None,
        output_types: list[str] | None,
        default_params: dict[str, Any] | None,
        pricing_config: dict[str, Any] | None,
    ) -> dict[str, Any]:
        raise BusinessException("模型由服务商目录同步，请使用单独的定价和权限设置", 403)

    @staticmethod
    @transaction.atomic
    def toggle_model(code: str) -> dict[str, Any]:
        model = AiConfigManageService.models().select_for_update(of=("self",)).filter(code=code).first()
        if model is None:
            raise BusinessException("模型不存在", status_code=404)
        model.status = 3 if model.status == 1 else 1
        model.save()
        AiConfigManageService.invalidate()
        return AiConfigManageService.serialize_model(model)

    @staticmethod
    @transaction.atomic
    def delete_model(code: str) -> None:
        model = AiConfigManageService.models().select_for_update(of=("self",)).filter(code=code).first()
        if model is None:
            raise BusinessException("模型不存在", status_code=404)
        model.status = 3
        model.save()
        AiConfigManageService.invalidate()

    # ================= 内容管理（作用于 UserAsset） =================
    # 内容管理列表仍复用日志接口展示；删除/上·下架通过任务关联到用户作品
    # （UserAsset.visibility / status），仅更新这两列，不动其他表。
