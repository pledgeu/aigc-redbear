from __future__ import annotations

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
    def serialize_provider(provider: AiProvider) -> dict[str, Any]:
        return {
            "id": provider.id,
            "code": provider.code,
            "name": provider.name,
            "provider_type": provider.provider_type or "",
            "enabled": int(provider.status or 1) == 1,
        }

    @staticmethod
    def list_providers(
        offset: int = 0, limit: int = 20, keyword: str = ""
    ) -> dict[str, Any]:
        qs = AiProvider.objects.order_by("code")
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
    @transaction.atomic
    def save_provider(
        code: str,
        *,
        name: str,
        provider_type: str | None,
        config: dict[str, Any] | None,
    ) -> dict[str, Any]:
        provider = AiProvider.objects.filter(code=code).first()
        if provider is None:
            provider = AiProvider(code=code)
        provider.name = name
        if provider_type is not None:
            provider.provider_type = provider_type
        if config is not None:
            provider.config = config
        provider.save()
        return AiConfigManageService.serialize_provider(provider)

    @staticmethod
    @transaction.atomic
    def toggle_provider(code: str) -> dict[str, Any]:
        provider = AiProvider.objects.filter(code=code).first()
        if provider is None:
            raise BusinessException("服务商不存在", status_code=404)
        provider.status = 3 if int(provider.status or 1) == 1 else 1
        provider.save()
        return AiConfigManageService.serialize_provider(provider)

    @staticmethod
    @transaction.atomic
    def delete_provider(code: str) -> None:
        provider = AiProvider.objects.filter(code=code).first()
        if provider is None:
            raise BusinessException("服务商不存在", status_code=404)
        provider.status = 3
        provider.save()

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
            "name": model_display_name(model.name),
            "model_type": model.model_type,
            "provider_code": provider.code if provider is not None else "",
            "provider_name": provider.name if provider is not None else "",
            "input_types": list(model.input_types or []),
            "output_types": list(model.output_types or []),
            "default_params": model.default_params or {},
            "pricing_config": model.pricing_config or {},
            "enabled": int(model.status or 1) == 1,
            "created_at": AdminCommonService.format_time(model.created_at),
        }

    @staticmethod
    def list_models(
        offset: int = 0, limit: int = 20, keyword: str = ""
    ) -> dict[str, Any]:
        qs = AiModel.objects.select_related("provider").order_by("-id")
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
    @transaction.atomic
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
        model = AiModel.objects.filter(code=code).first()
        provider = None
        if provider_code:
            provider = AiProvider.objects.filter(code=provider_code).first()
            if provider is None:
                raise BusinessException("服务商不存在", status_code=400)
        if model is None:
            model = AiModel(code=code)
        model.provider = provider
        model.name = model_display_name(name)
        if not model.name or len(model.name) > 100:
            raise BusinessException("模型名称须为 1–100 个字符", status_code=422)
        model.model_type = model_type
        if input_types is not None:
            model.input_types = input_types
        if output_types is not None:
            model.output_types = output_types
        if default_params is not None:
            model.default_params = default_params
        if pricing_config is not None:
            model.pricing_config = pricing_config
        model.save()
        return AiConfigManageService.serialize_model(model)

    @staticmethod
    @transaction.atomic
    def toggle_model(code: str) -> dict[str, Any]:
        model = AiModel.objects.filter(code=code).first()
        if model is None:
            raise BusinessException("模型不存在", status_code=404)
        model.status = 3 if int(model.status or 1) == 1 else 1
        model.save()
        return AiConfigManageService.serialize_model(model)

    @staticmethod
    @transaction.atomic
    def delete_model(code: str) -> None:
        model = AiModel.objects.filter(code=code).first()
        if model is None:
            raise BusinessException("模型不存在", status_code=404)
        model.status = 3
        model.save()

    # ================= 内容管理（作用于 UserAsset） =================
    # 内容管理列表仍复用日志接口展示；删除/上·下架通过任务关联到用户作品
    # （UserAsset.visibility / status），仅更新这两列，不动其他表。
