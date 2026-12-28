from django.db import transaction
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.model.ark_assets_model import (
    ArkAssetGroup,
    ArkPortraitAsset,
    ArkProviderAccount,
)
from applications.hidata_backend.hidata_common_backend.src.utils.ark_portrait_asset_naming import (
    build_provider_asset_name,
)


class ArkPortraitAssetMapper:
    """已有方舟人像资产表的数据访问层。"""

    RESERVED_STATUSES = (
        ArkPortraitAsset.Status.PENDING,
        ArkPortraitAsset.Status.UPLOADING,
        ArkPortraitAsset.Status.PROCESSING,
        ArkPortraitAsset.Status.ACTIVE,
        ArkPortraitAsset.Status.DELETING,
    )

    @staticmethod
    def reserve_virtual_group_and_create(
        *,
        user_id: int,
        file_id: int,
        recovery_key: str,
        idempotency_key: str,
        display_name: str,
        source_checksum: str,
        provider_code: str,
    ) -> ArkPortraitAsset | None:
        """锁定共享组并创建UPLOADING记录；不在事务中调用外部服务。"""
        with transaction.atomic():
            groups = (
                ArkAssetGroup.objects.select_for_update()
                .select_related("provider_account")
                .filter(
                    provider_account__status=ArkProviderAccount.Status.ACTIVE,
                    provider_account__provider=provider_code,
                    group_type=ArkAssetGroup.GroupType.VIRTUAL_PORTRAIT,
                    allocation_mode=ArkAssetGroup.AllocationMode.POOLED,
                    status=ArkAssetGroup.Status.ACTIVE,
                    deleted_at__isnull=True,
                )
                .order_by("asset_count", "id")
            )

            for group in groups:
                local_reserved = ArkPortraitAsset.objects.filter(
                    group_record_id=group.id,
                    status__in=ArkPortraitAssetMapper.RESERVED_STATUSES,
                    deleted_at__isnull=True,
                ).count()
                effective_used = max(group.asset_count, local_reserved)

                if (
                    group.soft_asset_limit is not None
                    and effective_used >= group.soft_asset_limit
                ):
                    continue

                provider_asset_name = build_provider_asset_name(
                    environment_code=group.provider_account.environment_code,
                    portrait_kind="virtual",
                    recovery_key=recovery_key,
                    source_checksum=source_checksum,
                    owner_user_id=user_id,
                    visibility="private",
                )

                return ArkPortraitAsset.objects.create(
                    provider_account_id=group.provider_account_id,
                    environment_code=group.provider_account.environment_code,
                    group_record_id=group.id,
                    owner_user_id=user_id,
                    source_file_id=file_id,
                    recovery_key=recovery_key,
                    idempotency_key=idempotency_key,
                    display_name=display_name,
                    provider_asset_name=provider_asset_name,
                    portrait_kind=ArkPortraitAsset.PortraitKind.VIRTUAL,
                    asset_type=ArkPortraitAsset.AssetType.IMAGE,
                    visibility=ArkPortraitAsset.Visibility.PRIVATE,
                    status=ArkPortraitAsset.Status.UPLOADING,
                    source_checksum=source_checksum,
                    attempt_count=1,
                    metadata={"submission_source": "user_upload"},
                )

        return None

    @staticmethod
    def mark_processing(record_id: int, asset_id: str) -> int:
        return ArkPortraitAsset.objects.filter(
            id=record_id,
            status=ArkPortraitAsset.Status.UPLOADING,
        ).update(
            asset_id=asset_id,
            status=ArkPortraitAsset.Status.PROCESSING,
            last_error_code=None,
            last_error_message=None,
        )

    @staticmethod
    def mark_failed(record_id: int, error_code: str, error_message: str) -> int:
        return ArkPortraitAsset.objects.filter(
            id=record_id,
            status=ArkPortraitAsset.Status.UPLOADING,
        ).update(
            status=ArkPortraitAsset.Status.FAILED,
            last_error_code=error_code[:100],
            last_error_message=error_message[:2000],
        )

    @staticmethod
    def mark_submission_uncertain(
        record_id: int,
        error_code: str,
        error_message: str,
    ) -> int:
        """保留UPLOADING状态，避免对可能已成功的非幂等请求重复提交。"""
        return ArkPortraitAsset.objects.filter(
            id=record_id,
            status=ArkPortraitAsset.Status.UPLOADING,
        ).update(
            last_error_code=error_code[:100],
            last_error_message=error_message[:2000],
        )

    @staticmethod
    def get_user_asset(
        user_id: int,
        record_id: int,
        provider_code: str,
    ) -> ArkPortraitAsset | None:
        return (
            ArkPortraitAsset.objects.select_related(
                "provider_account",
                "group_record",
                "source_file",
            )
            .filter(
                id=record_id,
                owner_user_id=user_id,
                provider_account__provider=provider_code,
                deleted_at__isnull=True,
            )
            .first()
        )

    @staticmethod
    def get_user_active_assets(
        user_id: int,
        record_ids: list[int],
        provider_code: str,
    ) -> list[ArkPortraitAsset]:
        """批量读取当前用户可用于生成任务的已生效人像素材。"""
        if not record_ids:
            return []

        return list(
            ArkPortraitAsset.objects.select_related(
                "provider_account",
                "source_file",
            ).filter(
                id__in=record_ids,
                owner_user_id=user_id,
                provider_account__provider=provider_code,
                source_file_id__isnull=False,
                asset_id__isnull=False,
                status=ArkPortraitAsset.Status.ACTIVE,
                deleted_at__isnull=True,
            )
        )

    @staticmethod
    def list_user_assets(
        *,
        user_id: int,
        provider_code: str,
        status: str | None,
        offset: int,
        limit: int,
    ) -> tuple[list[ArkPortraitAsset], int]:
        queryset = ArkPortraitAsset.objects.select_related(
            "provider_account",
            "group_record",
            "source_file",
        ).filter(
            owner_user_id=user_id,
            provider_account__provider=provider_code,
            deleted_at__isnull=True,
        )

        if status is not None:
            queryset = queryset.filter(status=status)

        total = queryset.count()
        items = list(queryset.order_by("-created_at", "-id")[offset : offset + limit])

        return items, total

    @staticmethod
    def apply_remote_state(
        *,
        user_id: int,
        record_id: int,
        asset_id: str,
        status: str,
        error_code: str | None,
        error_message: str | None,
    ) -> int:
        update_fields = {
            "asset_id": asset_id,
            "status": status,
            "last_synced_at": timezone.now(),
            "last_error_code": error_code[:100] if error_code else None,
            "last_error_message": error_message[:2000] if error_message else None,
        }

        return ArkPortraitAsset.objects.filter(
            id=record_id,
            owner_user_id=user_id,
            status__in=(
                ArkPortraitAsset.Status.UPLOADING,
                ArkPortraitAsset.Status.PROCESSING,
            ),
            deleted_at__isnull=True,
        ).update(**update_fields)

    @staticmethod
    def mark_recovery_checked(user_id: int, record_id: int) -> int:
        return ArkPortraitAsset.objects.filter(
            id=record_id,
            owner_user_id=user_id,
            status=ArkPortraitAsset.Status.UPLOADING,
            asset_id__isnull=True,
            deleted_at__isnull=True,
        ).update(last_synced_at=timezone.now())
