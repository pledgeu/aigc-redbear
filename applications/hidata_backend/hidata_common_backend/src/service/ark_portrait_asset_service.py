from collections.abc import Callable
from pathlib import Path

from fastapi import UploadFile

from applications.hidata_backend.hidata_common_backend.src.config.ark_asset_aiend_client import (
    ArkAssetAiendClient,
    ArkAssetAiendClientError,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.ark_portrait_asset_mapper import (
    ArkPortraitAssetMapper,
)
from applications.hidata_backend.hidata_common_backend.src.model.ark_assets_model import (
    ArkPortraitAsset,
)
from applications.hidata_backend.hidata_common_backend.src.schema.ark_portrait_asset_schema import (
    ArkPortraitAssetPageResponse,
    ArkPortraitAssetResponse,
    ArkPortraitAssetUploadResponse,
)
from applications.hidata_backend.hidata_common_backend.src.service.files_service import (
    FileService,
)
from applications.hidata_backend.hidata_common_backend.src.utils.ark_portrait_asset_naming import (
    build_idempotency_key,
    generate_recovery_key,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


class ArkPortraitAssetService:
    """用户图片上传至远端虚拟人像资产组的主流程。"""

    ALLOWED_IMAGE_MIME_TYPES = {
        "image/jpeg",
        "image/png",
        "image/webp",
        "image/gif",
    }
    UNCERTAIN_SUBMISSION_ERROR_CODES = {
        "AIEND_ARK_ASSET_READ_TIMEOUT",
        "AIEND_ARK_ASSET_CONNECTION_ERROR",
        "AIEND_ARK_ASSET_REQUEST_ERROR",
    }
    REMOTE_STATUS_MAP = {
        "Active": ArkPortraitAsset.Status.ACTIVE,
        "Processing": ArkPortraitAsset.Status.PROCESSING,
        "Failed": ArkPortraitAsset.Status.FAILED,
    }
    SUPPORTED_PROVIDER_CODES = {"volcengine", "oasis", "ecloud", "rayix"}

    def __init__(
        self,
        *,
        file_service: type[FileService] = FileService,
        mapper: type[ArkPortraitAssetMapper] = ArkPortraitAssetMapper,
        aiend_client_factory: Callable[[], ArkAssetAiendClient] = (ArkAssetAiendClient),
    ) -> None:
        self.file_service = file_service
        self.mapper = mapper
        self.aiend_client_factory = aiend_client_factory

    @classmethod
    def _validate_image_upload(cls, upload_file: UploadFile) -> None:
        mime_type = (upload_file.content_type or "").strip().lower()

        if mime_type not in cls.ALLOWED_IMAGE_MIME_TYPES:
            raise BusinessException(
                message="虚拟人像素材仅支持JPG、PNG、WebP或GIF图片",
                status_code=415,
            )

    @staticmethod
    def _resolve_display_name(display_name: str | None, original_name: str) -> str:
        normalized = (display_name or "").strip()

        if not normalized:
            normalized = Path(original_name).stem.strip()

        if not normalized:
            normalized = "人像素材"

        if len(normalized) > 100:
            raise BusinessException(
                message="素材名称不能超过100个字符", status_code=422
            )

        return normalized

    @classmethod
    def _resolve_provider_code(cls, record: ArkPortraitAsset) -> str:
        provider_code = str(record.provider_account.provider or "").strip().lower()

        if provider_code not in cls.SUPPORTED_PROVIDER_CODES:
            raise BusinessException(
                message="虚拟人像素材提供方配置不正确",
                status_code=500,
            )

        return provider_code

    @classmethod
    def _normalize_provider_code(cls, provider_code: str) -> str:
        normalized = provider_code.strip().lower()

        if normalized not in cls.SUPPORTED_PROVIDER_CODES:
            raise BusinessException(
                message="不支持的虚拟人像素材提供方",
                status_code=422,
            )

        return normalized

    def upload(
        self,
        *,
        user_id: int,
        upload_file: UploadFile,
        display_name: str | None = None,
        provider_code: str = "volcengine",
    ) -> ArkPortraitAssetUploadResponse:
        from applications.hidata_backend.shared.providers import hispeed
        if hispeed.uses_hispeed_catalog():
            raise BusinessException("当前应用未开通该人像素材服务", 503)
        self._validate_image_upload(upload_file)
        normalized_provider_code = self._normalize_provider_code(provider_code)

        file_result = self.file_service.upload_file(
            user_id=user_id,
            upload_file=upload_file,
            extra_metadata={"purpose": "ark_virtual_portrait"},
        )

        if (
            file_result.file_type != "image"
            or not file_result.public_url
            or not file_result.checksum
        ):
            raise BusinessException(
                message="上传后的图片文件信息不完整",
                status_code=500,
            )

        source_url = file_result.public_url
        if source_url == FileService.build_client_access_url(file_result):
            from ..mapper.files_mapper import FileMapper
            owned = FileMapper.get_user_file_by_id(user_id=user_id, file_id=file_result.id)
            if owned is None:
                raise BusinessException("人像素材不存在或已不可用", status_code=404)
            source_url = FileService.build_access_url(owned)

        resolved_display_name = self._resolve_display_name(
            display_name,
            file_result.original_name or file_result.file_name,
        )
        recovery_key = generate_recovery_key()
        record = self.mapper.reserve_virtual_group_and_create(
            user_id=user_id,
            file_id=file_result.id,
            recovery_key=recovery_key,
            idempotency_key=build_idempotency_key(recovery_key),
            display_name=resolved_display_name,
            source_checksum=file_result.checksum,
            provider_code=normalized_provider_code,
        )

        if record is None:
            raise BusinessException(
                message="当前没有可用的虚拟人像资产组",
                status_code=503,
            )

        provider_code = self._resolve_provider_code(record)

        if provider_code != normalized_provider_code:
            raise BusinessException(
                message="虚拟人像资产组提供方与请求不一致",
                status_code=500,
            )

        payload = {
            "provider_code": provider_code,
            "group_id": record.group_record.group_id,
            "source_url": source_url,
            "name": record.provider_asset_name,
            "project_name": record.provider_account.project_name,
        }

        try:
            result = self.aiend_client_factory().create_asset(payload)
        except ArkAssetAiendClientError as exc:
            if exc.error_code in self.UNCERTAIN_SUBMISSION_ERROR_CODES:
                self.mapper.mark_submission_uncertain(
                    record.id,
                    exc.error_code,
                    exc.message,
                )
            else:
                self.mapper.mark_failed(record.id, exc.error_code, exc.message)

            raise BusinessException(
                message=exc.message,
                status_code=exc.status_code,
            ) from exc

        affected_rows = self.mapper.mark_processing(record.id, result["asset_id"])

        if affected_rows != 1:
            raise BusinessException(
                message="保存远端素材受理结果失败",
                status_code=500,
            )

        return ArkPortraitAssetUploadResponse(
            id=record.id,
            provider_code=provider_code,
            file_id=file_result.id,
            asset_id=result["asset_id"],
            group_id=record.group_record.group_id,
            display_name=record.display_name,
            status="PROCESSING",
        )

    @staticmethod
    def _build_response(record: ArkPortraitAsset) -> ArkPortraitAssetResponse:
        source_file = record.source_file

        return ArkPortraitAssetResponse(
            id=record.id,
            provider_code=ArkPortraitAssetService._resolve_provider_code(record),
            file_id=record.source_file_id,
            asset_id=record.asset_id,
            group_id=record.group_record.group_id,
            display_name=record.display_name,
            status=record.status,
            source_url=FileService.response_url(source_file) if source_file is not None else None,
            error_code=record.last_error_code,
            error_message=record.last_error_message,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )

    def list_user_assets(
        self,
        *,
        user_id: int,
        provider_code: str,
        status: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> ArkPortraitAssetPageResponse:
        if status is not None and status not in ArkPortraitAsset.Status.values:
            raise BusinessException(message="人像素材状态不正确", status_code=422)

        normalized_provider_code = self._normalize_provider_code(provider_code)

        records, total = self.mapper.list_user_assets(
            user_id=user_id,
            provider_code=normalized_provider_code,
            status=status,
            offset=offset,
            limit=limit,
        )

        return ArkPortraitAssetPageResponse(
            items=[self._build_response(record) for record in records],
            total=total,
            offset=offset,
            limit=limit,
        )

    def _fetch_remote_state(self, record: ArkPortraitAsset) -> dict:
        client = self.aiend_client_factory()
        project_name = record.provider_account.project_name
        provider_code = self._resolve_provider_code(record)

        if record.asset_id:
            return client.get_asset(record.asset_id, project_name, provider_code)

        matches = client.search_assets(
            {
                "provider_code": provider_code,
                "group_id": record.group_record.group_id,
                "name": record.provider_asset_name,
                "project_name": project_name,
            }
        )
        exact_matches = [
            item
            for item in matches
            if item["group_id"] == record.group_record.group_id
            and item["name"] == record.provider_asset_name
        ]

        if len(exact_matches) > 1:
            raise BusinessException(
                message="远端素材服务返回了重复的恢复素材",
                status_code=502,
            )

        return exact_matches[0] if exact_matches else {}

    def get_user_asset(
        self,
        *,
        user_id: int,
        record_id: int,
        provider_code: str,
        refresh: bool = True,
    ) -> ArkPortraitAssetResponse:
        normalized_provider_code = self._normalize_provider_code(provider_code)
        record = self.mapper.get_user_asset(
            user_id,
            record_id,
            normalized_provider_code,
        )

        if record is None:
            raise BusinessException(message="人像素材不存在", status_code=404)

        from applications.hidata_backend.shared.providers import hispeed
        if refresh and not hispeed.uses_hispeed_catalog() and record.status in {
            ArkPortraitAsset.Status.UPLOADING,
            ArkPortraitAsset.Status.PROCESSING,
        }:
            try:
                remote = self._fetch_remote_state(record)
            except ArkAssetAiendClientError as exc:
                raise BusinessException(
                    message=exc.message,
                    status_code=exc.status_code,
                ) from exc

            if not remote:
                self.mapper.mark_recovery_checked(user_id, record.id)
            else:
                if (
                    remote["group_id"] != record.group_record.group_id
                    or remote["name"] != record.provider_asset_name
                    or remote["asset_type"] != "Image"
                ):
                    raise BusinessException(
                        message="远端素材身份与本地记录不一致",
                        status_code=502,
                    )

                affected_rows = self.mapper.apply_remote_state(
                    user_id=user_id,
                    record_id=record.id,
                    asset_id=remote["asset_id"],
                    status=self.REMOTE_STATUS_MAP[remote["status"]],
                    error_code=remote.get("error_code"),
                    error_message=remote.get("error_message"),
                )

                if affected_rows != 1:
                    raise BusinessException(
                        message="同步远端素材状态失败",
                        status_code=409,
                    )

            record = self.mapper.get_user_asset(
                user_id,
                record.id,
                normalized_provider_code,
            )

            if record is None:
                raise BusinessException(message="人像素材不存在", status_code=404)

        return self._build_response(record)


ark_portrait_asset_service = ArkPortraitAssetService()
