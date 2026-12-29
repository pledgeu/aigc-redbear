from applications.hidata_backend.hidata_common_backend.src.utils.provider_failure_diagnostics import apiyi_terminal_failure, submission_failure_reason, route_failure_evidence, prior_failure_summary
from applications.hidata_backend.hidata_common_backend.src.service.generation_entitlement_service import (
    build_generation_quota_response, validate_generation_entitlement,
)
import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from .open_local_storage import remove_file as remove_stored_file
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

from django.db import (
    IntegrityError,
    close_old_connections,
    connections,
    transaction,
)
from django.utils import timezone
from loguru import logger

from applications.hidata_backend.shared.providers import dreamkey, hispeed
from ..utils.dreamkey_errors import IMAGE_RATIO_NOTICE, invalid_reference_ratio
from applications.hidata_backend.hidata_common_backend.src.service.open_platform_timing import (
    TIMING_KEY,
    record_task_stage,
)

from applications.hidata_backend.hidata_common_backend.src.config.aiend_client import (
    AiendClientError,
    aiend_client,
)
from ..config.provider_timeout import job_completion_timeout, job_poll_delay
from applications.hidata_backend.hidata_common_backend.src.config.celery_client import (
    CeleryClientError,
    celery_client,
)
from applications.hidata_backend.hidata_common_backend.src.config.model_capabilities import (
    get_model_capabilities,
)
from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.ark_portrait_asset_mapper import (
    ArkPortraitAssetMapper,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.billing_mapper import (
    BillingMapper,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.files_mapper import (
    FileMapper,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.generation_mapper import (
    GenerationMapper,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.users_mapper import (
    UserMapper,
)
from applications.hidata_backend.hidata_common_backend.src.model.ark_assets_model import (
    ArkPortraitAsset,
)
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    PointTransaction,
    UserSubscription,
)
from applications.hidata_backend.hidata_common_backend.src.model.files_model import (
    File,
)
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
    GenerateTask,
    GenerateTaskOutput,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
    User,
)
from applications.hidata_backend.hidata_common_backend.src.schema.generation_schema import (
    GenerateTaskCreateSchema,
    GenerateTaskDetailResponseSchema,
    GenerateTaskInputFileSchema,
    GenerateTaskListItemSchema,
    GenerateTaskOutputResponseSchema,
    GenerateTaskPageResponseSchema,
    GenerateTaskQuoteResponseSchema,
    GenerationQuotaResponseSchema,
)
from applications.hidata_backend.hidata_common_backend.src.service.assets_service import (
    AssetService,
)
from applications.hidata_backend.hidata_common_backend.src.service.files_service import (
    FileService,
)
from applications.hidata_backend.hidata_common_backend.src.service.generation_output_policy import (
    extract_video_duration,
    normalize_uploaded_file_size,
    resolve_uploaded_mime_type,
    safe_output_suffix,
    sanitize_output_metadata,
)
from applications.hidata_backend.hidata_common_backend.src.service.generation_policy import (
    ARK_PORTRAIT_ASSET_MODEL_CODES,
    ARK_PORTRAIT_ASSET_PROVIDER_BY_MODEL_CODE,
    GENERATION_FILE_TYPE_EXTENSIONS,
    GENERATION_MIME_TYPES,
    GENERATION_PROTECTED_PARAM_KEYS,
    GENERATION_ROLE_FILE_TYPES,
    GENERATION_TASK_RULES,
    GENERATION_TEXT_IMAGE_MODEL_CODES,
    GENERATION_TASK_STATUSES,
)
from applications.hidata_backend.hidata_common_backend.src.service.generation_provider_payload import (
    build_generation_provider_payload,
)
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import (
    PricingService,
)
from applications.hidata_backend.hidata_common_backend.src.service.provider_job_lifecycle import (
    ProviderExecutionLost,
    ProviderSubmissionUnknown,
    advance_provider_job,
    advance_synchronous_result,
    provider_family,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_common_backend.src.utils.generation_error import (
    normalize_generation_error,
)
from applications.hidata_backend.hidata_common_backend.src.utils.generation_quote import (
    GenerationQuoteReceipt,
    create_generation_quote_token,
    verify_generation_quote_token,
)
from applications.hidata_backend.hidata_common_backend.src.utils.oss_util import (
    oss_util,
)
from applications.hidata_backend.hidata_common_backend.src.utils.redis_util import (
    RedisUtilError,
    redis_util,
)


@dataclass(frozen=True)
class _PreparedGenerationRequest:
    """Validated request data owned by one in-process submission, never an API input."""

    user_id: int
    request_hash: str
    values: tuple[Any, dict[str, Any], list[dict[str, Any]], Any]


class GenerateService:
    """
    AIGC生成任务业务层
    """

    # 创建任务的Redis分布式锁有效期。
    #
    # 该锁只保护任务校验、报价、创建和积分冻结，
    # 不覆盖后续AI生成过程。
    IDEMPOTENCY_LOCK_TTL_SECONDS = 30

    # Eleven waits (60, 120, 240, 480, then 7 x 900 seconds) give storage
    # at least two hours to recover before a paid result needs manual review.
    DELIVERY_FAILURE_LIMIT = 12

    # Celery任务达到硬超时后，按配置额外等待再允许重新领取。
    @staticmethod
    def _execution_stale_before():
        # Keep the former 300s grace when an existing deployment has not yet
        # configured the new optional setting. Pending dispatch uses its own grace.
        configured = settings.GENERATION_EXECUTION_RECOVERY_GRACE_SECONDS
        grace = 300 if configured is None else int(configured)
        if not 1 <= grace <= 3600:
            raise RuntimeError("生成执行恢复宽限时间必须在1到3600秒之间")
        return timezone.now() - timedelta(
            seconds=int(settings.CELERY_TASK_TIME_LIMIT) + grace
        )

    IDEMPOTENCY_LOCK_NAMESPACE = "idempotency:generation:create"

    TASK_RULES = {
        "text_to_text": {
            "model_type": "text",
            "output_type": "text",
            "required_input_type": "text",
            "allowed_file_types": {"image"},
            "allowed_roles": {"reference_image"},
            "min_files": 0,
            "max_files": 4,
        },
        "text_to_image": {
            "model_type": "image",
            "output_type": "image",
            "required_input_type": "text",
            "allowed_file_types": set(),
            "allowed_roles": set(),
            "min_files": 0,
            "max_files": 0,
        },
        "image_to_image": {
            "model_type": "image",
            "output_type": "image",
            "required_input_type": "image",
            "allowed_file_types": {
                "image",
            },
            "allowed_roles": {
                "reference_image",
            },
            "min_files": 1,
            "max_files": 16,
        },
        "text_to_video": {
            "model_type": "video",
            "output_type": "video",
            "required_input_type": "text",
            "allowed_file_types": set(),
            "allowed_roles": set(),
            "min_files": 0,
            "max_files": 0,
        },
        "image_to_video": {
            "model_type": "video",
            "output_type": "video",
            "required_input_type": "image",
            "allowed_file_types": {
                "image",
            },
            "allowed_roles": {
                "reference_image",
                "first_frame",
                "last_frame",
            },
            "min_files": 1,
            "max_files": 16,
        },
        "video_to_video": {
            "model_type": "video",
            "output_type": "video",
            "required_input_type": "video",
            "allowed_file_types": {
                "image",
                "video",
            },
            "allowed_roles": {
                "reference_image",
                "input_video",
                "reference_video",
            },
            "min_files": 1,
            "max_files": 16,
        },
        "text_to_audio": {
            "model_type": "audio",
            "output_type": "audio",
            "required_input_type": "text",
            "allowed_file_types": {
                "audio",
            },
            "allowed_roles": {
                "reference_audio",
            },
            "min_files": 0,
            "max_files": 1,
        },
    }

    ROLE_FILE_TYPES = {
        "reference_image": "image",
        "first_frame": "image",
        "last_frame": "image",
        "input_video": "video",
        "reference_video": "video",
        "reference_audio": "audio",
    }

    TASK_STATUSES = {
        "pending",
        "processing",
        "success",
        "failed",
        "cancelled",
    }

    PROTECTED_PARAM_KEYS = {
        "model",
        "prompt",
        "negative_prompt",
        "text",
        "images",
        "videos",
        "audios",
        "audio",
        "reference_audio",
        "provider_name",
    }

    MODEL_METADATA_PARAM_KEYS = {
        "capabilities",
        "parameters",
        "ratios",
        "resolutions",
        "sizes",
        "durations",
        "qualities",
        "formats",
        "output_formats",
        "sample_rates",
        "bit_rates",
        "speakers",
        "max_reference_images",
        "speaker_type",
    }

    MIME_TYPES = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
        ".mp4": "video/mp4",
        ".webm": "video/webm",
        ".mov": "video/quicktime",
        ".mp3": "audio/mpeg",
        ".wav": "audio/wav",
        ".ogg": "audio/ogg",
        ".m4a": "audio/mp4",
        ".pcm": "application/octet-stream",
        ".opus": "audio/opus",
        ".aac": "audio/aac",
        ".flac": "audio/flac",
    }

    FILE_TYPE_EXTENSIONS = {
        "image": {
            ".png",
            ".jpg",
            ".jpeg",
            ".webp",
            ".gif",
        },
        "video": {
            ".mp4",
            ".webm",
            ".mov",
        },
        "audio": {
            ".mp3",
            ".wav",
            ".ogg",
            ".m4a",
            ".pcm",
            ".opus",
            ".aac",
            ".flac",
        },
    }

    # 生成能力与供应商转发策略集中维护，避免控制器、报价和执行链路各自漂移。
    TASK_RULES = GENERATION_TASK_RULES
    ROLE_FILE_TYPES = GENERATION_ROLE_FILE_TYPES
    TASK_STATUSES = GENERATION_TASK_STATUSES
    PROTECTED_PARAM_KEYS = GENERATION_PROTECTED_PARAM_KEYS
    MIME_TYPES = GENERATION_MIME_TYPES
    FILE_TYPE_EXTENSIONS = GENERATION_FILE_TYPE_EXTENSIONS

    @staticmethod
    def _validate_active_user(user_id: int):
        """
        校验当前用户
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
    def _validate_model_and_task(model, task_type: str) -> dict[str, Any]:
        """
        校验模型是否支持当前任务类型
        """
        rule = GenerateService.TASK_RULES.get(task_type)

        if not rule:
            raise BusinessException(
                message=(f"暂不支持任务类型：{task_type}"), status_code=400
            )

        if not model.provider:
            raise BusinessException(message="模型未配置服务商", status_code=400)

        if model.model_type != rule["model_type"]:
            raise BusinessException(message="模型类型与任务类型不匹配", status_code=400)

        model_input_types = set(model.input_types or [])

        model_output_types = set(model.output_types or [])

        if rule["required_input_type"] not in model_input_types:
            raise BusinessException(message="模型不支持当前输入类型", status_code=400)

        if rule["output_type"] not in model_output_types:
            raise BusinessException(message="模型不支持当前输出类型", status_code=400)

        if hispeed.uses_hispeed_catalog():
            from .hispeed_gateway import file_rule
            metadata = (model.pricing_config or {}).get(hispeed.PROVIDER_CODE)
            if not metadata or not hispeed.is_allowed(model.provider.code, model.code):
                raise BusinessException("模型未在当前目录中启用", 422)
            return file_rule(metadata, rule)

        # Audio-only references retain the existing task and tariff. Never
        # mutate the shared text_to_video rule used by other providers.
        model_code = getattr(model, "code", "")
        if model_code in {dreamkey.CODE, hispeed.CODE} and task_type == "text_to_video":
            rule = {
                **rule,
                "max_files": get_model_capabilities(model_code)["max_reference_audios"],
                "allowed_file_types": {"audio"},
                "allowed_roles": {"reference_audio"},
            }

        from ..utils.open_image_context import publication_runtime
        runtime = publication_runtime(model_code)
        if runtime:
            files = runtime.catalog["file_inputs"]
            rule = {**rule, "min_files": files["min_files"], "max_files": files["max_files"],
                    "allowed_file_types": {r["type"] for r in files["roles"]},
                    "allowed_roles": {r["role"] for r in files["roles"]},
                    "role_types": {r["role"]: r["type"] for r in files["roles"]}}
        return rule

    @staticmethod
    def _sanitize_runtime_params(
        params: dict[str, Any] | None,
        *, preserve_null_fields=frozenset(),
    ) -> dict[str, Any]:
        """
        从模型默认参数或客户端参数中移除能力描述字段。

        capabilities、speakers、resolutions等字段用于描述模型能力，
        供前端渲染参数控件使用，不属于供应商生成请求参数。
        """
        if not isinstance(params, dict):
            return {}

        excluded_keys = (
            GenerateService.MODEL_METADATA_PARAM_KEYS
            | GenerateService.PROTECTED_PARAM_KEYS
        )

        return {
            key: value
            for key, value in params.items()
            if key not in excluded_keys and (value is not None or key in preserve_null_fields)
        }

    @staticmethod
    def _validate_params(params: dict[str, Any]):
        """
        防止用户通过params覆盖系统字段
        """
        protected_keys = GenerateService.PROTECTED_PARAM_KEYS & set(params.keys())

        if protected_keys:
            field_names = ", ".join(sorted(protected_keys))

            raise BusinessException(
                message=(f"params不能包含系统字段：{field_names}"), status_code=400
            )

    @staticmethod
    def _validate_input_role_combinations(
        task_type: str, input_files: list[GenerateTaskInputFileSchema]
    ) -> None:
        """
        校验平台级输入素材角色组合。

        Provider和具体模型更严格的限制
        继续由AIEND负责。
        """
        role_counts: dict[str, int] = {}

        for input_file in input_files:
            role_counts[input_file.role] = role_counts.get(input_file.role, 0) + 1

        for role in (
            "first_frame",
            "last_frame",
            "input_video",
        ):
            if role_counts.get(role, 0) > 1:
                raise BusinessException(
                    message=(f"{role}最多只能传入一个"), status_code=400
                )

        if role_counts.get("last_frame", 0) and role_counts.get("first_frame", 0) != 1:
            raise BusinessException(
                message=("传入last_frame时必须同时传入first_frame"), status_code=400
            )

        if task_type == "video_to_video":
            video_count = role_counts.get("input_video", 0) + role_counts.get(
                "reference_video", 0
            )

            if video_count < 1:
                raise BusinessException(
                    message=("video_to_video任务至少需要一个视频输入"), status_code=400
                )

    @staticmethod
    def _validate_model_capabilities(
        model,
        task_type: str,
        input_files: list[GenerateTaskInputFileSchema],
    ) -> None:
        """按照线上模型能力目录校验生成模式和参考素材数量。"""
        from ..utils.open_image_context import publication_runtime
        model_code = getattr(model, "code", "")
        if publication_runtime(model_code):
            return  # The published supplier contract is validated before this call.
        if task_type == "text_to_text" and input_files:
            if model.code not in GENERATION_TEXT_IMAGE_MODEL_CODES:
                raise BusinessException("当前文本模型尚未适配图片理解输入", 422)
        capabilities = get_model_capabilities(
            getattr(model, "capability_model_code", model_code)
        )
        if not capabilities:
            return

        supported_modes = set(capabilities.get("modes") or [])
        role_counts: dict[str, int] = {}
        for input_file in input_files:
            role_counts[input_file.role] = role_counts.get(input_file.role, 0) + 1

        image_count = sum(
            role_counts.get(role, 0)
            for role in ("reference_image", "first_frame", "last_frame")
        )
        video_count = sum(
            role_counts.get(role, 0) for role in ("input_video", "reference_video")
        )
        audio_count = role_counts.get("reference_audio", 0)

        unsupported_video_message = capabilities.get("unsupported_video_reference_message")
        if video_count and capabilities.get("max_reference_videos") == 0 and unsupported_video_message:
            raise BusinessException(message=unsupported_video_message, status_code=400)

        required_mode = {
            "text_to_text": "text_to_text",
            "text_to_image": "text_to_image",
            "image_to_image": "image_edit",
            "text_to_video": "text_to_video",
            "video_to_video": (
                "video_extend" if supported_modes == {"video_extend"} else
                "video_edit" if "video_edit" in supported_modes else "video_to_video"
            ),
            "text_to_audio": "text_to_audio",
        }.get(task_type)
        if task_type == "image_to_video":
            has_frame_roles = bool(
                role_counts.get("first_frame", 0) or role_counts.get("last_frame", 0)
            )
            required_mode = (
                "image_to_video"
                if has_frame_roles or "reference_to_video" not in supported_modes
                else "reference_to_video"
            )

            if "first_last" in supported_modes and role_counts.get("last_frame"):
                required_mode = "first_last"

        if model_code == hispeed.CODE and role_counts.get("first_frame") and role_counts.get("reference_image"):
            raise BusinessException("首尾帧不能与其他参考素材混用", 400)
        if model_code in {dreamkey.CODE, hispeed.CODE} and (audio_count or video_count):
            if role_counts.get("first_frame") or role_counts.get("last_frame"):
                raise BusinessException("首尾帧不能与参考视频或参考音频混用", 400)
            # Video files are omni references, not a native video-edit job.
            required_mode = "reference_to_video"

        if required_mode and required_mode not in supported_modes:
            raise BusinessException(
                message=(
                    f"模型{model.name or model.code}不支持当前生成模式：{required_mode}"
                ),
                status_code=400,
            )

        limits = (
            (image_count, "max_reference_images", "张参考图片"),
            (video_count, "max_reference_videos", "个参考视频"),
            (audio_count, "max_reference_audios", "个参考音频"),
        )
        for count, capability_name, label in limits:
            maximum = capabilities.get(capability_name)
            if isinstance(maximum, int) and count > maximum:
                raise BusinessException(
                    message=f"模型{model.name or model.code}最多支持{maximum}{label}",
                    status_code=400,
                )

        maximum_materials = capabilities.get("max_reference_materials")
        material_count = image_count + video_count + audio_count
        if isinstance(maximum_materials, int) and material_count > maximum_materials:
            raise BusinessException(
                message=(
                    f"模型{model.name or model.code}单次最多支持"
                    f"{maximum_materials}个参考素材"
                ),
                status_code=400,
            )

        if supported_modes == {"image_to_video"} and (
            image_count != 1 or role_counts.get("first_frame", 0) != 1
        ):
            raise BusinessException(
                message=f"模型{model.name or model.code}必须传入且只能传入一张首帧图片",
                status_code=400,
            )
        if supported_modes == {"reference_to_video"} and (
            image_count < 1 or role_counts.get("reference_image", 0) != image_count
        ):
            raise BusinessException(
                message=f"模型{model.name or model.code}只支持普通参考图片",
                status_code=400,
            )
        if supported_modes == {"video_edit"} and (
            video_count != 1 or role_counts.get("reference_image", 0) != image_count
        ):
            raise BusinessException(
                message=(
                    f"模型{model.name or model.code}需要一个待编辑视频，"
                    "附加图片必须为普通参考图"
                ),
                status_code=400,
            )

    @staticmethod
    def _validate_input_files(
        user_id: int,
        input_files: list[GenerateTaskInputFileSchema],
        rule: dict[str, Any],
        model,
        task_type: str,
    ) -> list[tuple[GenerateTaskInputFileSchema, File | ArkPortraitAsset]]:
        """
        校验任务输入文件及其业务角色。

        返回值保持请求数组顺序，
        防止参考素材顺序发生变化。
        """
        file_count = len(input_files)

        if file_count < rule["min_files"]:
            raise BusinessException(
                message=(f"当前任务至少需要{rule['min_files']}个输入文件"),
                status_code=400,
            )

        if file_count > rule["max_files"]:
            raise BusinessException(
                message=(f"当前任务最多允许{rule['max_files']}个输入文件"),
                status_code=400,
            )

        if hispeed.uses_hispeed_catalog():
            if any(item.ark_portrait_asset_id is not None for item in input_files):
                raise BusinessException("当前模型仅支持已上传的素材", 422)
            if task_type in {"image_to_image", "image_to_video", "video_to_video"} and not any(
                rule["role_types"].get(item.role) == rule["required_input_type"] for item in input_files
            ):
                raise BusinessException("缺少当前生成模式所需的参考素材", 422)
        else:
            GenerateService._validate_input_role_combinations(task_type=task_type, input_files=input_files)
            GenerateService._validate_model_capabilities(model=model, task_type=task_type, input_files=input_files)

        if not input_files:
            return []

        allowed_roles = rule["allowed_roles"]

        for input_file in input_files:
            if input_file.role not in allowed_roles:
                raise BusinessException(
                    message=(f"当前任务不支持文件角色：{input_file.role}"),
                    status_code=400,
                )

        file_ids = [
            input_file.file_id
            for input_file in input_files
            if input_file.file_id is not None
        ]
        portrait_asset_ids = [
            input_file.ark_portrait_asset_id
            for input_file in input_files
            if input_file.ark_portrait_asset_id is not None
        ]

        file_records = (
            FileService.validate_input_files(
                user_id=user_id,
                file_ids=file_ids,
                allowed_file_types=(rule["allowed_file_types"]),
            )
            if file_ids
            else []
        )

        portrait_assets: list[ArkPortraitAsset] = []
        if portrait_asset_ids:
            if task_type not in {"image_to_video", "video_to_video"}:
                raise BusinessException(
                    message="方舟人像素材仅支持视频生成任务",
                    status_code=400,
                )

            if model.code not in ARK_PORTRAIT_ASSET_MODEL_CODES:
                raise BusinessException(
                    message="当前模型不支持方舟人像素材",
                    status_code=400,
                )

            portrait_assets = ArkPortraitAssetMapper.get_user_active_assets(
                user_id=user_id,
                record_ids=portrait_asset_ids,
                provider_code=ARK_PORTRAIT_ASSET_PROVIDER_BY_MODEL_CODE[model.code],
            )
            if len(portrait_assets) != len(portrait_asset_ids):
                raise BusinessException(
                    message=(
                        "人像素材不存在、无权访问或尚未可用，或与当前模型平台不匹配"
                    ),
                    status_code=400,
                )

        model_input_types = set(model.input_types or [])
        file_record_map = {file_record.id: file_record for file_record in file_records}
        portrait_asset_map = {
            portrait_asset.id: portrait_asset for portrait_asset in portrait_assets
        }
        input_pairs: list[
            tuple[GenerateTaskInputFileSchema, File | ArkPortraitAsset]
        ] = []

        for input_file in input_files:
            if input_file.ark_portrait_asset_id is not None:
                portrait_asset = portrait_asset_map[input_file.ark_portrait_asset_id]
                if not str(portrait_asset.asset_id or "").strip():
                    raise BusinessException(
                        message="人像素材不存在、无权访问或尚未可用",
                        status_code=400,
                    )
                input_pairs.append((input_file, portrait_asset))
                continue

            file_record = file_record_map[input_file.file_id]
            expected_file_type = rule.get("role_types", {}).get(input_file.role) or GenerateService.ROLE_FILE_TYPES.get(input_file.role)

            if expected_file_type is None:
                raise BusinessException(
                    message=(f"输入文件角色尚未配置：{input_file.role}"),
                    status_code=500,
                )

            if file_record.file_type != expected_file_type:
                raise BusinessException(
                    message=(
                        f"文件{file_record.id}的类型"
                        f"{file_record.file_type}"
                        "与角色"
                        f"{input_file.role}"
                        "不匹配"
                    ),
                    status_code=400,
                )

            if file_record.file_type not in model_input_types:
                raise BusinessException(
                    message=(f"模型不支持输入文件类型：{file_record.file_type}"),
                    status_code=400,
                )

            from ..utils.open_image_context import publication_runtime
            runtime = publication_runtime(model.code)
            if runtime:
                limit = next((r["max_bytes"] for r in runtime.catalog["file_inputs"]["roles"]
                              if r["role"] == input_file.role), None)
                if limit is not None and file_record.file_size > limit:
                    raise BusinessException("素材超过此模型允许的文件大小", 413)

            if (model.code in {dreamkey.CODE, hispeed.CODE} and input_file.role == "reference_image"
                    and invalid_reference_ratio(getattr(file_record, "metadata", None))):
                raise BusinessException(IMAGE_RATIO_NOTICE, 400)
            input_pairs.append(
                (
                    input_file,
                    file_record,
                )
            )

        return input_pairs

    @staticmethod
    def _build_input_file_snapshots(
        input_pairs: list[
            tuple[
                GenerateTaskInputFileSchema,
                File | ArkPortraitAsset,
            ]
        ],
    ) -> list[dict[str, Any]]:
        """
        构建任务输入文件快照。

        同时保存文件角色和请求顺序，
        后台任务不再依赖原始请求对象。
        """
        snapshots: list[dict[str, Any]] = []

        for input_file, source_record in input_pairs:
            if input_file.ark_portrait_asset_id is not None:
                source_file = source_record.source_file
                snapshots.append(
                    {
                        "id": source_record.source_file_id,
                        "ark_portrait_asset_id": source_record.id,
                        "role": input_file.role,
                        "file_type": "image",
                        "mime_type": source_file.mime_type,
                        "file_ext": source_file.file_ext,
                        "file_size": source_file.file_size,
                        "duration": None,
                        "public_url": f"asset://{source_record.asset_id}",
                    }
                )
                continue

            from ..utils.open_image_context import uses_published_media_inputs
            source = (source_record.metadata or {}).get("source")
            private_input = (
                source == "open_platform" or uses_published_media_inputs()
                or (source != "showcase_remix" and FileService.private_oss(source_record))
            )
            if FileService.private_oss(source_record) and not FileService.tenant_oss_key(source_record):
                raise BusinessException("输入素材存储记录无效", 422)
            public_url = source_record.public_url
            from . import open_local_storage
            app_local = open_local_storage.is_local(source_record) and (source_record.metadata or {}).get("app_local")
            if app_local:
                public_url = open_local_storage.provider_url(source_record)
                private_input = True
            elif private_input:
                if not source_record.storage_path.startswith(f"hidata_ai/users/{source_record.user_id}/"):
                    raise BusinessException("输入素材存储记录无效", 422)
                from ..utils.open_image_context import publication_runtime
                from .open_runtime_service import input_access
                public_url = input_access(source_record, publication_runtime())
            elif source == "showcase_remix":
                from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import (
                    ShowcaseStorage,
                )

                public_url = ShowcaseStorage.build_access_url(
                    source_record.storage_path
                )

            duration = (source_record.metadata or {}).get("duration")
            if app_local and source_record.file_type == "video" and duration in (None, -1, 0):
                duration = open_local_storage.video_duration(source_record)
            snapshots.append(
                {
                    "id": source_record.id,
                    "role": input_file.role,
                    "file_type": source_record.file_type,
                    "mime_type": source_record.mime_type,
                    "file_ext": source_record.file_ext,
                    "file_size": source_record.file_size,
                    "duration": duration,
                    "public_url": public_url,
                    **({"private_open_object_key": source_record.storage_path} if private_input else {}),
                    **({"app_local": True} if app_local else {}),
                    **({"hispeed_local": True} if (source_record.metadata or {}).get("hispeed_local") else {}),
                    **(
                        {"private_showcase_remix": True}
                        if (source_record.metadata or {}).get("source")
                        == "showcase_remix"
                        else {}
                    ),
                }
            )

        return snapshots

    @staticmethod
    def _generate_task_id() -> str:
        """
        生成任务编号
        """
        return f"GT{uuid.uuid4().hex.upper()}"

    @staticmethod
    def _generate_point_transaction_no() -> str:
        """
        生成积分流水编号
        """
        return f"PT{uuid.uuid4().hex.upper()}"

    @staticmethod
    def _validate_point_amount(value: int, label: str) -> int:
        # bool and fractional numbers must never reach a BigInteger ledger.
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise RuntimeError(f"{label}必须是非负整数")
        return value

    @staticmethod
    def _validate_task_cost(task: GenerateTask, cost_transaction):
        """Bind a reservation to this task before touching the shared frozen total."""
        if cost_transaction is None:
            raise RuntimeError("任务冻结积分流水不存在")
        if cost_transaction.change_amount != -task.quoted_point:
            raise RuntimeError("任务冻结积分流水金额与报价不一致")
        metadata = cost_transaction.metadata or {}
        if not isinstance(metadata, dict):
            raise RuntimeError("任务冻结积分流水状态不正确")
        if metadata.get("quoted_point", task.quoted_point) != task.quoted_point:
            raise RuntimeError("任务冻结积分流水快照与报价不一致")
        state = metadata.get("status", "frozen")
        if state not in {"frozen", "settled", "refunded"}:
            raise RuntimeError("任务冻结积分流水状态不正确")
        return state

    @staticmethod
    def _freeze_points(task: GenerateTask):
        """
        扣除可用积分并增加冻结积分

        必须在transaction.atomic()内调用。
        """
        GenerateService._validate_point_amount(task.quoted_point, "任务报价积分")
        if task.quoted_point == 0:
            return

        point_account = BillingMapper.get_point_account_for_update(task.user_id)

        if not point_account:
            raise BusinessException(message="用户积分账户不存在", status_code=404)

        existing_transaction = BillingMapper.get_related_point_transaction(
            user_id=task.user_id,
            transaction_type="task_cost",
            related_type="generate_task",
            related_id=task.id,
        )

        if existing_transaction:
            if GenerateService._validate_task_cost(task, existing_transaction) != "frozen":
                raise RuntimeError("已结算或退款的任务不能再次冻结积分")
            return

        if point_account.balance < task.quoted_point:
            raise BusinessException(message="积分余额不足", status_code=402)

        point_account.balance -= task.quoted_point

        point_account.frozen_balance += task.quoted_point

        BillingMapper.update_point_account(point_account)

        BillingMapper.create_point_transaction(
            PointTransaction(
                user_id=task.user_id,
                transaction_no=(GenerateService._generate_point_transaction_no()),
                transaction_type="task_cost",
                change_amount=-task.quoted_point,
                balance_after=(point_account.balance),
                related_type="generate_task",
                related_id=task.id,
                description="生成任务积分冻结",
                metadata={
                    "task_id": task.task_id,
                    "status": "frozen",
                    "quoted_point": (task.quoted_point),
                },
            )
        )

    @staticmethod
    def _settle_points(task: GenerateTask, calculated_point: int) -> int:
        """
        结算任务积分并返回最终实际收取积分

        必须在transaction.atomic()内调用。
        """
        GenerateService._validate_point_amount(calculated_point, "任务结算积分")
        quoted_point = GenerateService._validate_point_amount(task.quoted_point, "任务报价积分")

        policy_data = (task.pricing_snapshot or {}).get("policy", {})

        configured_overage_policy = policy_data.get(
            "settlement_overage_policy", "cap_at_quote"
        )

        if configured_overage_policy not in {
            "cap_at_quote",
            "charge_balance_if_available",
        }:
            raise RuntimeError("任务超额结算策略不正确")

        # 报价和实际费用都是0时无需操作账户。
        if quoted_point == 0 and calculated_point == 0:
            return 0

        # 按报价封顶且未冻结积分时，
        # 平台承担全部超出费用。
        if quoted_point == 0:
            return 0

        point_account = BillingMapper.get_point_account_for_update(task.user_id)

        if not point_account:
            raise RuntimeError("用户积分账户不存在")

        cost_transaction = BillingMapper.get_related_point_transaction(
            user_id=task.user_id,
            transaction_type="task_cost",
            related_type="generate_task",
            related_id=task.id,
        )
        state = GenerateService._validate_task_cost(task, cost_transaction)
        refund_transaction = BillingMapper.get_related_point_transaction(
            user_id=task.user_id,
            transaction_type="task_refund",
            related_type="generate_task",
            related_id=task.id,
        )
        if state == "refunded" or refund_transaction is not None:
            raise RuntimeError("已退款的任务不能结算积分")
        if state == "settled":
            charged_point = GenerateService._validate_point_amount(
                cost_transaction.metadata.get("charged_point"), "已结算任务积分"
            )
            if charged_point > quoted_point:
                raise RuntimeError("已结算任务积分超过报价")
            return charged_point

        if point_account.frozen_balance < quoted_point:
            raise RuntimeError("用户冻结积分不足")

        charged_point = min(calculated_point, quoted_point)

        # 用户确认并提交的是任务报价，因此结算金额不得高于报价。
        # 旧快照中的charge_balance_if_available只保留兼容读取，
        # 不再触发超出页面报价的余额补扣。
        # adjustment_point只可能为非负数，表示退还报价差额。
        adjustment_point = quoted_point - charged_point

        point_account.frozen_balance -= quoted_point

        point_account.balance += adjustment_point

        if point_account.balance < 0:
            raise RuntimeError("用户积分余额不能小于0")

        BillingMapper.update_point_account(point_account)

        if adjustment_point != 0:
            BillingMapper.create_point_transaction(
                PointTransaction(
                    user_id=task.user_id,
                    transaction_no=(GenerateService._generate_point_transaction_no()),
                    transaction_type=("task_adjustment"),
                    change_amount=(adjustment_point),
                    balance_after=(point_account.balance),
                    related_type=("generate_task"),
                    related_id=task.id,
                    description=(
                        "生成任务结算退回差额"
                        if adjustment_point > 0
                        else "生成任务结算补扣差额"
                    ),
                    metadata={
                        "task_id": task.task_id,
                        "status": "settled",
                        "quoted_point": (quoted_point),
                        "calculated_point": (calculated_point),
                        "charged_point": (charged_point),
                    },
                )
            )

        if cost_transaction:
            metadata = dict(cost_transaction.metadata or {})

            metadata.update(
                {
                    "status": "settled",
                    "quoted_point": (quoted_point),
                    "calculated_point": (calculated_point),
                    "charged_point": (charged_point),
                    "adjustment_point": (adjustment_point),
                    "overage_policy": "cap_at_quote",
                    "configured_overage_policy": (configured_overage_policy),
                    "applied_overage_policy": "cap_at_quote",
                }
            )

            cost_transaction.metadata = metadata

            cost_transaction.save(
                update_fields=[
                    "metadata",
                ]
            )

        return charged_point

    @staticmethod
    def _refund_points(task: GenerateTask, description: str):
        """
        任务失败或取消后退回积分

        必须在transaction.atomic()内调用。
        """
        GenerateService._validate_point_amount(task.quoted_point, "任务报价积分")
        if task.quoted_point == 0:
            return

        point_account = BillingMapper.get_point_account_for_update(task.user_id)

        if not point_account:
            raise RuntimeError("用户积分账户不存在")

        cost_transaction = BillingMapper.get_related_point_transaction(
            user_id=task.user_id,
            transaction_type="task_cost",
            related_type="generate_task",
            related_id=task.id,
        )
        state = GenerateService._validate_task_cost(task, cost_transaction)
        if state == "settled":
            raise RuntimeError("已结算的任务不能退还冻结积分")

        existing_refund = BillingMapper.get_related_point_transaction(
            user_id=task.user_id,
            transaction_type="task_refund",
            related_type="generate_task",
            related_id=task.id,
        )

        if existing_refund:
            if state != "refunded" or existing_refund.change_amount != task.quoted_point:
                raise RuntimeError("任务退款流水与冻结流水不一致")
            return
        if state == "refunded":
            raise RuntimeError("任务退款流水不存在")

        if point_account.frozen_balance < task.quoted_point:
            raise RuntimeError("用户冻结积分不足，无法退款")

        point_account.frozen_balance -= task.quoted_point

        point_account.balance += task.quoted_point

        BillingMapper.update_point_account(point_account)

        BillingMapper.create_point_transaction(
            PointTransaction(
                user_id=task.user_id,
                transaction_no=(GenerateService._generate_point_transaction_no()),
                transaction_type="task_refund",
                change_amount=task.quoted_point,
                balance_after=(point_account.balance),
                related_type="generate_task",
                related_id=task.id,
                description=description,
                metadata={
                    "task_id": task.task_id,
                    "status": "refunded",
                    "quoted_point": (task.quoted_point),
                },
            )
        )

        if cost_transaction:
            metadata = dict(cost_transaction.metadata or {})

            metadata["status"] = "refunded"

            cost_transaction.metadata = metadata

            cost_transaction.save(
                update_fields=[
                    "metadata",
                ]
            )

    @staticmethod
    def _build_output_response(
        output: GenerateTaskOutput,
    ) -> GenerateTaskOutputResponseSchema:
        """
        组装任务输出响应
        """
        public_url = None

        if output.file:
            public_url = FileService.response_url(output.file)

        return GenerateTaskOutputResponseSchema(
            id=output.id,
            output_type=output.output_type,
            file_id=output.file_id,
            public_url=public_url,
            content=output.content,
            metadata=output.metadata or {},
            sort_order=output.sort_order,
            created_at=output.created_at,
        )

    @staticmethod
    def _build_task_list_item(task: GenerateTask) -> GenerateTaskListItemSchema:
        """
        组装任务列表项
        """
        model_code = None
        model_name = None

        if task.model:
            model_code = task.model.code
            model_name = task.model.name

        return GenerateTaskListItemSchema(
            id=task.id,
            task_id=task.task_id,
            model_id=task.model_id,
            model_code=model_code,
            model_name=model_name,
            task_type=task.task_type,
            status=task.status,
            progress=task.progress,
            title=task.title,
            prompt=task.prompt,
            quoted_point=task.quoted_point,
            cost_point=task.cost_point,
            error_message=task.error_message,
            submitted_at=task.submitted_at,
            finished_at=task.finished_at,
            created_at=task.created_at,
        )

    @staticmethod
    def _build_task_detail(task: GenerateTask) -> GenerateTaskDetailResponseSchema:
        """
        组装任务详情响应
        """
        model_code = None
        model_name = None

        if task.model:
            model_code = task.model.code
            model_name = task.model.name

        outputs = []

        # 任务成功前不向前端暴露部分生成结果
        if task.status == "success":
            output_records = GenerationMapper.list_task_outputs(
                task_pk=task.id, user_id=task.user_id
            )

            outputs = [
                GenerateService._build_output_response(output)
                for output in output_records
            ]

        inputs = task.input_files or []
        if settings.ALIYUN_OSS_PRIVATE:
            # Do not send an expired quote signature or an internal storage key
            # to the browser, including for tasks created before private storage.
            inputs = [dict(item) for item in inputs]
            for item in inputs:
                item.pop("private_open_object_key", None)
                if item.get("id") and not item.get("ark_portrait_asset_id") and "public_url" in item:
                    item["public_url"] = f"/api/upload/content/{item['id']}"
        return GenerateTaskDetailResponseSchema(
            id=task.id,
            task_id=task.task_id,
            model_id=task.model_id,
            model_code=model_code,
            model_name=model_name,
            task_type=task.task_type,
            status=task.status,
            progress=task.progress,
            title=task.title,
            prompt=task.prompt,
            negative_prompt=task.negative_prompt,
            params=task.params or {},
            input_files=inputs,
            result_summary=(task.result_summary or {}),
            reconciliation_manual_required=(
                task.status in {"pending", "processing"}
                and ((task.result_summary or {}).get("_provider_job") or {}).get("reconciliation_manual_required") is True
            ),
            quoted_point=task.quoted_point,
            cost_point=task.cost_point,
            error_code=task.error_code,
            error_message=task.error_message,
            submitted_at=task.submitted_at,
            started_at=task.started_at,
            finished_at=task.finished_at,
            created_at=task.created_at,
            updated_at=task.updated_at,
            outputs=outputs,
        )

    @staticmethod
    def _build_create_request_hash(request: GenerateTaskCreateSchema) -> str:
        """
        构建生成任务请求的稳定SHA-256摘要。

        Pydantic请求先转换成JSON兼容数据，
        再按照字段名排序序列化，
        避免字典字段顺序影响摘要。
        """
        request_data = request.model_dump(mode="json")

        serialized_request = json.dumps(
            request_data, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )

        return hashlib.sha256(serialized_request.encode("utf-8")).hexdigest()

    @staticmethod
    def _build_idempotency_lock_key(user_id: int, idempotency_key: str) -> str:
        """
        构建任务创建幂等锁Key。
        """
        key_digest = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()

        return f"{GenerateService.IDEMPOTENCY_LOCK_NAMESPACE}:{user_id}:{key_digest}"

    @staticmethod
    def _get_idempotent_task_response(
        user_id: int, idempotency_key: str, request_hash: str
    ) -> GenerateTaskDetailResponseSchema | None:
        """
        查询并校验已经存在的幂等任务。

        相同幂等键和相同请求返回原任务；
        相同幂等键但请求内容不同返回409。
        """
        existing_task = GenerationMapper.get_user_task_by_idempotency_key(
            user_id=user_id, idempotency_key=(idempotency_key)
        )

        if not existing_task:
            return None

        if existing_task.request_hash != request_hash:
            raise BusinessException(
                message=("当前Idempotency-Key已被其他请求使用"), status_code=409
            )

        return GenerateService._build_task_detail(existing_task)

    @staticmethod
    def _build_generation_quota_response(user_id: int, subscription: UserSubscription | None = None) -> GenerationQuotaResponseSchema:
        return build_generation_quota_response(user_id=user_id, subscription=subscription)

    @staticmethod
    def _validate_generation_entitlement(user_id: int) -> dict[str, Any]:
        # Preserve production's pay-as-you-go access; task creation still locks
        # and checks the point account before reserving the quoted charge.
        return validate_generation_entitlement(user_id)

    @staticmethod
    def _prepare_generation_request(user_id: int, request: GenerateTaskCreateSchema):
        """
        校验生成请求并计算预估价格。

        报价接口与正式任务创建共同使用该方法，
        防止两条业务链路出现模型、参数、文件或价格规则差异。
        """
        from .hispeed_gateway import check_generation_access
        check_generation_access(user_id)
        from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import (
            select_generation_model,
        )

        if request.model_code in {"grok-video", "ws-grok-video", "grok-video-1-5", "ws-grok-video-1-5",
                                   "grok-image-2-0", "ws-grok-image-2-0"}:
            model = select_generation_model(user_id, request.model_code, task_type=getattr(request, "task_type", None),
                                            generation_mode=(getattr(request, "params", {}) or {}).get("generation_mode"),
                                            input_roles=[item.role for item in getattr(request, "input_files", [])])
        else:
            model = select_generation_model(user_id, request.model_code)

        if not model:
            raise BusinessException(message="模型不存在或已禁用", status_code=404)

        if getattr(getattr(model, "provider", None), "code", None) in {"openai_images_v1", "open_media_v1"}:
            from applications.hidata_backend.hidata_common_backend.src.utils.open_image_context import published_image_allowed

            if not published_image_allowed(model.code):
                raise BusinessException("此模型仅能通过开放平台调用", status_code=404)

        rule = GenerateService._validate_model_and_task(
            model=model, task_type=request.task_type
        )

        GenerateService._validate_params(request.params)

        prompt_maximum = 20000 if hispeed.uses_hispeed_catalog() else get_model_capabilities(
            getattr(model, "capability_model_code", model.code)
        ).get("prompt_max_length")
        if isinstance(prompt_maximum, int) and len(request.prompt or "") > prompt_maximum:
            raise BusinessException(
                message=f"模型{model.name or model.code}提示词最多支持{prompt_maximum}字，请精简后重试",
                status_code=400,
            )

        input_file_pairs = GenerateService._validate_input_files(
            user_id=user_id,
            input_files=request.input_files,
            rule=rule,
            model=model,
            task_type=request.task_type,
        )

        input_file_snapshots = GenerateService._build_input_file_snapshots(
            input_file_pairs
        )

        effective_params = GenerateService._sanitize_runtime_params(
            model.default_params,
        )

        from ..utils.open_image_context import published_parameter_fields
        effective_params.update(
            GenerateService._sanitize_runtime_params(
                request.params,
                preserve_null_fields=published_parameter_fields(model.code),
            )
        )

        from applications.hidata_backend.hidata_common_backend.src.service.media_tool_preflight import (
            validate_media_tool_inputs,
        )

        from applications.hidata_backend.hidata_common_backend.src.service.wavespeed_grok_preflight import (
            validate_wavespeed_grok_request,
        )

        if model.code == "ws-grok-video-edit":
            # WaveSpeed edits at most the first 8s. Use trusted source metadata
            # for the quote; user-selected generation duration is irrelevant.
            from math import ceil, isfinite
            source_seconds = next((f.get("duration") for f in input_file_snapshots
                                   if f.get("role") in {"input_video", "reference_video"}), None)
            try:
                seconds = float(source_seconds)
            except (ValueError, TypeError):
                seconds = 0
            effective_params["duration"] = min(8, max(1, ceil(seconds))) if isfinite(seconds) and seconds > 0 else 8
        validate_wavespeed_grok_request(model.code, effective_params, input_file_snapshots)

        validate_media_tool_inputs(
            model.code, request.task_type, effective_params, input_file_snapshots
        )
        from applications.hidata_backend.hidata_common_backend.src.service.tencent_image_history import (
            prepare_history_quote,
        )

        prepare_history_quote(user_id, model, effective_params, input_file_snapshots)

        if hispeed.uses_hispeed_catalog() and request.negative_prompt:
            fields = model.pricing_config[hispeed.PROVIDER_CODE]["parameters"]
            if "supplier_negative_prompt" not in fields:
                raise BusinessException("当前模型不支持反向提示词", 422)
            effective_params["supplier_negative_prompt"] = request.negative_prompt
        pricing_quote = PricingService.calculate_quote(
            user_id=user_id,
            model_code=getattr(model, "pricing_model_code", model.code),
            model_type=model.model_type,
            pricing_config=(model.pricing_config or {}),
            params=effective_params,
            input_files=input_file_snapshots,
            prompt=request.prompt,
            **({"explicit_params": tuple(request.params)} if hispeed.uses_hispeed_catalog() else {}),
        )

        return (
            model,
            effective_params,
            input_file_snapshots,
            pricing_quote,
        )

    @staticmethod
    def quote_task(
        user_id: int, request: GenerateTaskCreateSchema
    ) -> GenerateTaskQuoteResponseSchema:
        """
        计算生成任务预计消耗积分。

        该方法只执行用户、模型、参数、输入文件和定价校验，
        不创建任务、不冻结积分；实时原价模型会查询供应商报价。
        """
        quote, _prepared = GenerateService._quote_prepared_request(user_id, request)
        return quote

    @staticmethod
    def _quote_prepared_request(
        user_id: int, request: GenerateTaskCreateSchema
    ) -> tuple[GenerateTaskQuoteResponseSchema, _PreparedGenerationRequest]:
        """Return a fresh quote and its validated inputs for this request only."""
        GenerateService._validate_active_user(user_id)

        request_hash = GenerateService._build_create_request_hash(request)

        values = GenerateService._prepare_generation_request(
            user_id=user_id, request=request
        )
        model, _effective_params, _input_file_snapshots, pricing_quote = values

        quote_token, quote_receipt = create_generation_quote_token(
            user_id=user_id,
            request_hash=request_hash,
            quoted_point=pricing_quote.point,
        )

        quote = GenerateTaskQuoteResponseSchema(
            model_code=model.code,
            task_type=request.task_type,
            quoted_point=pricing_quote.point,
            quote_token=quote_token,
            expires_at=quote_receipt.expires_at,
        )
        return quote, _PreparedGenerationRequest(user_id, request_hash, values)

    @staticmethod
    def _lock_pricing_quote(
        pricing_quote: Any, quote_receipt: GenerationQuoteReceipt
    ) -> tuple[dict[str, Any], int]:
        """把创建时重新校验的定价快照绑定到用户已确认的报价。"""
        pricing_snapshot = dict(pricing_quote.pricing_snapshot or {})
        if pricing_snapshot.get(hispeed.REQUEST_KEY) and pricing_quote.point > quote_receipt.quoted_point:
            raise BusinessException("模型价格已变化，请重新确认报价", 409)
        pricing_snapshot["locked_quote"] = {
            "request_hash": quote_receipt.request_hash,
            "quoted_point": quote_receipt.quoted_point,
            "recalculated_point_at_create": pricing_quote.point,
            "issued_at": quote_receipt.issued_at.isoformat(),
            "expires_at": quote_receipt.expires_at.isoformat(),
        }
        return pricing_snapshot, quote_receipt.quoted_point

    @staticmethod
    def get_generation_quota(user_id: int) -> GenerationQuotaResponseSchema:
        GenerateService._validate_active_user(user_id)
        return build_generation_quota_response(user_id=user_id)

    @staticmethod
    def create_task(
        user_id: int,
        request: GenerateTaskCreateSchema,
        idempotency_key: str,
        quote_token: str,
        expected_quote: int | None = None,
    ) -> GenerateTaskDetailResponseSchema:
        """
        幂等创建生成任务。

        Redis负责降低并发竞争；
        数据库唯一约束负责最终一致性。
        """
        return GenerateService._create_task(
            user_id=user_id, request=request, idempotency_key=idempotency_key,
            quote_token=quote_token, expected_quote=expected_quote, dispatch_new=True,
        )

    @staticmethod
    def _create_task(
        user_id: int,
        request: GenerateTaskCreateSchema,
        idempotency_key: str,
        quote_token: str,
        expected_quote: int | None = None,
        *,
        prepared_request: _PreparedGenerationRequest | None = None,
        dispatch_new: bool = False,
    ) -> GenerateTaskDetailResponseSchema:
        """Shared idempotent creation; prepared input is private to the caller's transaction."""
        from .hispeed_gateway import check_generation_access
        check_generation_access(user_id)
        # 无论是否属于幂等重放，
        # 都必须实时校验用户状态。
        user = GenerateService._validate_active_user(user_id)

        request_hash = GenerateService._build_create_request_hash(request)

        # 第一次快速查询。
        existing_response = GenerateService._get_idempotent_task_response(
            user_id=user_id,
            idempotency_key=(idempotency_key),
            request_hash=request_hash,
        )

        if existing_response is not None:
            return existing_response

        from applications.hidata_backend.hidata_common_backend.src.service.storage_quota_service import (
            ensure_storage_available,
        )

        # Fail before provider work and point charging when the account is full.
        # Final output sizes are checked again when the files reserve their bytes.
        ensure_storage_available(user_id, 0)

        quote_receipt = verify_generation_quote_token(
            token=quote_token,
            user_id=user_id,
            request_hash=request_hash,
        )

        lock_key = GenerateService._build_idempotency_lock_key(
            user_id=user_id, idempotency_key=(idempotency_key)
        )

        lock_token: str | None = None
        redis_available = True

        try:
            try:
                lock_token = redis_util.acquire_lock(
                    key=lock_key,
                    ttl_seconds=(GenerateService.IDEMPOTENCY_LOCK_TTL_SECONDS),
                )

            except RedisUtilError:
                # Redis不可用时继续执行，
                # 由数据库唯一约束负责最终兜底。
                redis_available = False

            if redis_available and lock_token is None:
                # 可能第一个请求已经完成数据库写入，
                # 因此获取锁失败后再查一次。
                existing_response = GenerateService._get_idempotent_task_response(
                    user_id=user_id,
                    idempotency_key=(idempotency_key),
                    request_hash=request_hash,
                )

                if existing_response is not None:
                    return existing_response

                raise BusinessException(
                    message=("相同的生成请求正在处理中，请稍后使用相同幂等键重试"),
                    status_code=409,
                )

            # 获取锁后再次查询，
            # 防止前一个请求刚好已经创建成功。
            existing_response = GenerateService._get_idempotent_task_response(
                user_id=user_id,
                idempotency_key=(idempotency_key),
                request_hash=request_hash,
            )

            if existing_response is not None:
                return existing_response

            try:
                # Recover an accepted task before comparing a newly issued quote.
                if expected_quote is not None and quote_receipt.quoted_point != expected_quote:
                    raise BusinessException("价格已更新，请重新确认积分报价", status_code=409)
                task = GenerateService._create_new_task(
                    user=user,
                    request=request,
                    idempotency_key=(idempotency_key),
                    request_hash=request_hash,
                    quote_receipt=quote_receipt,
                    prepared_request=prepared_request,
                )

            except IntegrityError:
                # Redis故障或锁超时的极端并发下，
                # 数据库唯一约束可能阻止第二次创建。
                #
                # 当前事务已经退出并回滚，
                # 此时重新查询第一次创建的任务。
                existing_response = GenerateService._get_idempotent_task_response(
                    user_id=user_id,
                    idempotency_key=(idempotency_key),
                    request_hash=request_hash,
                )

                if existing_response is not None:
                    return existing_response

                # 如果不是幂等唯一约束导致的异常，
                # 保留原始数据库异常。
                raise

        finally:
            if lock_token:
                try:
                    redis_util.release_lock(key=lock_key, token=lock_token)

                except RedisUtilError:
                    # 锁本身带有TTL，
                    # Redis释放失败不会永久死锁。
                    pass

        # Only the creator reaches here. Replays return the persisted receipt
        # above, including while a prior publication is awaiting recovery.
        if dispatch_new:
            transaction.on_commit(lambda: GenerateService.dispatch_task(task_pk=task.id))
        return task

    @staticmethod
    def dispatch_task(
        task_pk: int, *, retry_before: datetime | None = None, stale_before: datetime | None = None,
    ) -> str | None:
        now = timezone.now()
        if not GenerationMapper.claim_dispatch(
            task_pk, now=now, retry_before=retry_before, stale_before=stale_before,
        ):
            return None

        try:
            celery_task_id = celery_client.publish_generation_task(task_pk=task_pk)
        except CeleryClientError as exc:
            GenerationMapper.mark_dispatch_failure(
                task_pk=task_pk, error_message=str(exc), claimed_at=now,
            )
            raise BusinessException(
                message="生成任务已保存，队列暂不可用，系统会自动重试。请使用原幂等键查询任务。",
                status_code=503,
            ) from exc

        # A late broker reply cannot overwrite a newer publication's outcome.
        GenerationMapper.mark_dispatch_success(
            task_pk=task_pk, celery_task_id=celery_task_id, claimed_at=now,
        )
        return celery_task_id

    @staticmethod
    def recover_dispatch_tasks() -> dict[str, int]:
        from .generation_dispatch_recovery import recover_dispatch_tasks

        return recover_dispatch_tasks(
            stale_before=GenerateService._execution_stale_before(),
            dispatch=GenerateService.dispatch_task,
        )

    @staticmethod
    def _create_new_task(
        user: User,
        request: GenerateTaskCreateSchema,
        idempotency_key: str,
        request_hash: str,
        quote_receipt: GenerationQuoteReceipt,
        prepared_request: _PreparedGenerationRequest | None = None,
    ) -> GenerateTaskDetailResponseSchema:
        """
        校验并创建新的生成任务。

        这里只创建pending任务并冻结积分，
        不在当前HTTP请求中执行AI生成。
        """
        if prepared_request is None:
            values = GenerateService._prepare_generation_request(user_id=user.id, request=request)
        else:
            if prepared_request.user_id != user.id or prepared_request.request_hash != request_hash:
                raise RuntimeError("已校验的生成参数与当前用户或请求不一致")
            values = prepared_request.values
        model, effective_params, input_file_snapshots, pricing_quote = values

        pricing_snapshot, locked_quoted_point = GenerateService._lock_pricing_quote(
            pricing_quote=pricing_quote,
            quote_receipt=quote_receipt,
        )

        # Keep short-lived quote credentials out of persistent task snapshots.
        if settings.ALIYUN_OSS_PRIVATE or (hispeed.REDBEARHUB and hispeed.REQUEST_KEY in pricing_snapshot):
            input_file_snapshots = [
                {**item, "public_url": None}
                if item.get("private_open_object_key") or item.get("private_showcase_remix") else item
                for item in input_file_snapshots
            ]
        task = GenerateTask(
            task_id=(GenerateService._generate_task_id()),
            idempotency_key=(idempotency_key),
            request_hash=request_hash,
            user=user,
            model=model,
            task_type=request.task_type,
            status="pending",
            progress=0,
            title=request.title,
            prompt=request.prompt,
            negative_prompt=(request.negative_prompt),
            params=effective_params,
            input_files=(input_file_snapshots),
            result_summary={"_provider_job": {"route": {
                "model_code": model.code,
                "provider_code": model.provider.code,
                "attempted_providers": [model.provider.code],
            }}},
            pricing_snapshot=(pricing_snapshot),
            quoted_point=locked_quoted_point,
            cost_point=0,
        )

        from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import select_initial_execution_model
        execution_model = select_initial_execution_model(
            user.id, model,
            lambda candidate: GenerateService._route_preserves_request(task, candidate),
        )
        task.result_summary["_provider_job"]["route"] = {
            "model_code": execution_model.code,
            "provider_code": execution_model.provider.code,
            "attempted_providers": [execution_model.provider.code],
        }

        with transaction.atomic():
            point_account = BillingMapper.get_point_account_for_update(user.id)

            if not point_account:
                raise BusinessException(message="用户积分账户不存在", status_code=404)

            entitlement_snapshot = GenerateService._validate_generation_entitlement(
                user.id
            )

            pricing_snapshot["entitlement"] = entitlement_snapshot

            task.pricing_snapshot = pricing_snapshot

            task = GenerationMapper.create_task(task)

            GenerateService._freeze_points(task)

        return GenerateService._build_task_detail(task)

    @staticmethod
    def _route_preserves_request(task, candidate):
        from applications.hidata_backend.hidata_common_backend.src.service.model_route_compatibility import route_preserves_request
        return route_preserves_request(task, candidate, GenerateService._build_aiend_payload)

    @staticmethod
    def _with_fresh_input_urls(task: GenerateTask):
        """Sign only server-resolved input keys for this execution. Keep the stored task unchanged."""
        if any(item.get("private_showcase_remix") or item.get("private_open_object_key") for item in (task.input_files or [])):
            from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import (
                ShowcaseStorage,
            )

            task = SimpleNamespace(**{**vars(task), "model": getattr(task, "model", None)})
            task.input_files = [dict(item) for item in task.input_files]
            for item in task.input_files:
                if key := item.get("private_open_object_key"):
                    if not key.startswith(f"hidata_ai/users/{task.user_id}/"):
                        raise BusinessException("输入素材无权访问", 422)
                    if item.get("app_local"):
                        from .open_local_storage import provider_url
                        record = FileMapper.get_user_file_by_id(task.user_id, item["id"])
                        if not record or record.storage_path != key:
                            raise BusinessException("输入素材无权访问", 422)
                        item["public_url"] = provider_url(record)
                        continue
                    item["public_url"] = ShowcaseStorage.build_access_url(key, public_endpoint=True)
                    continue
                if not item.get("private_showcase_remix"):
                    continue
                owned = FileMapper.get_user_file_by_id(task.user_id, item["id"])
                if (
                    owned is None
                    or (owned.metadata or {}).get("source") != "showcase_remix"
                ):
                    raise BusinessException(
                        message="复用素材不存在或已不可用", status_code=422
                    )
                # External inference services need the public OSS endpoint.
                code = getattr(task.model, "code", "") or ""
                if code == hispeed.CODE or (hispeed.REDBEARHUB and code.startswith(hispeed.PREFIX)):
                    item["public_url"] = ShowcaseStorage.build_access_url(owned.storage_path, public_endpoint=True)
                else:
                    item["public_url"] = ShowcaseStorage.build_access_url(owned.storage_path)
        return task

    @staticmethod
    def _build_aiend_payload(task: GenerateTask) -> dict[str, Any]:
        """将持久化任务转换为经过模型能力过滤的 AIEND 请求。"""
        from applications.hidata_backend.hidata_common_backend.src.service.tencent_image_history import (
            build_history_payload,
        )

        return build_history_payload(GenerateService._with_fresh_input_urls(task), build_generation_provider_payload)

    @staticmethod
    def _get_safe_suffix(
        file_type: str,
        source_url: str | None = None,
        fallback_suffix: str | None = None,
    ) -> str:
        """从 URL 或供应商提示中取得允许持久化的扩展名。"""
        return safe_output_suffix(
            file_type=file_type,
            source_url=source_url,
            fallback_suffix=fallback_suffix,
            file_type_extensions=GenerateService.FILE_TYPE_EXTENSIONS,
        )

    @staticmethod
    def _extract_video_duration(
        video: dict[str, Any], usage: dict[str, Any], provider_metadata: dict[str, Any]
    ) -> float | None:
        """从统一响应中提取有效的视频时长。"""
        return extract_video_duration(video, usage, provider_metadata)

    @staticmethod
    def _sanitize_output_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
        """删除不应写入数据库的大字段和临时 URL。"""
        return sanitize_output_metadata(metadata)

    @staticmethod
    def _create_generated_file(
        task: GenerateTask,
        file_type: str,
        suffix: str,
        source_url: str | None = None,
        base64_content: str | None = None,
        metadata: dict[str, Any] | None = None,
        verified_local_path=None,
    ) -> File:
        """
        上传本次交付的独立对象，返回尚未入库的文件元数据。
        """
        if not source_url and not base64_content and verified_local_path is None:
            raise RuntimeError("生成结果缺少文件内容")

        route = (getattr(task, "result_summary", None) or {}).get("_provider_job", {}).get("route", {})
        legacy_open_key = getattr(task, "idempotency_key", None) or ""
        private = bool(route.get("open_published_route") or route.get("open_image_connection_id")
                       or re.fullmatch(r"open:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", legacy_open_key))
        options = {"private": True} if private else {}
        output_metadata = {"source": "ai_generation", "task_pk": task.id, "task_id": task.task_id, **(metadata or {})}
        if getattr(task, "started_at", None):
            output_metadata["delivery_started_at"] = task.started_at.isoformat()
        if private:
            output_metadata["source"] = "open_platform"

        from . import open_local_storage
        local_output = open_local_storage.app_enabled() or (private and open_local_storage.enabled())
        if local_output:
            output_metadata["hispeed_local" if private else "app_local"] = True
            upload_result = open_local_storage.persist(user_id=task.user_id, file_type=file_type, suffix=suffix,
                source_url=source_url, base64_content=base64_content, verified_local_path=verified_local_path)
        elif verified_local_path is not None:
            prepared = oss_util.prepare_upload(
                user_id=task.user_id, file_type=file_type, suffix=suffix, **options
            )
            file_record = File(
                user_id=task.user_id,
                file_name=prepared["file_name"],
                original_name=prepared["file_name"],
                file_type=file_type,
                mime_type=GenerateService.MIME_TYPES.get(suffix, "video/mp4"),
                file_ext=suffix,
                file_size=verified_local_path.stat().st_size,
                storage_type="oss",
                storage_path=prepared["key"],
                public_url=None if private else prepared["url"],
                metadata=output_metadata,
                status=0,
            )
            try:
                with verified_local_path.open("rb") as stream:
                    oss_util.upload_prepared_stream(
                        stream, prepared["key"], file_record.file_size, "video/mp4", **options
                    )
            except Exception:
                try:
                    oss_util.delete_object(prepared["key"])
                except Exception:
                    pass
                raise
            return file_record

        if local_output:
            pass
        elif source_url:
            upload_result = oss_util.upload_url(
                url=source_url, user_id=task.user_id, file_type=file_type, suffix=suffix, **options
            )

        else:
            upload_result = oss_util.upload_base64(
                content=base64_content,
                user_id=task.user_id,
                file_type=file_type,
                suffix=suffix,
                **options,
            )

        try:
            file_size = normalize_uploaded_file_size(upload_result.get("file_size"))
            uploaded_suffix = upload_result.get("file_ext")
            if (
                isinstance(uploaded_suffix, str)
                and uploaded_suffix in GenerateService.FILE_TYPE_EXTENSIONS[file_type]
            ):
                suffix = uploaded_suffix
            mime_type = resolve_uploaded_mime_type(
                upload_result.get("mime_type"),
                suffix,
                mime_types=GenerateService.MIME_TYPES,
            )

            return File(
                user_id=task.user_id,
                file_name=upload_result["file_name"],
                original_name=upload_result["file_name"],
                file_type=file_type,
                mime_type=mime_type,
                file_ext=suffix,
                file_size=file_size,
                storage_type=upload_result.get("storage_type", "oss"),
                storage_path=upload_result["key"],
                public_url=None if private else upload_result["url"],
                checksum=None,
                metadata=output_metadata,
                status=0,
            )

        except Exception:
            try:
                if local_output:
                    open_local_storage.delete(upload_result["key"])
                else:
                    oss_util.delete_object(upload_result["key"])
            except Exception:
                pass

            raise

    @staticmethod
    def _create_file_output(
        task: GenerateTask,
        output_type: str,
        file_type: str,
        suffix: str,
        sort_order: int,
        source_url: str | None = None,
        base64_content: str | None = None,
        metadata: dict[str, Any] | None = None,
        verified_local_path=None,
    ) -> GenerateTaskOutput:
        """Build an unsaved output bound to this delivery's unique storage object."""
        output = GenerateTaskOutput(
            task=task, user_id=task.user_id, output_type=output_type,
            content=None, metadata=metadata or {}, sort_order=sort_order,
        )
        file_record = GenerateService._create_generated_file(
            task=task,
            file_type=file_type,
            suffix=suffix,
            source_url=source_url,
            base64_content=base64_content,
            metadata=metadata,
            verified_local_path=verified_local_path,
        )

        file_record.metadata["delivery_index"] = sort_order
        output.file = file_record
        return output

    @staticmethod
    def _register_staged_outputs(task, summary, outputs: list[GenerateTaskOutput]) -> None:
        """Reserve quota and link outputs only inside the final fenced transaction."""
        if summary.get("output_type") == "video" and summary.get("provider_task_id"):
            if GenerationMapper.set_provider_task_id(
                task_pk=task.id, provider_task_id=str(summary["provider_task_id"])
            ) != 1:
                raise RuntimeError("保存供应商视频任务ID失败")
        for output in outputs:
            if output.file is not None:
                output.file = FileMapper.create_file(output.file)
                if FileMapper.mark_file_uploaded(user_id=task.user_id, file_id=output.file_id) != 1:
                    raise RuntimeError("更新生成文件状态失败")
            GenerationMapper.create_task_output(output)

    @staticmethod
    def _save_aiend_outputs(
        task: GenerateTask, result: dict[str, Any], outputs: list[GenerateTaskOutput]
    ) -> dict[str, Any]:
        """
        在结算事务外暂存本次交付的对象与输出元数据。
        """

        provider_name = result.get("provider_name")

        model_name = result.get("model")

        provider_request_id = result.get("provider_request_id")

        provider_task_id = result.get("provider_task_id")

        provider_created = result.get("created")

        finish_reason = result.get("finish_reason")

        usage = result.get("usage")

        if not isinstance(usage, dict):
            usage = {}

        provider_metadata = result.get("provider_metadata")

        if not isinstance(provider_metadata, dict):
            provider_metadata = {}

        common_metadata = {
            "provider_name": provider_name,
            "model": model_name,
        }

        if provider_request_id:
            common_metadata["provider_request_id"] = provider_request_id

        if provider_task_id:
            common_metadata["provider_task_id"] = provider_task_id

        if provider_created is not None:
            common_metadata["provider_created"] = provider_created

        if finish_reason:
            common_metadata["finish_reason"] = finish_reason

        if provider_metadata:
            common_metadata["provider_metadata"] = provider_metadata

        if task.task_type == "text_to_text":
            content = result.get("content")

            if not isinstance(content, str) or not content:
                raise RuntimeError("AIEND未返回文本内容")

            outputs.append(
                GenerateTaskOutput(
                    task=task,
                    user_id=task.user_id,
                    output_type="text",
                    content=content,
                    metadata=common_metadata,
                    sort_order=0,
                )
            )

            summary = {
                "output_count": 1,
                "output_type": "text",
                "provider_name": provider_name,
                "provider_request_id": (provider_request_id),
                "provider_task_id": (provider_task_id),
                "model": model_name,
                "provider_created": (provider_created),
                "finish_reason": finish_reason,
                "usage": usage,
                "provider_metadata": (provider_metadata),
            }

            return summary

        if task.task_type in {
            "text_to_image",
            "image_to_image",
        }:
            images = result.get("images")

            if not isinstance(images, list) or not images:
                raise RuntimeError("AIEND未返回图片结果")

            fallback_suffix = task.params.get("output_format", "png")

            is_sticker = (
                fallback_suffix == "gif"
                and len(images) == 2
                and all(isinstance(item, dict) for item in images)
                and [(item.get("sticker_role"), item.get("output_format")) for item in images]
                == [("animation", "gif"), ("cover", "png")]
            )
            # Never settle a newly quoted bundle if only one asset survived.
            if (task.pricing_snapshot or {}).get("gif_sticker_points") and not is_sticker:
                raise RuntimeError("GIF 表情包结果不完整，缺少动图或封面")

            for index, item in enumerate(images):
                if not isinstance(item, dict):
                    raise RuntimeError("AIEND图片结果格式不正确")

                source_url = item.get("url")

                base64_content = item.get("b64_json") or item.get("base64")

                verified_format = item.get("verified_image_format")
                item_suffix = "png" if is_sticker and index == 1 else fallback_suffix
                if base64_content and verified_format in ("jpeg", "png", "webp"):
                    item_suffix = verified_format
                suffix = GenerateService._get_safe_suffix(
                    file_type="image",
                    source_url=source_url,
                    fallback_suffix=item_suffix,
                )

                metadata = {
                    **common_metadata,
                    **(GenerateService._sanitize_output_metadata(item)),
                }

                file_record = GenerateService._create_file_output(
                    task=task,
                    output_type="image",
                    file_type="image",
                    suffix=suffix,
                    sort_order=index,
                    source_url=source_url,
                    base64_content=(base64_content),
                    metadata=metadata,
                )

                outputs.append(file_record)

            summary = {
                "output_count": 1 if is_sticker else len(outputs),
                "file_count": len(outputs),
                "output_type": "image",
                "provider_name": provider_name,
                "provider_request_id": (provider_request_id),
                "provider_task_id": (provider_task_id),
                "model": model_name,
                "provider_created": (provider_created),
                "usage": usage,
                "provider_metadata": (provider_metadata),
            }

            return summary

        if task.task_type in {
            "text_to_video",
            "image_to_video",
            "video_to_video",
        }:
            videos = result.get("videos")

            if not isinstance(videos, list) or not videos:
                raise RuntimeError("AIEND未返回视频结果")

            sort_order = 0
            video_count = 0
            last_frame_count = 0
            output_video_duration = 0.0

            for index, video in enumerate(videos):
                if not isinstance(video, dict):
                    raise RuntimeError("AIEND视频结果格式不正确")

                source_url = video.get("url")

                inline_video = video.get("b64_json") if provider_name in {"apiyi", "xiaojuzi"} else None
                if not inline_video and (not isinstance(source_url, str) or not source_url.strip()):
                    raise RuntimeError("AIEND视频结果缺少有效内容")

                source_url = source_url.strip() if isinstance(source_url, str) and not inline_video else None

                video_duration = GenerateService._extract_video_duration(
                    video=video, usage=usage, provider_metadata=(provider_metadata)
                )
                if video_duration is None:
                    video_duration = GenerateService._extract_video_duration(
                        video={"duration": task.params.get("duration")},
                        usage={},
                        provider_metadata={},
                    )

                video_metadata = {
                    **common_metadata,
                    **(GenerateService._sanitize_output_metadata(video)),
                    "provider_output_index": index,
                }

                if video_duration is not None:
                    video_metadata["duration"] = video_duration
                    output_video_duration += video_duration

                suffix = GenerateService._get_safe_suffix(
                    file_type="video", source_url=source_url, fallback_suffix="mp4"
                )

                if task.model.code == "video-subtitle-erase":
                    from applications.hidata_backend.hidata_common_backend.src.service.subtitle_finalize_service import (
                        verified_subtitle_media,
                    )

                    with verified_subtitle_media(GenerateService._with_fresh_input_urls(task), source_url) as (
                        local_output,
                        integrity_report,
                    ):
                        video_metadata["subtitle_integrity"] = integrity_report
                        video_file = GenerateService._create_file_output(
                            task=task,
                            output_type="video",
                            file_type="video",
                            suffix=".mp4",
                            sort_order=sort_order,
                            metadata=video_metadata,
                            verified_local_path=local_output,
                        )
                else:
                    if provider_metadata.get("requires_mask_compositing"):
                        raise RuntimeError(
                            "供应商结果要求局部合成，当前任务未接入相应处理器"
                        )
                    video_file = GenerateService._create_file_output(
                        task=task,
                        output_type="video",
                        file_type="video",
                        suffix=suffix,
                        sort_order=sort_order,
                        source_url=source_url,
                        base64_content=inline_video,
                        metadata=video_metadata,
                    )

                outputs.append(video_file)

                video_count += 1
                sort_order += 1

                last_frame_url = video.get("last_frame_url")

                if last_frame_url is None:
                    continue

                if not isinstance(last_frame_url, str) or not last_frame_url.strip():
                    raise RuntimeError("AIEND视频尾帧地址格式不正确")

                last_frame_url = last_frame_url.strip()

                frame_suffix = GenerateService._get_safe_suffix(
                    file_type="image", source_url=last_frame_url, fallback_suffix="png"
                )

                frame_file = GenerateService._create_file_output(
                    task=task,
                    output_type="image",
                    file_type="image",
                    suffix=frame_suffix,
                    sort_order=sort_order,
                    source_url=last_frame_url,
                    metadata={
                        **common_metadata,
                        "role": "last_frame",
                        "provider_output_index": (index),
                    },
                )

                outputs.append(frame_file)

                last_frame_count += 1
                sort_order += 1

            input_video_duration = sum(
                GenerateService._extract_video_duration(
                    video=item,
                    usage={},
                    provider_metadata={},
                )
                or 0
                for item in task.input_files or []
                if item.get("role") in {"input_video", "reference_video"}
            )
            input_image_count = sum(
                item.get("role") in {"reference_image", "first_frame", "last_frame"}
                for item in task.input_files or []
            )
            normalized_usage = dict(usage)
            # Hub duration may include input footage. Preserve the distinct, native meters.
            if provider_name != "redbearhub" and not (
                    provider_name == "alibailian" and str(provider_metadata.get("model_code", "")).startswith("alibailian-happywan")):
                normalized_usage["input_video_duration"] = input_video_duration
                normalized_usage["output_video_duration"] = output_video_duration
            summary = {
                "output_count": len(outputs),
                "video_count": video_count,
                "last_frame_count": (last_frame_count),
                "input_video_duration": input_video_duration,
                "output_video_duration": output_video_duration,
                "input_image_count": input_image_count,
                "image_count": input_image_count,
                "output_type": "video",
                "provider_name": provider_name,
                "provider_request_id": (provider_request_id),
                "provider_task_id": (provider_task_id),
                "model": model_name,
                "provider_created": (provider_created),
                "usage": normalized_usage,
                "provider_metadata": (provider_metadata),
            }

            return summary

        if task.task_type == "text_to_audio":
            audios = result.get("audios")

            if not isinstance(audios, list) or not audios:
                raise RuntimeError("AIEND未返回音频结果")

            for index, audio in enumerate(audios):
                if not isinstance(audio, dict):
                    raise RuntimeError("AIEND音频结果格式不正确")

                source_url = audio.get("url") or audio.get("audio_url")

                base64_content = audio.get("base64") or audio.get("b64_json")

                if source_url is not None:
                    if not isinstance(source_url, str) or not source_url.strip():
                        raise RuntimeError("AIEND音频URL格式不正确")

                    source_url = source_url.strip()

                if base64_content is not None:
                    if (
                        not isinstance(base64_content, str)
                        or not base64_content.strip()
                    ):
                        raise RuntimeError("AIEND音频Base64格式不正确")

                    base64_content = base64_content.strip()

                if not source_url and not base64_content:
                    raise RuntimeError("AIEND音频结果缺少文件内容")

                output_format = (
                    audio.get("format") or task.params.get("response_format") or task.params.get("output_format") or "mp3"
                )

                if not isinstance(output_format, str) or not output_format.strip():
                    raise RuntimeError("AIEND音频格式不正确")

                output_format = output_format.strip().lower()

                suffix = GenerateService._get_safe_suffix(
                    file_type="audio",
                    source_url=source_url,
                    fallback_suffix=output_format,
                )

                metadata = {
                    **common_metadata,
                    **(GenerateService._sanitize_output_metadata(audio)),
                    "provider_output_index": index,
                }

                audio_file = GenerateService._create_file_output(
                    task=task,
                    output_type="audio",
                    file_type="audio",
                    suffix=suffix,
                    sort_order=index,
                    source_url=source_url,
                    base64_content=base64_content,
                    metadata=metadata,
                )

                outputs.append(audio_file)

            summary = {
                "output_count": len(outputs),
                "output_type": "audio",
                "provider_name": provider_name,
                "provider_request_id": (provider_request_id),
                "provider_task_id": (provider_task_id),
                "model": model_name,
                "provider_created": (provider_created),
                "usage": usage,
                "provider_metadata": (provider_metadata),
            }

            return summary

        raise RuntimeError("暂不支持保存该任务类型的结果")

    @staticmethod
    def _cleanup_rolled_back_output_objects(outputs: list[GenerateTaskOutput]):
        """Delete only this attempt's OSS objects after its DB transaction rolls back."""
        for output in outputs:
            file_record = output.file
            if file_record is None:
                continue
            try:
                remove_stored_file(file_record)
            except Exception:
                logger.warning(
                    "Staged object needs cleanup: task_pk={}, index={}, file_name={}",
                    output.task_id, output.sort_order, file_record.file_name,
                )

    @staticmethod
    def _cleanup_failed_outputs(task: GenerateTask, generated_files: list[File]):
        """
        清理失败任务已经创建的输出和文件
        """
        with transaction.atomic():
            if getattr(
                task, "started_at", None
            ) is not None and not GenerationMapper.lock_execution_claim(
                task.id, task.started_at
            ):
                return
            try:
                GenerationMapper.delete_task_outputs(
                    task_pk=task.id, user_id=task.user_id
                )
            except Exception:
                pass

            for file_record in generated_files:
                try:
                    remove_stored_file(file_record)

                except Exception:
                    # OSS删除失败时保留status=0记录，
                    # 后续定时补偿任务继续清理
                    continue

                try:
                    FileMapper.delete_pending_file(
                        user_id=task.user_id, file_id=file_record.id
                    )
                except Exception:
                    pass

    @staticmethod
    def _mark_task_failed(task: GenerateTask, error_code: str, error_message: str):
        """
        标记任务失败并退还积分
        """
        safe_message = (error_message or "生成任务执行失败")[:1000]

        logger.error("Generation failure: task_id={}, error_code={}, error={}",
                     task.task_id, error_code, safe_message)

        with transaction.atomic():
            if getattr(
                task, "started_at", None
            ) is not None and not GenerationMapper.lock_execution_claim(
                task.id, task.started_at
            ):
                return
            # 先确认任务能够从pending/processing转为failed
            affected_rows = GenerationMapper.mark_task_failed(
                task_pk=task.id, error_code=error_code[:100], error_message=safe_message
            )

            if affected_rows != 1:
                raise RuntimeError("更新生成任务失败状态失败")

            # 状态修改成功后再退款；
            # 退款异常时整个事务一起回滚
            GenerateService._refund_points(task=task, description="生成任务失败退款")
            record_task_stage(task, "refund_finished_at")
            if TIMING_KEY in task.result_summary:
                # The failure/refund transaction and its internal observations commit together.
                GenerateTask.objects.filter(pk=task.id, status="failed").update(result_summary=task.result_summary)

    @staticmethod
    def _schedule_provider_poll(task: GenerateTask, delay: float) -> None:
        # Commit the due time before notifying Celery. Beat can recover a lost
        # publication and duplicate messages cannot bypass this deadline.
        try:
            celery_client.publish_generation_task(task_pk=task.id, countdown=delay)
        except CeleryClientError:
            logger.warning("Provider poll awaits dispatch recovery: task_id={}", task.task_id)

    @staticmethod
    def _advance_routed_generation(task: GenerateTask):
        """Keep one public task/quote while durably trying each allowed route once."""
        from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import (
            select_fallback_model,
        )

        from applications.hidata_backend.hidata_common_backend.src.service.provider_result_checkpoint import compact_provider_result, restore_provider_result
        saved = (task.result_summary or {}).get("_provider_job") or {}
        if saved.get("phase") == "completed":
            # The provider has already succeeded. A missing/corrupt checkpoint
            # must never fall through to an adapter that might submit again.
            if not isinstance(saved.get("result"), dict):
                raise RuntimeError("已完成的供应商任务缺少结果快照")
            restored = restore_provider_result(saved["result"], user_id=task.user_id, task_id=task.id)
            if (hispeed.uses_hispeed_catalog() and (saved.get("route") or {}).get("provider_code") == hispeed.PROVIDER_CODE
                    and (task.pricing_snapshot or {}).get(hispeed.REQUEST_KEY) and task.model.model_type != "text"):
                from .hispeed_gateway import refresh_media
                return refresh_media(task, saved, restored)
            return restored
        if task.provider_task_id and not saved.get("provider_task_id"):
            saved = {**saved, "provider_task_id": task.provider_task_id}
        route = saved.get("route") or {
            "model_code": task.model.code,
            "provider_code": task.model.provider.code,
            "attempted_providers": [task.model.provider.code],
        }

        while True:
            execution_task = SimpleNamespace(**vars(task))
            # Execution metadata must not mutate the public model or billing snapshot.
            # Use the saved route even if live policy changed while this job was running.
            execution_task.model = SimpleNamespace(
                code=route["model_code"],
                provider=SimpleNamespace(code=route["provider_code"]),
            )

            def persist(job, **kwargs):
                nonlocal saved
                if saved.get("reconciliation_required") and job.get("phase") != "rejected":
                    job = {**job, "reconciliation_required": True,
                           "reconciliation_started_at": saved.get("reconciliation_started_at") or timezone.now().isoformat()}
                delay = job_poll_delay(job)
                if job.get("reconciliation_required"):
                    delay = max(60, delay)
                if kwargs.get("defer"):
                    job = {**job, "next_poll_at": timezone.now().timestamp() + delay}
                if job.get("phase") == "submitting":
                    record_task_stage(task, "upstream_submit_started_at")
                if job.get("provider_task_id") and job.get("mode") != "synchronous":
                    # Only the first acknowledgement starts this route's clock.
                    # Old jobs without this field retain their original time base.
                    if not saved.get("provider_task_id"):
                        job = {**job, "accepted_at": timezone.now().timestamp()}
                        record_task_stage(task, "upstream_accepted_at")
                    elif "accepted_at" in saved:
                        job = {**job, "accepted_at": saved["accepted_at"]}
                if job.get("phase") == "completed" and isinstance(job.get("result"), dict):
                    record_task_stage(task, "result_observed_at")
                if isinstance(job.get("result"), dict):
                    job = {**job, "result": compact_provider_result(job["result"], user_id=task.user_id, task_id=task.id)}
                saved = {**job, "route": route}
                timing = task.result_summary.get(TIMING_KEY)
                affected = GenerationMapper.save_provider_job(
                    task.id, saved, expected_started_at=task.started_at,
                    **({"open_timing": timing} if timing is not None else {}), **kwargs
                )
                if affected != 1:
                    raise ProviderExecutionLost()
                task.result_summary = {"_provider_job": saved, **({TIMING_KEY: timing} if timing is not None else {})}
                if kwargs.get("defer"):
                    GenerateService._schedule_provider_poll(task, delay)
                return affected

            try:
                if saved.get("provider_task_id") and saved.get("phase") != "completed":
                    record_task_stage(task, "upstream_poll_started_at")
                if saved.get("phase") == "rejected":
                    raise AiendClientError(
                        saved.get("error_message") or "供应商生成失败",
                        saved.get("error_code") or "AIEND_ERROR",
                        saved.get("status_code", 422),
                        failover_allowed=saved.get("failover_allowed") is True,
                    )
                if hispeed.uses_hispeed_catalog():
                    if not hispeed.is_allowed(route["provider_code"], route["model_code"]):
                        raise BusinessException("该任务使用了已停用的服务商", 422)
                    from .hispeed_gateway import advance
                    return advance(task, route, saved, persist)
                if route["provider_code"] == "open_media_v1":
                    from .open_media_connection_service import advance
                    return advance(task, route.get("open_media_connection_id"), saved=saved, persist=persist)
                if route["provider_code"] == "openai_images_v1":
                    from applications.hidata_backend.hidata_common_backend.src.service.open_image_connection_service import generate_open_image

                    return advance_synchronous_result(
                        saved=saved, persist=persist,
                        call=lambda: generate_open_image(task, route.get("open_image_connection_id")),
                    )
                family = provider_family(task.task_type, route["provider_code"])
                # Poll and recovery use the accepted provider ID/checkpoint, even when the
                # client subsequently trashes an input or the original signature expires.
                resuming = (family and saved.get("provider_task_id")) or saved.get("phase") in {"completed", "submitting", "unknown"}
                payload = {} if resuming else GenerateService._build_aiend_payload(execution_task)
                # Qualify BOTH initial and fallback routes; environment defaults
                # must not override the provider selected by the backend.
                payload["model"] = f'{route["provider_code"]}/{route["model_code"]}'
                if family:
                    return advance_provider_job(
                        family=family,
                        model=payload["model"],
                        payload=payload,
                        saved=saved,
                        call=aiend_client.provider_job,
                        persist=persist,
                    )
                return advance_synchronous_result(
                    saved=saved,
                    call=lambda: aiend_client.generate(
                        task_type=task.task_type,
                        provider_code=route["provider_code"],
                        payload=payload,
                    ),
                    persist=persist,
                )
            except ProviderSubmissionUnknown as exc:
                # persist() may have enriched the response (acceptance time,
                # compact result) just before a write failed. Repair that snapshot.
                if (exc.job.get("provider_task_id")
                        and exc.job.get("provider_task_id") == saved.get("provider_task_id")
                        and exc.job.get("phase") == saved.get("phase")):
                    exc.job = saved
                exc.job = {**exc.job, "route": route}
                if saved.get("reconciliation_required"):
                    exc.job.update(reconciliation_required=True,
                                   reconciliation_started_at=saved["reconciliation_started_at"])
                raise
            except AiendClientError as exc:
                from applications.hidata_backend.hidata_common_backend.src.service.provider_failover_policy import is_terminal_provider_failure
                invalid_delivery = (
                    exc.error_code == "INVALID_PROVIDER_OUTPUT"
                    and exc.status_code in {422, 424}
                    and bool(saved.get("provider_task_id"))
                    and exc.terminal_output_task_id == saved["provider_task_id"]
                )
                if (not invalid_delivery
                        and (exc.status_code != 422 or str(exc.error_code).endswith("_CONFIGURATION"))
                        and GenerateService._retain_uncertain_reservation(task)):
                    # A transport/configuration error does not prove a paid job failed.
                    return None
                if route.get("open_published_route") or route["provider_code"] in {"openai_images_v1", hispeed.PROVIDER_CODE} or is_terminal_provider_failure(exc):
                    # Do not resubmit terminal failures. Preserve the accepted
                    # ID for reconciliation, even if the worker restarts here.
                    rejected = {"phase": "rejected", "error_code": exc.error_code,
                                "error_message": exc.message[:500], "status_code": exc.status_code}
                    if saved.get("provider_task_id"):
                        rejected["provider_task_id"] = saved["provider_task_id"]
                    persist(rejected)
                    raise
                # After acceptance, even a moderated/failed clip can be billed.
                if route["provider_code"] == "apiyi" and task.task_type.endswith("_to_video") and saved.get("provider_task_id"):
                    raise
                from applications.hidata_backend.hidata_common_backend.src.service.model_route_runtime import record_route_failure
                record_route_failure(route["model_code"], route["provider_code"], exc)
                # Rejection is durable before selecting/submitting an alternative.
                # A worker restart must not repeat the provider that just failed.
                persist({
                    "phase": "rejected",
                    "error_code": exc.error_code,
                    "error_message": exc.message[:500],
                    "status_code": exc.status_code,
                    "failover_allowed": getattr(exc, "failover_allowed", False),
                })
                history = [*(route.get("failure_history") or [])[-7:], route_failure_evidence(route["provider_code"], exc)]
                tried = list(route["attempted_providers"])
                alternate = select_fallback_model(task.user_id, task.model.code, tried)
                while alternate and not GenerateService._route_preserves_request(execution_task, alternate):
                    tried.append(alternate.provider.code)
                    alternate = select_fallback_model(task.user_id, task.model.code, tried)
                if alternate is None:
                    raise
                previous_provider = route["provider_code"]
                route = {
                    "model_code": alternate.code,
                    "provider_code": alternate.provider.code,
                    "failure_history": history,
                    "attempted_providers": [
                        *route["attempted_providers"], alternate.provider.code
                    ],
                }
                persist({"phase": "ready"})
                logger.warning(
                    "Generation provider failover: task_id={}, from={}, to={}, status={}, error={}",
                    task.task_id, previous_provider, alternate.provider.code, exc.status_code, exc.message,
                )

    @staticmethod
    def _is_hispeed_job(saved: dict) -> bool:
        route = saved.get("route") or {}
        # Existing synchronous image jobs predate open_published_route; their
        # trusted connection ID is also evidence of a HiSpeed publication.
        return bool(route.get("provider_code") == hispeed.PROVIDER_CODE or route.get("open_published_route") or route.get("open_image_connection_id")
                    or route.get("open_media_connection_id"))

    @staticmethod
    def _retain_uncertain_reservation(task: GenerateTask) -> bool:
        """Unknown local failures cannot refund a request that may already be paid."""
        saved = (task.result_summary or {}).get("_provider_job") or {}
        provider_id = saved.get("provider_task_id") or task.provider_task_id
        if saved.get("phase") == "rejected" or (not GenerateService._is_hispeed_job(saved) and not provider_id):
            return False
        has_result = isinstance(saved.get("result"), dict)
        if not (provider_id or has_result or saved.get("phase") in {"submitting", "unknown", "completed"}):
            return False
        manual = not provider_id and not has_result
        saved = {**saved, "provider_task_id": provider_id,
                 "reconciliation_required": True,
                 "reconciliation_manual_required": manual,
                 "reconciliation_started_at": saved.get("reconciliation_started_at") or timezone.now().isoformat()}
        if not manual:
            saved["next_poll_at"] = timezone.now().timestamp() + 60
        try:
            GenerationMapper.save_provider_job(
                task.id, saved, defer=True, expected_started_at=task.started_at,
                **({"open_timing": task.result_summary[TIMING_KEY]} if TIMING_KEY in task.result_summary else {}),
            )
        except ProviderExecutionLost:
            return True
        task.result_summary = {**task.result_summary, "_provider_job": saved}
        return True

    @staticmethod
    def _defer_completed_result(task: GenerateTask) -> None:
        """Retry local delivery from the paid checkpoint under the original claim."""
        saved = (task.result_summary or {}).get("_provider_job") or {}
        if saved.get("phase") != "completed":
            GenerateService._retain_uncertain_reservation(task)
            return
        job = {**saved, "provider_task_id": saved.get("provider_task_id") or task.provider_task_id}
        previous = saved.get("delivery_failures")
        failures = previous + 1 if type(previous) is int and previous >= 0 else 1
        job["delivery_failures"] = failures
        # A confirmed supplier result must spend the local delivery budget
        # even on a published route. Preserve the existing reservation signal.
        if GenerateService._is_hispeed_job(saved):
            job.update(reconciliation_required=True, reconciliation_manual_required=False)
            job["reconciliation_started_at"] = saved.get("reconciliation_started_at") or timezone.now().isoformat()
        if isinstance(saved.get("result"), dict) and failures < GenerateService.DELIVERY_FAILURE_LIMIT:
            # Beat observes next_poll_at, as do workers receiving duplicate messages.
            # Back off from one minute to fifteen during an extended OSS outage.
            delay = min(900, 60 * 2 ** (failures - 1))
            job.update(next_poll_at=timezone.now().timestamp() + delay)
        else:
            # Never refund an upstream success on the strength of local failures.
            job.pop("next_poll_at", None)
            job.update(reconciliation_required=True, reconciliation_manual_required=True)
        try:
            GenerationMapper.save_provider_job(
                task.id, job, defer=True, expected_started_at=task.started_at,
                open_timing=task.result_summary.get(TIMING_KEY),
            )
        except ProviderExecutionLost:
            # A committed settlement or a newer worker already owns the outcome.
            return
        task.result_summary = {**task.result_summary, "_provider_job": job}
        if job.get("reconciliation_manual_required"):
            logger.error(
                "Paid result needs reconciliation: task_id={}, delivery_failures={}",
                task.task_id, failures,
            )

    @staticmethod
    def _check_provider_deadline(task: GenerateTask, job: dict) -> bool:
        """End expired unsent work, reconcile accepted work against its original ID."""
        submitted_at = getattr(task, "submitted_at", None)
        model_code = (job.get("route") or {}).get("model_code") or task.model.code
        timeout = job_completion_timeout(model_code, int(settings.GENERATION_TASK_TIMEOUT_SECONDS or 2700))
        provider_id = job.get("provider_task_id") or task.provider_task_id
        now = timezone.now()
        if not provider_id:
            # Never infer non-acceptance from a lost receipt or an in-flight POST.
            if (job.get("phase") in {None, "ready", "asset_preparing"}
                    and submitted_at and (now - submitted_at).total_seconds() >= timeout):
                GenerateService._mark_task_failed(
                    task=task, error_code="PROVIDER_TASK_TIMEOUT",
                    error_message=f"生成任务排队超过 {timeout} 秒，尚未提交供应商，请重新创建任务。",
                )
                return False
            return True

        accepted_at = job.get("accepted_at")
        if type(accepted_at) not in (int, float) or not 0 < accepted_at <= now.timestamp():
            accepted_at = submitted_at.timestamp() if submitted_at else now.timestamp()
        if now.timestamp() - accepted_at < timeout or job.get("reconciliation_required"):
            return True

        # A local deadline never proves that a paid job failed. Poll it now,
        # then at reduced frequency, retaining the reservation until confirmation.
        job = {**job, "provider_task_id": provider_id, "reconciliation_required": True,
               "reconciliation_started_at": now.isoformat()}
        GenerationMapper.save_provider_job(
            task.id, job, expected_started_at=task.started_at,
            **({"open_timing": task.result_summary[TIMING_KEY]} if TIMING_KEY in task.result_summary else {}),
        )
        task.result_summary = {**task.result_summary, "_provider_job": job}
        return True

    @staticmethod
    def execute_task(task_pk: int):
        """Execute one Celery delivery under a database-backed execution claim."""
        # FastAPI线程池可能复用旧线程，
        # 执行任务前先清理失效或过期的数据库连接。
        close_old_connections()

        try:
            stale_before = GenerateService._execution_stale_before()

            claim_started_at = timezone.now()
            affected_rows = GenerationMapper.claim_task_for_execution(
                task_pk=task_pk,
                stale_before=stale_before,
                claim_started_at=claim_started_at,
            )

            if affected_rows != 1:
                return

            task = GenerationMapper.get_task_by_id(task_pk)

            if not task:
                raise RuntimeError("领取成功后未查询到生成任务")

            if task.started_at != claim_started_at:
                return

            record_task_stage(task, "worker_started_at")

            staged_outputs: list[GenerateTaskOutput] = []
            durable_result_received = False
            commit_started = False

            try:
                saved_job = (task.result_summary or {}).get("_provider_job") or {}
                # Restoring an existing checkpoint may itself fail before the
                # provider step returns, e.g. when OSS is temporarily unavailable.
                durable_result_received = saved_job.get("phase") == "completed"
                if not durable_result_received and not isinstance(saved_job.get("result"), dict):
                    if not GenerateService._check_provider_deadline(task, saved_job):
                        return
                result = GenerateService._advance_routed_generation(task)
                if result is None:
                    return
                durable_result_received = True

                # AI请求可能耗时很长，期间数据库连接可能失效。
                # 再次操作数据库前清理旧连接。
                close_old_connections()

                record_task_stage(task, "output_persistence_started_at")
                if TIMING_KEY in task.result_summary:
                    # Keep the first attempt's observation across transfer retries.
                    GenerationMapper.save_provider_job(
                        task.id, task.result_summary["_provider_job"],
                        expected_started_at=task.started_at,
                        open_timing=task.result_summary[TIMING_KEY],
                    )

                # Network and disk I/O may block. Stage unique objects before
                # taking task, quota or ledger locks. The paid checkpoint remains
                # durable and a later owner can finish from it without a new POST.
                result_summary = GenerateService._save_aiend_outputs(
                    task=task, result=result, outputs=staged_outputs,
                )
                close_old_connections()

                # Fence the local persistence attempt before creating output rows.
                # Keeping output rows and settlement in one DB transaction means a
                # local retry cannot append the previous partial output collection.
                with transaction.atomic():
                    if not GenerationMapper.lock_execution_claim(
                        task.id, task.started_at
                    ):
                        raise ProviderExecutionLost()
                    GenerationMapper.delete_task_outputs(
                        task_pk=task.id, user_id=task.user_id
                    )
                    GenerateService._register_staged_outputs(task, result_summary, staged_outputs)
                    record_task_stage(task, "output_persisted_at")
                    job = (task.result_summary or {}).get("_provider_job") or {}
                    pricing_settlement = PricingService.calculate_settlement(
                        pricing_snapshot=(task.pricing_snapshot or {}),
                        usage=result_summary,
                        quoted_point=task.quoted_point,
                        execution_route={**(job.get("route") or {}), "phase": job.get("phase")},
                        provider_task_id=job.get("provider_task_id") or task.provider_task_id,
                    )

                    settlement_snapshot = pricing_settlement.pricing_snapshot

                    AssetService.create_task_assets(task)

                    charged_point = GenerateService._settle_points(
                        task=task, calculated_point=(pricing_settlement.point)
                    )

                    settlement_result = settlement_snapshot.get("settlement_result")

                    if not isinstance(settlement_result, dict):
                        raise RuntimeError("任务结算快照不正确")

                    settlement_result.update(
                        {
                            "quoted_point": (task.quoted_point),
                            "calculated_point": (pricing_settlement.point),
                            "charged_point": (charged_point),
                            "capped_at_quote": (
                                charged_point < pricing_settlement.point
                            ),
                        }
                    )

                    task.cost_point = charged_point

                    task.pricing_snapshot = settlement_snapshot

                    record_task_stage(task, "settlement_finished_at")
                    if TIMING_KEY in task.result_summary:
                        result_summary[TIMING_KEY] = task.result_summary[TIMING_KEY]

                    affected = GenerationMapper.mark_task_success(
                        task_pk=task.id,
                        expected_started_at=task.started_at,
                        result_summary=(result_summary),
                        cost_point=(charged_point),
                        pricing_snapshot=(settlement_snapshot),
                    )

                    if affected != 1:
                        raise RuntimeError("更新生成任务状态失败")
                    # Exiting atomic() may raise even after the database committed.
                    # Once COMMIT can have started, never compensate by deleting
                    # possibly delivered objects. The status/claim fences a retry.
                    commit_started = True

                if TIMING_KEY in result_summary:
                    logger.info("Open platform task stages: task_id={}, timing={}", task.task_id, result_summary[TIMING_KEY])

            except ProviderExecutionLost:
                if not commit_started:
                    GenerateService._cleanup_rolled_back_output_objects(staged_outputs)
                logger.warning("Stopped stale provider execution: task_id={}", task.task_id)
                return

            except AiendClientError as exc:
                close_old_connections()
                if durable_result_received:
                    if not commit_started:
                        GenerateService._cleanup_rolled_back_output_objects(staged_outputs)
                    GenerateService._defer_completed_result(task)
                    logger.warning(
                        "Provider already completed; retain result for local recovery: task_id={}",
                        task.task_id,
                    )
                    return

                saved_job = (task.result_summary or {}).get("_provider_job") or {}
                if ((exc.status_code != 422 or str(exc.error_code).endswith("_CONFIGURATION")
                     or saved_job.get("phase") == "completed" or isinstance(saved_job.get("result"), dict))
                        and GenerateService._retain_uncertain_reservation(task)):
                    return

                GenerateService._cleanup_failed_outputs(
                    task=task, generated_files=[]
                )

                normalized_error = normalize_generation_error(
                    error_code=exc.error_code,
                    error_message=exc.message,
                )

                GenerateService._mark_task_failed(
                    task=task,
                    error_code=normalized_error.code,
                    error_message=(
                        f"{normalized_error.message} {normalized_error.guidance}"
                    ),
                )

            except ProviderSubmissionUnknown as exc:
                close_old_connections()
                manual_reconciliation = (
                    GenerateService._is_hispeed_job(exc.job)
                    and not exc.job.get("provider_task_id")
                    and not isinstance(exc.job.get("result"), dict)
                )
                if manual_reconciliation:
                    exc.job = {**exc.job, "reconciliation_required": True,
                               "reconciliation_manual_required": True,
                               "reconciliation_started_at": exc.job.get("reconciliation_started_at") or timezone.now().isoformat()}
                reason = submission_failure_reason(exc.__cause__) or str(exc.job.get("submission_error_message") or "")
                earlier = prior_failure_summary((exc.job.get("route") or {}).get("failure_history"))
                if reason:
                    exc.job = {**exc.job, "submission_error_message": reason}
                if exc.__cause__ is not None:
                    # Keep diagnostic classification without copying provider
                    # payloads, signed URLs or credentials into task snapshots.
                    exc.job = {
                        **exc.job,
                        "submission_error_code": getattr(
                            exc.__cause__, "error_code", type(exc.__cause__).__name__
                        ),
                        "submission_http_status": getattr(exc.__cause__, "status_code", None),
                    }
                recoverable = bool(exc.job.get("provider_task_id") or isinstance(exc.job.get("result"), dict))
                if recoverable:
                    delay = 60 if exc.job.get("reconciliation_required") else job_poll_delay(exc.job)
                    exc.job = {**exc.job, "next_poll_at": timezone.now().timestamp() + delay}
                try:
                    GenerationMapper.save_provider_job(
                        task.id, exc.job, unknown=not recoverable, expected_started_at=task.started_at,
                        defer=recoverable or manual_reconciliation,
                        **({"open_timing": task.result_summary[TIMING_KEY]} if TIMING_KEY in task.result_summary else {})
                    )
                    task.result_summary = {
                        "_provider_job": exc.job,
                        **({TIMING_KEY: task.result_summary[TIMING_KEY]} if TIMING_KEY in task.result_summary else {}),
                    }
                except ProviderExecutionLost:
                    logger.warning("Stopped stale provider reconciliation: task_id={}", task.task_id)
                    return
                if not recoverable:
                    if manual_reconciliation:
                        logger.warning("Paid submission awaits manual reconciliation: task_id={}", task.task_id)
                        return
                    # There is no lookup/reconciliation API without an ID. Keeping
                    # this claim alive only repeats the same exception forever.
                    # Preserve the checkpoint so retries cannot replay a paid POST.
                    GenerateService._mark_task_failed(
                        task=task,
                        error_code="PROVIDER_SUBMISSION_UNKNOWN",
                        error_message=(
                            earlier + (reason or "供应商未返回可确认的任务编号或结果，无法确认是否受理。")
                            + "本次任务已结束，平台已停止自动重复提交，请联系支持核对。"
                        ),
                    )
                    return
                GenerateService._schedule_provider_poll(task, delay)
                logger.warning(
                    "Provider checkpoint repaired; resuming original task_id={}",
                    task.task_id,
                )
            except Exception as exc:
                close_old_connections()

                if durable_result_received:
                    if not commit_started:
                        GenerateService._cleanup_rolled_back_output_objects(staged_outputs)
                    GenerateService._defer_completed_result(task)
                    logger.warning(
                        "Provider delivery interrupted: task_id={}, commit_started={}, error_type={}",
                        task.task_id, commit_started, type(exc).__name__,
                    )
                    return

                if GenerateService._retain_uncertain_reservation(task):
                    logger.exception("Supplier reconciliation awaits recovery: task_id={}", task.task_id)
                    return

                logger.exception(
                    "Generation task execution failed: task_pk={}, task_id={}, model_code={}",
                    task.id,
                    task.task_id,
                    task.model.code if task.model else None,
                )

                GenerateService._cleanup_failed_outputs(
                    task=task, generated_files=[]
                )

                GenerateService._mark_task_failed(
                    task=task,
                    error_code="GENERATION_ERROR",
                    error_message="生成任务执行失败",
                )

        finally:
            # Celery Worker长期运行，必须在每个任务结束后
            # 主动关闭当前进程使用的数据库连接。
            connections.close_all()

    @staticmethod
    def list_user_tasks(
        user_id: int,
        status: str | None = None,
        task_type: str | None = None,
        model_code: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> GenerateTaskPageResponseSchema:
        """
        分页查询当前用户生成任务
        """
        GenerateService._validate_active_user(user_id)

        if offset < 0:
            raise BusinessException(message="offset不能小于0", status_code=400)

        if limit < 1 or limit > 100:
            raise BusinessException(message="limit必须在1到100之间", status_code=400)

        if status:
            status = status.strip().lower()

            if status not in GenerateService.TASK_STATUSES:
                raise BusinessException(message="任务状态不正确", status_code=400)

        if task_type:
            task_type = task_type.strip().lower()

            if task_type not in GenerateService.TASK_RULES:
                raise BusinessException(message="任务类型不正确", status_code=400)

        if model_code:
            model_code = model_code.strip()

            if not model_code:
                model_code = None

        tasks = GenerationMapper.list_user_tasks(
            user_id=user_id,
            status=status,
            task_type=task_type,
            model_code=model_code,
            offset=offset,
            limit=limit,
        )

        total = GenerationMapper.count_user_tasks(
            user_id=user_id, status=status, task_type=task_type, model_code=model_code
        )

        items = [GenerateService._build_task_list_item(task) for task in tasks]

        return GenerateTaskPageResponseSchema(
            items=items, total=total, offset=offset, limit=limit
        )

    @staticmethod
    def get_user_task(user_id: int, task_id: str) -> GenerateTaskDetailResponseSchema:
        """
        查询当前用户任务详情
        """
        GenerateService._validate_active_user(user_id)

        task_id = task_id.strip()

        if not task_id:
            raise BusinessException(message="任务编号不能为空", status_code=400)

        task = GenerationMapper.get_user_task_by_task_id(
            user_id=user_id, task_id=task_id
        )

        if not task:
            raise BusinessException(message="生成任务不存在", status_code=404)

        return GenerateService._build_task_detail(task)

    @staticmethod
    def cancel_task(user_id: int, task_id: str) -> GenerateTaskDetailResponseSchema:
        """
        取消尚未开始处理的任务
        """
        GenerateService._validate_active_user(user_id)

        task_id = task_id.strip()

        if not task_id:
            raise BusinessException(message="任务编号不能为空", status_code=400)

        task = GenerationMapper.get_user_task_by_task_id(
            user_id=user_id, task_id=task_id
        )

        if not task:
            raise BusinessException(message="生成任务不存在", status_code=404)

        if task.status != "pending":
            raise BusinessException(message="当前任务状态不能取消", status_code=409)

        with transaction.atomic():
            affected_rows = GenerationMapper.mark_task_cancelled(
                user_id=user_id, task_pk=task.id
            )

            if affected_rows != 1:
                raise BusinessException(message="任务状态已发生变化", status_code=409)

            GenerateService._refund_points(task=task, description="生成任务取消退款")

        task = GenerationMapper.get_user_task_by_task_id(
            user_id=user_id, task_id=task_id
        )

        return GenerateService._build_task_detail(task)
