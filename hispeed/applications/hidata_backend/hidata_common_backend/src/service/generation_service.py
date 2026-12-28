from applications.hidata_backend.hidata_common_backend.src.utils.provider_failure_diagnostics import apiyi_terminal_failure, submission_failure_reason, route_failure_evidence, prior_failure_summary
from applications.hidata_backend.hidata_common_backend.src.service.generation_entitlement_service import (
    build_generation_quota_response, validate_generation_entitlement,
)
import hashlib
import json
import re
import uuid
from tempfile import TemporaryDirectory
from dataclasses import dataclass
from .open_local_storage import remove_file as remove_stored_file
from .generation_heartbeat import execution_heartbeat
from datetime import datetime, timedelta
from itertools import zip_longest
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

from applications.hidata_backend.hidata_common_backend.src.service.open_platform_timing import (
    TIMING_KEY,
    record_task_stage,
)

from applications.hidata_backend.hidata_common_backend.src.config.aiend_client import (
    AiendClientError,
    aiend_client,
)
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
from . import generation_points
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
    REJECTED_SUBMISSION_STATUSES,
    advance_provider_job,
    advance_synchronous_result,
    checkpoint_action,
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
    DELIVERY_FAILURE_LIMIT = 12
    RECONCILIATION_WINDOW = timedelta(hours=24)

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

        from ..utils.open_image_context import publication_runtime
        runtime = publication_runtime(model.code)
        if runtime:
            files = runtime.catalog["file_inputs"]
            rule = {**rule, "min_files": files["min_files"], "max_files": files["max_files"],
                    "allowed_file_types": {r["type"] for r in files["roles"]},
                    "allowed_roles": {r["role"] for r in files["roles"]},
                    "role_types": {r["role"]: r["type"] for r in files["roles"]}}
        if model.code == "dreamkey-seedance-2-5":
            from applications.hidata_backend.shared.providers.dreamkey import file_rules
            files = file_rules()
            rule = {**rule, "min_files": 0, "max_files": 50,
                "allowed_file_types": {r["type"] for r in files["roles"]},
                "allowed_roles": {r["role"] for r in files["roles"]}}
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
        if publication_runtime(model.code):
            return  # The published supplier contract is validated before this call.
        if task_type == "text_to_text" and input_files:
            if model.code not in GENERATION_TEXT_IMAGE_MODEL_CODES:
                raise BusinessException("当前文本模型尚未适配图片理解输入", 422)
        capabilities = get_model_capabilities(
            getattr(model, "capability_model_code", model.code)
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

        GenerateService._validate_input_role_combinations(
            task_type=task_type, input_files=input_files
        )

        GenerateService._validate_model_capabilities(
            model=model,
            task_type=task_type,
            input_files=input_files,
        )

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
        *, model_code=None,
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
            private_input = source == "open_platform" or uses_published_media_inputs()
            public_url = source_record.public_url
            if private_input:
                if not source_record.storage_path.startswith(f"hidata_ai/users/{source_record.user_id}/"):
                    raise BusinessException("输入素材存储记录无效", 422)
                from ..utils.open_image_context import publication_runtime
                from .open_runtime_service import input_access
                if model_code == "dreamkey-seedance-2-5":
                    from .dreamkey_service import input_access as seedance_input_access
                    public_url = seedance_input_access(source_record)
                else:
                    public_url = input_access(source_record, publication_runtime())
            elif source == "showcase_remix":
                from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import (
                    ShowcaseStorage,
                )

                public_url = ShowcaseStorage.build_access_url(
                    source_record.storage_path
                )

            snapshots.append(
                {
                    "id": source_record.id,
                    "role": input_file.role,
                    "file_type": source_record.file_type,
                    "mime_type": source_record.mime_type,
                    "file_ext": source_record.file_ext,
                    "file_size": source_record.file_size,
                    "duration": (source_record.metadata or {}).get("duration"),
                    "media_info": (source_record.metadata or {}).get("media_info", {}),
                    "public_url": public_url,
                    **({"private_open_object_key": source_record.storage_path} if private_input else {}),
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

    # Preserve the original entry points for recovery and reconciliation callers.
    _generate_point_transaction_no = staticmethod(generation_points.generate_point_transaction_no)
    _validate_point_amount = staticmethod(generation_points.validate_point_amount)
    _validate_task_cost = staticmethod(generation_points.validate_task_cost)
    _freeze_points = staticmethod(generation_points.freeze_points)
    _settle_points = staticmethod(generation_points.settle_points)
    _refund_points = staticmethod(generation_points.refund_points)

    @staticmethod
    def _build_output_response(
        output: GenerateTaskOutput,
    ) -> GenerateTaskOutputResponseSchema:
        """
        组装任务输出响应
        """
        public_url = None

        if output.file:
            public_url = output.file.public_url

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
            input_files=task.input_files or [],
            result_summary=(task.result_summary or {}),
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

        prompt_maximum = get_model_capabilities(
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
            input_file_pairs, model_code=model.code
        )

        effective_params = GenerateService._sanitize_runtime_params(
            {} if model.code == "dreamkey-seedance-2-5" else model.default_params,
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
                seconds = float(source_seconds) if source_seconds is not None else 0
            except (ValueError, TypeError):
                seconds = 0
            effective_params["duration"] = min(8, max(1, ceil(seconds))) if isfinite(seconds) and seconds > 0 else 8
        validate_wavespeed_grok_request(model.code, effective_params, input_file_snapshots)

        if model.code == "dreamkey-seedance-2-5":
            from .dreamkey_service import validate_materials
            validate_materials(effective_params, input_file_snapshots)
        validate_media_tool_inputs(
            model.code, request.task_type, effective_params, input_file_snapshots
        )
        from applications.hidata_backend.hidata_common_backend.src.service.tencent_image_history import (
            prepare_history_quote,
        )

        prepare_history_quote(user_id, model, effective_params, input_file_snapshots)

        pricing_quote = PricingService.calculate_quote(
            user_id=user_id,
            model_code=getattr(model, "pricing_model_code", model.code),
            model_type=model.model_type,
            pricing_config=(model.pricing_config or {}),
            params=effective_params,
            input_files=input_file_snapshots,
            prompt=request.prompt,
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
            quote_token=quote_token, expected_quote=expected_quote,
        )

    @staticmethod
    def _check_creation_quote(user_id, request_hash, quote_token):
        from .storage_quota_service import ensure_storage_available

        # Final output sizes are checked again when the files reserve their bytes.
        ensure_storage_available(user_id, 0)
        return verify_generation_quote_token(token=quote_token, user_id=user_id, request_hash=request_hash)

    @staticmethod
    def _create_reserved_open_task(caller, link, request, quote, prepared_request):
        """Only the transaction that inserted a new OpenGeneration can enter here."""
        if (not transaction.get_connection().in_atomic_block or link._state.adding or link.task_id is not None
                or link.application_id != caller.app_id or link.key_id != caller.key_id or prepared_request is None):
            raise RuntimeError("Invalid open-platform task reservation")
        # The fresh UUID belongs to an uncommitted, unique application reservation.
        # No second client can submit this internal task key. An unexpected task
        # uniqueness conflict must abort the reservation, never attach an old task.
        user = GenerateService._validate_active_user(caller.user_id)
        request_hash = GenerateService._build_create_request_hash(request)
        receipt = GenerateService._check_creation_quote(caller.user_id, request_hash, quote.quote_token)
        if receipt.quoted_point != quote.quoted_point:
            raise BusinessException("价格已更新，请重新确认积分报价", status_code=409)
        return GenerateService._create_new_task(
            user=user, request=request, idempotency_key=f"open:{link.pk}",
            request_hash=request_hash, quote_receipt=receipt, prepared_request=prepared_request,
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
    ) -> GenerateTaskDetailResponseSchema:
        """Shared idempotent creation; prepared input is private to the caller's transaction."""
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

        quote_receipt = GenerateService._check_creation_quote(user_id, request_hash, quote_token)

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
                return GenerateService._build_task_detail(task)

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

    @staticmethod
    def dispatch_task(task_pk: int, *, retry_before: datetime | None = None) -> str | None:
        """
        将pending生成任务发布到Celery队列。

        发布成功后记录Celery消息ID和投递时间。
        发布失败时保留pending任务与冻结积分，
        并记录失败信息，等待自动恢复任务重新投递。

        返回Celery消息ID。
        如果任务已经被处理或已经结束，
        则不再发布并返回None。
        """
        task = GenerationMapper.get_dispatch_state(task_pk)

        if not task:
            raise RuntimeError("待发布的生成任务不存在")

        if task.manual_review or (task.next_poll_at or 0) > timezone.now().timestamp():
            return None

        if task.status != "pending":
            stale_before = GenerateService._execution_stale_before()
            if not (task.status == "processing" and task.updated_at <= stale_before):
                return None

        if retry_before is not None and not GenerationMapper.reserve_recovery(task, retry_before):
            return None

        try:
            celery_task_id = celery_client.publish_generation_task(task_pk=task.id)

        except CeleryClientError as exc:
            GenerationMapper.mark_dispatch_failure(
                task=task, error_message=str(exc)
            )

            # 此处保留pending任务和冻结积分。
            #
            # 后续自动恢复任务会重新投递；
            # 客户端也可以使用相同Idempotency-Key
            # 立即重试原请求。
            raise BusinessException(
                message=("生成任务队列暂不可用，请稍后使用相同Idempotency-Key重试"),
                status_code=503,
            ) from exc

        # A worker may already be settling this task or scheduling its next
        # poll. A skipped receipt does not undo the broker's confirmation.
        GenerationMapper.mark_dispatch_success(task=task, celery_task_id=celery_task_id)

        return celery_task_id

    @staticmethod
    def recover_dispatch_tasks() -> dict[str, int]:
        """
        扫描并重新投递未确认发布的生成任务。

        恢复范围：
        1. 创建后超过宽限时间，仍为pending投递状态的任务；
        2. 最近一次发布失败，且超过重试间隔的任务。

        当Broker不可用时，第一次发布失败后结束本轮扫描，
        避免对同一个故障Broker连续发起大量连接请求。
        """
        try:
            grace_seconds = int(settings.CELERY_DISPATCH_RECOVERY_GRACE_SECONDS)

            batch_size = int(settings.CELERY_DISPATCH_RECOVERY_BATCH_SIZE)

        except (
            TypeError,
            ValueError,
        ) as exc:
            raise RuntimeError("Celery投递恢复配置格式不正确") from exc

        if grace_seconds < 1 or grace_seconds > 3600:
            raise RuntimeError("Celery投递恢复宽限时间必须在1到3600秒之间")

        if batch_size < 1 or batch_size > 1000:
            raise RuntimeError("Celery投递恢复批量必须在1到1000之间")

        retry_before = timezone.now() - timedelta(seconds=grace_seconds)

        pending = GenerationMapper.list_dispatch_recovery_task_ids(
            retry_before=retry_before, limit=batch_size
        )
        stale_before = GenerateService._execution_stale_before()
        expired = GenerationMapper.list_provider_recovery_task_ids(
            stale_before, batch_size, retry_before=retry_before
        )
        # Interleave both bounded queues. A continuous pending backlog must
        # not permanently hide paid tasks whose workers died mid-execution.
        if batch_size == 1 and pending and expired:
            task_pks = GenerationMapper.oldest_recovery_head(pending[0], expired[0])
        else:
            task_pks = list(dict.fromkeys(
                pk for pair in zip_longest(expired, pending) for pk in pair if pk is not None
            ))[:batch_size]

        published_count = 0
        skipped_count = 0
        failed_count = 0

        for task_pk in task_pks:
            try:
                celery_task_id = GenerateService.dispatch_task(task_pk=task_pk, retry_before=retry_before)

            except BusinessException:
                # dispatch_task已经将本次失败
                # 写入任务投递状态。
                #
                # Broker通常是全局依赖，
                # 第一个任务发布失败后终止本轮扫描，
                # 等待下一次周期恢复。
                failed_count += 1
                break

            if celery_task_id is None:
                # 查询候选任务后，
                # 任务可能已经被其他进程领取、
                # 完成或取消。
                skipped_count += 1
                continue

            published_count += 1

        return {
            "candidate_count": len(task_pks),
            "published_count": published_count,
            "skipped_count": skipped_count,
            "failed_count": failed_count,
        }

    @staticmethod
    def _create_new_task(
        user: User,
        request: GenerateTaskCreateSchema,
        idempotency_key: str,
        request_hash: str,
        quote_receipt: GenerationQuoteReceipt,
        prepared_request: _PreparedGenerationRequest | None = None,
    ) -> GenerateTask:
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

            from .storage_lifecycle import lock_input_records
            lock_input_records(task)
            task = GenerationMapper.create_task(task)

            GenerateService._freeze_points(task)

        return task

    @staticmethod
    def _route_preserves_request(task, candidate):
        from applications.hidata_backend.hidata_common_backend.src.service.model_route_compatibility import route_preserves_request
        return route_preserves_request(task, candidate, GenerateService._build_aiend_payload)

    @staticmethod
    def _build_aiend_payload(task: GenerateTask) -> dict[str, Any]:
        """将持久化任务转换为经过模型能力过滤的 AIEND 请求。"""
        # Sign private input snapshots only at submission; a queued task's quote URL can expire.
        if any(item.get("private_showcase_remix") or item.get("private_open_object_key") for item in (task.input_files or [])):
            from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import (
                ShowcaseStorage,
            )

            task = SimpleNamespace(**{**vars(task), "model": getattr(task, "model", None)})
            task.input_files = [dict(item) for item in task.input_files]
            for item in task.input_files:
                if key := item.get("private_open_object_key"):
                    owned = FileMapper.get_user_file_by_id(task.user_id, item["id"])
                    if (not key.startswith(f"hidata_ai/users/{task.user_id}/")
                            or owned is None or owned.storage_path != key):
                        raise BusinessException("输入素材无权访问", 422)
                    item["public_url"] = ShowcaseStorage.build_access_url(key, public_endpoint=True,
                        **({"expires": timedelta(days=4)} if task.model.code == "dreamkey-seedance-2-5" else {}))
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
                item["public_url"] = ShowcaseStorage.build_access_url(
                    owned.storage_path
                )
        from applications.hidata_backend.hidata_common_backend.src.service.tencent_image_history import (
            build_history_payload,
        )

        return build_history_payload(task, build_generation_provider_payload)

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
        将AIEND生成结果保存到OSS，并创建status=0文件
        """
        if not source_url and not base64_content and verified_local_path is None:
            raise RuntimeError("生成结果缺少文件内容")

        route = (getattr(task, "result_summary", None) or {}).get("_provider_job", {}).get("route", {})
        legacy_open_key = getattr(task, "idempotency_key", None) or ""
        private = bool(route.get("open_published_route") or route.get("open_image_connection_id")
                       or re.fullmatch(r"open:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", legacy_open_key))
        options = {"private": True} if private else {}
        output_metadata = {"source": "ai_generation", "task_pk": task.id, "task_id": task.task_id, **(metadata or {})}
        if private:
            output_metadata["source"] = "open_platform"

        from . import open_local_storage
        local_output = private and open_local_storage.enabled()
        if local_output:
            output_metadata["hispeed_local"] = True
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
            # Record the destination before upload, so an interrupted transfer
            # remains attributable to its task and can be cleaned up.
            file_record = FileMapper.create_file(file_record)
            try:
                with verified_local_path.open("rb") as stream:
                    oss_util.upload_prepared_stream(
                        stream, prepared["key"], file_record.file_size, file_record.mime_type, **options
                    )
            except Exception:
                try:
                    oss_util.delete_object(prepared["key"])
                    FileMapper.delete_pending_file(
                        user_id=task.user_id, file_id=file_record.id
                    )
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
            if not base64_content:
                raise RuntimeError("生成结果缺少文件内容")
            upload_result = oss_util.upload_base64(
                content=base64_content,
                user_id=task.user_id,
                file_type=file_type,
                suffix=suffix,
                **options,
            )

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

        file_record = File(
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

        try:
            return FileMapper.create_file(file_record)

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
    ) -> File:
        """
        创建生成文件及任务输出记录
        """
        file_record = GenerateService._create_generated_file(
            task=task,
            file_type=file_type,
            suffix=suffix,
            source_url=source_url,
            base64_content=base64_content,
            metadata=metadata,
            verified_local_path=verified_local_path,
        )

        try:
            GenerationMapper.create_task_output(
                GenerateTaskOutput(
                    task=task,
                    user_id=task.user_id,
                    output_type=output_type,
                    file=file_record,
                    content=None,
                    metadata=metadata or {},
                    sort_order=sort_order,
                )
            )

        except Exception:
            try:
                remove_stored_file(file_record)

                FileMapper.delete_pending_file(
                    user_id=task.user_id, file_id=file_record.id
                )

            except Exception:
                pass

            raise

        return file_record

    @staticmethod
    def _save_aiend_outputs(
        task: GenerateTask, result: dict[str, Any], generated_files: list[File], *, music_tracks=None
    ) -> dict[str, Any]:
        """
        保存AIEND输出结果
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

            GenerationMapper.create_task_output(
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

                generated_files.append(file_record)

            summary = {
                "output_count": 1 if is_sticker else len(generated_files),
                "file_count": len(generated_files),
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

            if provider_task_id:
                affected = GenerationMapper.set_provider_task_id(
                    task_pk=task.id, provider_task_id=str(provider_task_id)
                )

                if affected != 1:
                    raise RuntimeError("保存供应商视频任务ID失败")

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
                    file_type="video", source_url=source_url, fallback_suffix="mov" if task.model.code == "dreamkey-seedance-2-5" and task.params.get("output_format") == "mov" else "mp4"
                )

                if task.model.code == "video-subtitle-erase":
                    from applications.hidata_backend.hidata_common_backend.src.service.subtitle_finalize_service import (
                        verified_subtitle_media,
                    )

                    with verified_subtitle_media(task, source_url) as (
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

                generated_files.append(video_file)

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

                generated_files.append(frame_file)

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
            normalized_usage["input_video_duration"] = input_video_duration
            normalized_usage["output_video_duration"] = output_video_duration
            summary = {
                "output_count": len(generated_files),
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
                    audio.get("format") or task.params.get("output_format") or "mp3"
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

                verified_path = None
                if music_tracks is not None:
                    verified_path, encoding = music_tracks[index]
                    source_url = base64_content = None
                    suffix = ".mp3"
                    metadata.update(encoding, format="mp3")

                audio_file = GenerateService._create_file_output(
                    task=task,
                    output_type="audio",
                    file_type="audio",
                    suffix=suffix,
                    sort_order=index,
                    source_url=source_url,
                    base64_content=base64_content,
                    metadata=metadata,
                    verified_local_path=verified_path,
                )

                generated_files.append(audio_file)

            summary = {
                "output_count": len(generated_files),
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
    def _cleanup_rolled_back_output_objects(generated_files: list[File]):
        """Delete only this attempt's OSS objects after its DB transaction rolls back."""
        for file_record in generated_files:
            try:
                remove_stored_file(file_record)
            except Exception:
                logger.warning(
                    "Rolled-back generated object needs storage lifecycle cleanup: file_id={}",
                    file_record.id,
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
    def _advance_routed_generation(task: GenerateTask):
        """Keep one public task/quote while durably trying each allowed route once."""
        from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import (
            select_fallback_model,
        )

        from applications.hidata_backend.hidata_common_backend.src.service.provider_result_checkpoint import compact_provider_result, restore_provider_result
        saved = (task.result_summary or {}).get("_provider_job") or {}
        if task.provider_task_id and not saved.get("provider_task_id"):
            saved = {**saved, "provider_task_id": task.provider_task_id}
        if saved.get("phase") == "completed":
            # Do not consult mutable connection credentials, re-poll, or switch
            # providers when restoring a paid receipt. Validate its original ID.
            provider = (saved.get("route") or {}).get("provider_code") or ""
            synchronous = saved.get("mode") == "synchronous" and not provider_family(task.task_type, provider)
            failures = saved.get("delivery_failures", 0)
            if (not isinstance(saved.get("result"), dict)
                    or type(failures) is not int or not 0 <= failures < GenerateService.DELIVERY_FAILURE_LIMIT
                    or (provider == "open_media_v1" and synchronous
                        and saved.get("provider_task_id") != "sync-" + task.task_id)):
                raise ProviderSubmissionUnknown({**saved, "reconciliation_manual_required": True})
            if saved.get("delivery_in_progress"):
                # A hard worker exit cannot run the exception handler. The
                # next owner accounts for the abandoned attempt before I/O.
                failures += 1
                if failures >= GenerateService.DELIVERY_FAILURE_LIMIT:
                    GenerateService._defer_completed_result(task)
                    return None
            saved = {**saved, "delivery_in_progress": True, "delivery_failures": failures}
            GenerationMapper.save_provider_job(
                task.id, saved, expected_started_at=task.started_at, open_timing=task.result_summary.get(TIMING_KEY),
            )
            task.result_summary = {**task.result_summary, "_provider_job": saved}
            result = restore_provider_result(saved["result"], user_id=task.user_id, task_id=task.id)
            try:
                action = checkpoint_action(
                    {**saved, "result": result}, synchronous=synchronous and provider != "open_media_v1",
                )
            except ProviderSubmissionUnknown:
                # Keep the compact checkpoint, even if the restored ID conflicts.
                raise ProviderSubmissionUnknown({**saved, "reconciliation_manual_required": True}) from None
            if action != "reuse":
                raise ProviderSubmissionUnknown({**saved, "reconciliation_manual_required": True})
            return result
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
                from applications.hidata_backend.hidata_common_backend.src.config.provider_timeout import job_poll_delay
                if saved.get("reconciliation_required") and job.get("phase") != "rejected":
                    job = {**job, "reconciliation_required": True,
                           "reconciliation_started_at": saved["reconciliation_started_at"]}
                delay = job_poll_delay(job)
                if job.get("reconciliation_required"):
                    delay = max(60, delay)
                if kwargs.get("defer"):
                    job = {**job, "next_poll_at": timezone.now().timestamp() + delay}
                if job.get("phase") == "submitting":
                    record_task_stage(task, "upstream_submit_started_at")
                if (job.get("provider_task_id") and not saved.get("provider_task_id")
                        and job.get("mode") != "synchronous"):
                    record_task_stage(task, "upstream_accepted_at")
                if job.get("phase") == "completed" and isinstance(job.get("result"), dict):
                    record_task_stage(task, "result_observed_at")
                    job = {**job, "delivery_in_progress": True}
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
                    try:
                        # State is durable before publishing; recovery handles a
                        # broker outage and the execution claim fences duplicates.
                        celery_client.publish_generation_task(task_pk=task.id, countdown=delay)
                    except CeleryClientError:
                        logger.warning("Provider poll awaits dispatch recovery: task_id={}", task.task_id)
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
                resuming = checkpoint_action(
                    saved, synchronous=not family,
                    asset_wait=route["provider_code"] == "rayix" and route["model_code"] == "rayix-seedance-2-0",
                ) != "submit"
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
                exc.job = {**exc.job, "route": route}
                if saved.get("reconciliation_required"):
                    exc.job.update(reconciliation_required=True,
                                   reconciliation_started_at=saved.get("reconciliation_started_at") or timezone.now().isoformat())
                raise
            except AiendClientError as exc:
                from applications.hidata_backend.hidata_common_backend.src.service.provider_failover_policy import is_terminal_provider_failure
                # Rejecting a new submission differs from failing to look up
                # an existing job. Never release a hold on an ambiguous 5xx.
                refused = (
                    saved.get("phase") == "submitting"
                    and not (task.provider_task_id or saved.get("provider_task_id"))
                    and (exc.status_code in REJECTED_SUBMISSION_STATUSES
                         or (exc.submission_rejected and route["provider_code"] in {"open_media_v1", "openai_images_v1"}))
                )
                if (not refused and (exc.status_code != 422 or str(exc.error_code).endswith("_CONFIGURATION"))
                        and GenerateService._retain_hispeed_reservation(task)):
                    # A transport/configuration error does not prove a paid job failed.
                    return None
                if GenerateService._is_hispeed_job(saved) or route["provider_code"] == "openai_images_v1" or is_terminal_provider_failure(exc):
                    # Input/content failures cannot be resolved by resubmitting
                    # the same paid request through another supplier.
                    # Keep channel attribution for rejected jobs without retaining the entire receipt.
                    channel = (saved.get("provider_state") or {}).get("seedance_channel")
                    persist({"phase": "rejected", "error_code": exc.error_code,
                             **({"provider_state": {"seedance_channel": channel}}
                                if channel in ("osprey", "dreamkey") else {}),
                             "provider_task_id": saved.get("provider_task_id"),
                             "error_message": exc.message[:500], "status_code": exc.status_code})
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
        return bool(route.get("open_published_route") or route.get("open_image_connection_id")
                    or route.get("open_media_connection_id"))

    @staticmethod
    def _retain_hispeed_reservation(task: GenerateTask) -> bool:
        """Unknown local failures cannot refund a request that may already be paid."""
        saved = (task.result_summary or {}).get("_provider_job") or {}
        if not GenerateService._is_hispeed_job(saved):
            return False
        provider_id = saved.get("provider_task_id") or task.provider_task_id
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
    def _reconciliation_expired(job: dict) -> bool:
        if not job.get("reconciliation_required") or "reconciliation_started_at" not in job:
            return False
        try:
            started = datetime.fromisoformat(job["reconciliation_started_at"])
            elapsed = timezone.now() - started
        except (TypeError, ValueError, OverflowError):
            return True
        return elapsed >= GenerateService.RECONCILIATION_WINDOW

    @staticmethod
    def _defer_completed_result(task: GenerateTask) -> None:
        """Retry only local delivery. Reconciliation polling has a separate budget."""
        job = dict((task.result_summary or {}).get("_provider_job") or {})
        if job.get("phase") != "completed":
            return
        job["provider_task_id"] = job.get("provider_task_id") or task.provider_task_id
        job.pop("delivery_in_progress", None)
        previous = job.get("delivery_failures", 0)
        failures = (previous + 1 if type(previous) is int and 0 <= previous < GenerateService.DELIVERY_FAILURE_LIMIT
                    else GenerateService.DELIVERY_FAILURE_LIMIT)
        job["delivery_failures"] = failures
        if GenerateService._is_hispeed_job(job):
            job.update(
                reconciliation_required=True, reconciliation_manual_required=False,
                reconciliation_started_at=job.get("reconciliation_started_at") or timezone.now().isoformat(),
            )
        if failures < GenerateService.DELIVERY_FAILURE_LIMIT and isinstance(job.get("result"), dict):
            delay = min(900, 60 * 2 ** (failures - 1))
            job["next_poll_at"] = timezone.now().timestamp() + delay
        else:
            job.pop("next_poll_at", None)
            job.update(
                reconciliation_required=True, reconciliation_manual_required=True,
                reconciliation_started_at=job.get("reconciliation_started_at") or timezone.now().isoformat(),
            )
        try:
            GenerationMapper.save_provider_job(
                task.id, job, defer=True, expected_started_at=task.started_at,
                open_timing=task.result_summary.get(TIMING_KEY),
            )
        except ProviderExecutionLost:
            # A committed settlement or a newer worker already owns the outcome.
            return
        if job.get("reconciliation_manual_required"):
            logger.error("Paid result needs reconciliation: task_id={}, delivery_failures={}", task.task_id, failures)

    @staticmethod
    def execute_task(task_pk: int, *, celery_task_id: str | None = None):
        """Process one delivery under the database execution claim."""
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
                celery_task_id=celery_task_id,
            )

            if affected_rows != 1:
                return

            task = GenerationMapper.get_task_by_id(task_pk)

            if not task:
                raise RuntimeError("领取成功后未查询到生成任务")

            if task.started_at != claim_started_at:
                return

            record_task_stage(task, "worker_started_at")

            generated_files: list[File] = []
            durable_result_received = False
            commit_started = False
            music_workspace = None
            music_tracks = None

            try:
                saved_job = (task.result_summary or {}).get("_provider_job") or {}
                # A blob restore can fail before the provider step returns.
                durable_result_received = saved_job.get("phase") == "completed"
                if (task.provider_task_id and saved_job.get("provider_task_id")
                        and task.provider_task_id != saved_job["provider_task_id"]):
                    # Preserve both identifiers for an operator. Do not poll
                    # either, overwrite one with the other or settle a result.
                    raise ProviderSubmissionUnknown({
                        **saved_job, "conflicting_checkpoint_id": saved_job["provider_task_id"],
                        "provider_task_id": task.provider_task_id, "reconciliation_manual_required": True,
                    })
                submitted_at = getattr(task, "submitted_at", None)
                timeout_seconds = int(settings.GENERATION_TASK_TIMEOUT_SECONDS or 2700)
                from applications.hidata_backend.hidata_common_backend.src.config.provider_timeout import job_completion_timeout
                timeout_seconds = job_completion_timeout(task.model.code, timeout_seconds)
                if (
                    (task.provider_task_id or saved_job.get("provider_task_id"))
                    and not durable_result_received
                    and not isinstance(saved_job.get("result"), dict)
                    and submitted_at is not None
                    and (timezone.now() - submitted_at).total_seconds() >= timeout_seconds
                ):
                    # started_at is the execution fence and changes on every
                    # claim. Only the original submission can bound total wait.
                    if GenerateService._is_hispeed_job(saved_job):
                        # A local deadline is not a supplier failure receipt. Keep
                        # the original paid job and reservation until reconciliation.
                        if GenerateService._reconciliation_expired(saved_job):
                            manual = {**saved_job, "reconciliation_manual_required": True,
                                      "provider_task_id": saved_job.get("provider_task_id") or task.provider_task_id}
                            manual.pop("next_poll_at", None)
                            raise ProviderSubmissionUnknown(manual)
                        saved_job = {**saved_job, "provider_task_id": (
                            saved_job.get("provider_task_id") or task.provider_task_id),
                            "reconciliation_required": True,
                            "reconciliation_started_at": saved_job.get("reconciliation_started_at") or timezone.now().isoformat()}
                        GenerationMapper.save_provider_job(
                            task.id, saved_job, expected_started_at=task.started_at,
                            **({"open_timing": task.result_summary[TIMING_KEY]} if TIMING_KEY in task.result_summary else {}),
                        )
                        task.result_summary = {**task.result_summary, "_provider_job": saved_job}
                    else:
                        GenerateService._mark_task_failed(
                            task=task,
                            error_code="PROVIDER_TASK_TIMEOUT",
                            error_message=(
                                f"供应商在任务提交后 {timeout_seconds} 秒内未返回可用结果，"
                                "本次任务已超时结束，平台已停止自动轮询，请联系支持核对。"
                            ),
                        )
                        return
                # The settlement transaction below holds the ownership row lock.
                # Stop heartbeats first to avoid competing with that transaction.
                with execution_heartbeat(task.id, task.started_at, time_limit=int(settings.CELERY_TASK_TIME_LIMIT)):
                    result = GenerateService._advance_routed_generation(task)
                    if result is None:
                        return
                    durable_result_received = True
                    target = (saved_job.get("route") or {}).get("music_mp3")
                    if target and task.task_type == "text_to_audio":
                        # Encode under the heartbeat, outside settlement locks.
                        # Recovery reuses the original paid provider result.
                        from .open_music_encoding import prepare_tracks
                        music_workspace = TemporaryDirectory(prefix="hispeed-music-")
                        music_tracks = prepare_tracks(result, target, music_workspace.name)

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

                # Fence the local persistence attempt before creating output rows.
                # Keeping output rows and settlement in one DB transaction means a
                # local retry cannot append the previous partial output collection.
                with transaction.atomic():
                    if not GenerationMapper.lock_execution_claim(
                        task.id, task.started_at
                    ):
                        logger.warning(
                            "Stale execution cannot settle task_id={}", task.task_id
                        )
                        return
                    GenerationMapper.delete_task_outputs(
                        task_pk=task.id, user_id=task.user_id
                    )
                    result_summary = GenerateService._save_aiend_outputs(
                        task=task, result=result, generated_files=generated_files,
                        **({"music_tracks": music_tracks} if music_tracks is not None else {}),
                    )
                    record_task_stage(task, "output_persisted_at")
                    pricing_settlement = PricingService.calculate_settlement(
                        pricing_snapshot=(task.pricing_snapshot or {}),
                        usage=result_summary,
                    )

                    settlement_snapshot = pricing_settlement.pricing_snapshot

                    for file_record in generated_files:
                        affected = FileMapper.mark_file_uploaded(
                            user_id=task.user_id, file_id=file_record.id
                        )

                        if affected != 1:
                            raise RuntimeError("更新生成文件状态失败")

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
                    # A lost COMMIT acknowledgement or an on_commit exception can
                    # follow a successful write. Only compensate a known rollback.
                    commit_started = True

                if TIMING_KEY in result_summary:
                    logger.info("Open platform task stages: task_id={}, timing={}", task.task_id, result_summary[TIMING_KEY])

            except ProviderExecutionLost:
                logger.warning("Stopped stale provider execution: task_id={}", task.task_id)
                return

            except AiendClientError as exc:
                close_old_connections()
                if durable_result_received:
                    if not commit_started:
                        GenerateService._cleanup_rolled_back_output_objects(generated_files)
                    GenerateService._defer_completed_result(task)
                    logger.warning(
                        "Provider already completed; retain result for local recovery: task_id={}",
                        task.task_id,
                    )
                    return

                saved_job = (task.result_summary or {}).get("_provider_job") or {}
                if ((exc.status_code != 422 or str(exc.error_code).endswith("_CONFIGURATION")
                     or saved_job.get("phase") == "completed" or isinstance(saved_job.get("result"), dict))
                        and GenerateService._retain_hispeed_reservation(task)):
                    return

                GenerateService._cleanup_failed_outputs(
                    task=task, generated_files=generated_files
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
                    exc.job.get("reconciliation_manual_required") is True
                    or (GenerateService._is_hispeed_job(exc.job)
                        and not exc.job.get("provider_task_id")
                        and not isinstance(exc.job.get("result"), dict))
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
                try:
                    GenerationMapper.save_provider_job(
                        task.id, exc.job, unknown=True, expected_started_at=task.started_at,
                        defer=bool(manual_reconciliation),
                        **({"open_timing": task.result_summary[TIMING_KEY]} if TIMING_KEY in task.result_summary else {})
                    )
                    task.result_summary = {
                        "_provider_job": exc.job,
                        **({TIMING_KEY: task.result_summary[TIMING_KEY]} if TIMING_KEY in task.result_summary else {}),
                    }
                except ProviderExecutionLost:
                    logger.warning("Stopped stale provider reconciliation: task_id={}", task.task_id)
                    return
                if manual_reconciliation:
                    logger.warning("Provider checkpoint awaits manual reconciliation: task_id={}", task.task_id)
                    return
                if not exc.job.get("provider_task_id") and not isinstance(
                    exc.job.get("result"), dict
                ):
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
                logger.warning(
                    "Provider submission requires reconciliation: task_id={}",
                    task.task_id,
                )
            except Exception as exc:
                close_old_connections()

                if durable_result_received:
                    if not commit_started:
                        GenerateService._cleanup_rolled_back_output_objects(generated_files)
                    GenerateService._defer_completed_result(task)
                    # The completed response is already checkpointed. Recovery
                    # must reuse it; local OSS/DB/settlement errors are not proof
                    # that the paid provider request failed.
                    logger.error(
                        "Check result delivery: task_id={}, commit_started={}, error_type={}",
                        task.task_id, commit_started, type(exc).__name__,
                    )
                    return

                if GenerateService._retain_hispeed_reservation(task):
                    logger.exception("HiSpeed supplier reconciliation awaits recovery: task_id={}", task.task_id)
                    return

                logger.exception(
                    "Generation task execution failed: task_pk={}, task_id={}, model_code={}",
                    task.id,
                    task.task_id,
                    task.model.code if task.model else None,
                )

                GenerateService._cleanup_failed_outputs(
                    task=task, generated_files=generated_files
                )

                GenerateService._mark_task_failed(
                    task=task,
                    error_code="GENERATION_ERROR",
                    error_message="生成任务执行失败",
                )
            finally:
                if music_workspace is not None:
                    music_workspace.cleanup()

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
