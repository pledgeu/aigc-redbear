from fastapi import (
    APIRouter,
    Depends,
    Path,
    Query,
)

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_common_backend.src.schema.ai_schema import (
    AiModelPageResponseSchema,
    AiModelResponseSchema,
    AiProviderResponseSchema,
    PublicModelDirectory,
    PublicVideoPrices,
)
from applications.hidata_backend.hidata_common_backend.src.service.ai_service import (
    AiService,
)
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
    get_current_user_id,
)

ai_router = APIRouter(prefix="/api/ai", tags=["hidata_common_backend模块"])


@ai_router.get("/providers", response_model=list[AiProviderResponseSchema])
@django_db_connection
def list_enabled_providers(user_id: int = Depends(get_current_user_id)):
    """
    查询启用中的AI服务商
    """
    return AiService.list_enabled_providers(user_id)


@ai_router.get("/public-models", response_model=PublicModelDirectory)
@django_db_connection
def public_models():
    return AiService.public_model_directory()


@ai_router.get("/video-prices", response_model=PublicVideoPrices)
@django_db_connection
def public_video_prices():
    """Publish only retail rates for visible video models."""
    from applications.shared.redbearhub_video import enabled, public_rows
    from ..service.pricing_service import PricingService

    if not enabled():
        return PublicVideoPrices(items=[], point_value_cny=None)
    visible = {item.code for item in AiService.public_model_directory().items if item.model_type == "video"}
    value = PricingService._load_global_policy().point_value_cny
    return PublicVideoPrices(items=list(public_rows(visible)), point_value_cny=format(value, "f"))


@ai_router.get("/models", response_model=AiModelPageResponseSchema)
@django_db_connection
def list_enabled_models(
    model_type: str | None = Query(default=None, max_length=50, description="模型类型"),
    provider_code: str | None = Query(
        default=None, max_length=50, description="服务商编码"
    ),
    input_type: str | None = Query(default=None, max_length=50, description="输入类型"),
    output_type: str | None = Query(
        default=None, max_length=50, description="输出类型"
    ),
    offset: int = Query(default=0, ge=0, description="分页偏移量"),
    limit: int = Query(default=20, ge=1, le=100, description="每页数量"),
    pricing_module: str = Query(default="canvas", max_length=50),
    user_id: int = Depends(get_current_user_id),
):
    """
    分页查询启用中的AI模型
    """
    return AiService.list_enabled_models(
        user_id=user_id,
        model_type=model_type,
        provider_code=provider_code,
        input_type=input_type,
        output_type=output_type,
        offset=offset,
        limit=limit,
        pricing_module=pricing_module,
    )


@ai_router.get("/models/{model_code}", response_model=AiModelResponseSchema)
@django_db_connection
def get_enabled_model_by_code(
    model_code: str = Path(min_length=1, max_length=100, description="模型编码"),
    user_id: int = Depends(get_current_user_id),
):
    """
    根据模型编码查询启用中的模型详情
    """
    return AiService.get_enabled_model_by_code(user_id=user_id, model_code=model_code)
