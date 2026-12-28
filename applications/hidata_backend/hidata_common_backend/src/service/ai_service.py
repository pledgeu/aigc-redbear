from applications.hidata_backend.shared.providers import hispeed
import hashlib
import json
from collections.abc import Callable
from typing import Any, TypeVar

from pydantic import (
    TypeAdapter,
    ValidationError,
)

from applications.hidata_backend.hidata_common_backend.src.config.model_capabilities import (
    get_model_capabilities,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.ai_mapper import (
    AiMapper,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.users_mapper import (
    UserMapper,
)
from applications.hidata_backend.hidata_common_backend.src.model.ai_model import (
    AiModel,
    AiProvider,
)
from applications.hidata_backend.hidata_common_backend.src.schema.ai_schema import (
    AiModelPageResponseSchema,
    AiModelResponseSchema,
    AiProviderResponseSchema,
    PublicModelDirectory,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_common_backend.src.utils.redis_util import (
    RedisUtilError,
    redis_util,
)

CacheValueType = TypeVar("CacheValueType")


class AiService:
    """
    AI服务商和模型业务层
    """

    # AI模型目录属于高频读取、低频修改数据。
    # 缓存时间设置为5分钟。
    CACHE_TTL_SECONDS = 300

    # 缓存Key版本。
    #
    # 当响应结构或缓存结构发生变化时，
    # 只需要修改版本号，
    # 无需等待旧缓存全部过期。
    CACHE_VERSION = "v7"

    CACHE_NAMESPACE = "cache:ai_catalog"

    _PROVIDER_LIST_ADAPTER = TypeAdapter(list[AiProviderResponseSchema])

    @staticmethod
    def _validate_active_user(user_id: int):
        """
        校验当前用户是否存在且状态正常。

        用户状态不使用公共缓存，
        保证用户被禁用或删除后立即生效。
        """
        user = UserMapper.get_user_by_id(user_id)

        if not user:
            raise BusinessException(message="用户不存在", status_code=404)

        if user.status == 2:
            raise BusinessException(message="账号已被禁用", status_code=403)

        if user.status == 3:
            raise BusinessException(message="用户不存在", status_code=404)

        if user.status != 1:
            raise BusinessException(message="账号状态异常", status_code=403)

        return user

    @staticmethod
    def _build_provider_response(provider: AiProvider) -> AiProviderResponseSchema:
        """
        组装AI服务商公开响应。
        """
        return AiProviderResponseSchema(
            id=provider.id,
            code=provider.code,
            name=provider.name,
            provider_type=(provider.provider_type),
        )

    @staticmethod
    def _build_model_response(model: AiModel) -> AiModelResponseSchema:
        """
        组装AI模型公开响应。

        仅返回普通用户使用模型所需的公开字段，
        不返回平台内部定价配置。
        """
        provider_response = None

        from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import (
            FAMILY_NAMES, model_family, read_provider_policy, family_routes, route_model,
        )
        family, mode = model_family(model.code)
        policy = read_provider_policy(family) if family else None
        if policy:
            ordered = [policy.primary_provider_code] + [p for p in policy.enabled_provider_codes if p != policy.primary_provider_code]
            for provider in ordered:
                selected = route_model(family_routes(family), provider, mode)
                if selected and selected.code == model.code:
                    model = selected
                    break

        if model.provider:
            provider_response = AiService._build_provider_response(model.provider)

        metadata = (getattr(model, "pricing_config", None) or {}).get(hispeed.PROVIDER_CODE)
        capability_code = "xiaojuzi-seedance-2-5-full" if family == "seedance2.5" else model.code
        from applications.hidata_backend.hidata_common_backend.src.utils.model_display import model_display_name
        return AiModelResponseSchema(
            id=model.id,
            code=model.code,
            name=model.name if metadata else model_display_name(model.name if family == "seedance2.5" else FAMILY_NAMES.get(family, model.name)),
            model_type=model.model_type,
            input_types=model.input_types,
            output_types=model.output_types,
            default_params=model.default_params,
            capabilities=(hispeed.catalog_capabilities(metadata, model.model_type) if metadata
                          else get_model_capabilities(capability_code, model.provider.code if model.provider else None)),
            provider=provider_response,
        )

    @staticmethod
    def _build_provider_list_cache_key() -> str:
        """
        构建启用服务商列表缓存Key。
        """
        return (
            f"{AiService.CACHE_NAMESPACE}:providers:enabled:{AiService.CACHE_VERSION}"
        )

    @staticmethod
    def _build_model_list_cache_key(
        model_type: str | None,
        provider_code: str | None,
        input_type: str | None,
        output_type: str | None,
        offset: int,
        limit: int,
    ) -> str:
        """
        根据模型查询条件构建稳定缓存Key。

        查询参数经过JSON规范化和SHA256摘要，
        避免特殊字符进入Redis Key。
        """
        cache_context = {
            "model_type": model_type,
            "provider_code": provider_code,
            "input_type": input_type,
            "output_type": output_type,
            "offset": offset,
            "limit": limit,
        }

        serialized_context = json.dumps(
            cache_context, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )

        context_digest = hashlib.sha256(serialized_context.encode("utf-8")).hexdigest()

        return (
            f"{AiService.CACHE_NAMESPACE}:"
            f"models:enabled:list:"
            f"{AiService.CACHE_VERSION}:"
            f"{context_digest}"
        )

    @staticmethod
    def _build_model_detail_cache_key(model_code: str) -> str:
        """
        根据模型编码构建详情缓存Key。
        """
        code_digest = hashlib.sha256(model_code.encode("utf-8")).hexdigest()

        return (
            f"{AiService.CACHE_NAMESPACE}:"
            f"models:enabled:detail:"
            f"{AiService.CACHE_VERSION}:"
            f"{code_digest}"
        )

    @staticmethod
    def _delete_invalid_cache(cache_key: str):
        """
        删除结构已经失效或损坏的缓存。

        删除失败时允许查询继续回源数据库。
        """
        try:
            redis_util.delete(cache_key)

        except RedisUtilError:
            pass

    @staticmethod
    def _read_cache(
        cache_key: str,
        validator: Callable[
            [Any],
            CacheValueType,
        ],
    ) -> CacheValueType | None:
        """
        读取并校验缓存。

        Redis不可用时允许公共目录查询
        降级到数据库。

        缓存结构校验失败时删除异常缓存，
        再回源数据库。
        """
        try:
            cached_data = redis_util.get_json(cache_key)

        except RedisUtilError:
            return None

        if cached_data is None:
            return None

        try:
            return validator(cached_data)

        except (
            ValidationError,
            TypeError,
            ValueError,
        ):
            AiService._delete_invalid_cache(cache_key)

            return None

    @staticmethod
    def _write_cache(cache_key: str, value: Any):
        """
        写入公共目录缓存。

        写入Redis失败时不影响正常数据库响应。
        """
        try:
            redis_util.set_json(
                key=cache_key, value=value, ttl_seconds=(AiService.CACHE_TTL_SECONDS)
            )

        except RedisUtilError:
            pass

    @staticmethod
    def clear_catalog_cache() -> int:
        """
        清理AI服务商和模型目录缓存。

        后续管理后台执行以下操作后调用：
        - 新增模型；
        - 修改模型；
        - 启用或禁用模型；
        - 修改服务商；
        - 启用或禁用服务商；
        - 修改模型公开参数或价格配置。

        管理操作中的缓存失效不能静默忽略，
        因此该方法保留Redis异常。
        """
        return redis_util.delete_by_pattern(f"{AiService.CACHE_NAMESPACE}:*")

    @staticmethod
    def list_enabled_providers(user_id: int) -> list[AiProviderResponseSchema]:
        """
        查询启用中的AI服务商。
        """
        # 1. 用户状态必须实时校验。
        AiService._validate_active_user(user_id)

        # 2. 构建缓存Key。
        cache_key = AiService._build_provider_list_cache_key()

        # 3. 优先读取缓存。
        cached_response = AiService._read_cache(
            cache_key=cache_key,
            validator=(AiService._PROVIDER_LIST_ADAPTER.validate_python),
        )

        if cached_response is not None:
            return cached_response

        # 4. 缓存未命中时查询数据库。
        providers = AiMapper.list_enabled_providers()

        # 5. 组装公开响应。
        response = [
            AiService._build_provider_response(provider) for provider in providers
        ]

        # 6. 写入缓存。
        AiService._write_cache(
            cache_key=cache_key,
            value=[item.model_dump(mode="json") for item in response],
        )

        return response

    @staticmethod
    def public_model_directory() -> PublicModelDirectory:
        """Public names only. Do not share account-specific eligibility or pricing."""
        from .model_access_service import catalog_excluded_codes

        excluded = catalog_excluded_codes(None)
        public = (AiMapper._build_enabled_models_queryset(provider_code="redbearhub")
                  .exclude(code__in=excluded)
                  .order_by("id")
                  .values("code", "name", "model_type"))
        return PublicModelDirectory(items=list(public))

    @staticmethod
    def list_enabled_models(
        user_id: int,
        model_type: str | None = None,
        provider_code: str | None = None,
        input_type: str | None = None,
        output_type: str | None = None,
        offset: int = 0,
        limit: int = 20,
        pricing_module: str = "canvas",
    ) -> AiModelPageResponseSchema:
        """
        分页查询启用中的AI模型。
        """
        # 1. 用户状态必须实时校验。
        AiService._validate_active_user(user_id)

        # 2. 校验分页参数。
        if offset < 0:
            raise BusinessException(message="offset不能小于0", status_code=400)

        if limit < 1 or limit > 100:
            raise BusinessException(message="limit必须在1到100之间", status_code=400)

        from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import catalog_excluded_codes
        excluded = catalog_excluded_codes(user_id)
        from applications.hidata_backend.shared.providers import nano_banana_3
        if pricing_module != "canvas":
            excluded = set(excluded) | set(nano_banana_3.CODES)
        if excluded:
            queryset = AiMapper._build_enabled_models_queryset(model_type, provider_code, input_type, output_type).exclude(code__in=excluded).order_by("id")
            return AiModelPageResponseSchema(items=[AiService._build_model_response(model) for model in queryset[offset:offset+limit]], total=queryset.count(), offset=offset, limit=limit)

        # 3. 构建包含所有查询条件的缓存Key。
        cache_key = AiService._build_model_list_cache_key(
            model_type=model_type,
            provider_code=provider_code,
            input_type=input_type,
            output_type=output_type,
            offset=offset,
            limit=limit,
        )

        # 4. 优先读取缓存。
        cached_response = AiService._read_cache(
            cache_key=cache_key, validator=(AiModelPageResponseSchema.model_validate)
        )

        if cached_response is not None:
            return cached_response

        # 5. 缓存未命中时查询数据库。
        models = AiMapper.list_enabled_models(
            model_type=model_type,
            provider_code=provider_code,
            input_type=input_type,
            output_type=output_type,
            offset=offset,
            limit=limit,
        )

        total = AiMapper.count_enabled_models(
            model_type=model_type,
            provider_code=provider_code,
            input_type=input_type,
            output_type=output_type,
        )

        # 6. 组装分页响应。
        items = [AiService._build_model_response(model) for model in models]

        response = AiModelPageResponseSchema(
            items=items, total=total, offset=offset, limit=limit
        )

        # 7. 写入缓存。
        AiService._write_cache(
            cache_key=cache_key, value=response.model_dump(mode="json")
        )

        return response

    @staticmethod
    def get_enabled_model_by_code(
        user_id: int, model_code: str
    ) -> AiModelResponseSchema:
        """
        根据模型编码查询启用中的模型详情。
        """
        # 1. 用户状态必须实时校验。
        AiService._validate_active_user(user_id)

        # 2. 校验并清理模型编码。
        model_code = model_code.strip()

        if not model_code:
            raise BusinessException(message="模型编码不能为空", status_code=400)

        from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import read_access, is_allowed
        if not is_allowed(read_access(model_code), user_id):
            raise BusinessException("模型不可用", status_code=403)

        # 3. 构建缓存Key。
        cache_key = AiService._build_model_detail_cache_key(model_code)

        # 4. 优先读取缓存。
        cached_response = AiService._read_cache(
            cache_key=cache_key, validator=(AiModelResponseSchema.model_validate)
        )

        if cached_response is not None:
            return cached_response

        # 5. 缓存未命中时查询数据库。
        model = AiMapper.get_enabled_model_by_code(model_code)

        if not model:
            raise BusinessException(message="模型不存在或已禁用", status_code=404)

        # 6. 组装公开响应。
        response = AiService._build_model_response(model)

        # 7. 写入缓存。
        AiService._write_cache(
            cache_key=cache_key, value=response.model_dump(mode="json")
        )

        return response
