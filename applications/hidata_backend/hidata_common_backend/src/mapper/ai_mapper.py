from applications.hidata_backend.shared.providers import hispeed
from django.db.models import Q

from applications.hidata_backend.hidata_common_backend.src.model.ai_model import (
    AiModel,
    AiProvider,
)
from applications.hidata_backend.shared.providers.open_image_protocol import PROTOCOL as OPEN_IMAGE_PROTOCOL


class AiMapper:
    """
    AI服务商和模型数据访问层
    """

    # =========================
    # AI服务商
    # =========================

    @staticmethod
    def list_enabled_providers():
        """
        查询所有启用中的AI服务商
        """
        if hispeed.uses_hispeed_catalog():
            return AiProvider.objects.filter(status=1, code=hispeed.PROVIDER_CODE).order_by("id")
        return AiProvider.objects.filter(status=1).exclude(code=OPEN_IMAGE_PROTOCOL).order_by("id")

    # =========================
    # AI模型
    # =========================

    @staticmethod
    def _build_enabled_models_queryset(
        model_type: str | None = None,
        provider_code: str | None = None,
        input_type: str | None = None,
        output_type: str | None = None,
        *,
        include_published_image: bool = False,
    ):
        """
        构建启用模型查询条件

        如果模型没有绑定服务商，可以正常返回；
        如果绑定了服务商，则服务商也必须处于启用状态。
        """
        queryset = (
            AiModel.objects.select_related("provider")
            .filter(status=1)
            .filter(Q(provider__isnull=True) | Q(provider__status=1))
        )
        if hispeed.uses_hispeed_catalog():
            queryset = queryset.filter(provider__code=hispeed.PROVIDER_CODE, code__startswith=hispeed.PREFIX,
                                       pricing_config__has_key=hispeed.PROVIDER_CODE)
        if not include_published_image:
            queryset = queryset.exclude(provider__code__in=(OPEN_IMAGE_PROTOCOL, "open_media_v1"))

        if model_type:
            queryset = queryset.filter(model_type=model_type)

        if provider_code:
            queryset = queryset.filter(provider__code=provider_code)

        if input_type:
            queryset = queryset.filter(input_types__contains=[input_type])

        if output_type:
            queryset = queryset.filter(output_types__contains=[output_type])

        return queryset

    @staticmethod
    def list_enabled_models(
        model_type: str | None = None,
        provider_code: str | None = None,
        input_type: str | None = None,
        output_type: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ):
        """
        分页查询启用中的AI模型
        """
        queryset = AiMapper._build_enabled_models_queryset(
            model_type=model_type,
            provider_code=provider_code,
            input_type=input_type,
            output_type=output_type,
        ).order_by("id")

        return queryset[offset : offset + limit]

    @staticmethod
    def count_enabled_models(
        model_type: str | None = None,
        provider_code: str | None = None,
        input_type: str | None = None,
        output_type: str | None = None,
    ) -> int:
        """
        查询符合条件的启用模型总数
        """
        return AiMapper._build_enabled_models_queryset(
            model_type=model_type,
            provider_code=provider_code,
            input_type=input_type,
            output_type=output_type,
        ).count()

    @staticmethod
    def get_enabled_model_by_code(model_code: str):
        """
        根据模型编码查询启用中的模型
        """
        from applications.hidata_backend.hidata_common_backend.src.utils.open_image_context import published_image_allowed

        return AiMapper._build_enabled_models_queryset(
            include_published_image=published_image_allowed(model_code)
        ).filter(code=model_code).first()
