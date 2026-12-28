from typing import Any

from django.db.models import (
    Q,
    QuerySet,
)
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
    UserAsset,
)


class AssetMapper:
    """
    用户作品资产数据访问层
    """

    ALLOWED_UPDATE_FIELDS = {
        "title",
        "description",
        "visibility",
    }

    @staticmethod
    def get_or_create_generated_asset(
        user_id: int,
        task_pk: int,
        output_id: int,
        file_id: int | None,
        asset_type: str,
        title: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> tuple[UserAsset, bool]:
        """
        根据生成结果创建用户作品。

        output_id具有部分唯一索引，
        因此同一生成结果只会创建一个作品，
        可以安全用于任务重试和幂等处理。
        """
        return UserAsset.objects.get_or_create(
            output_id=output_id,
            defaults={
                "user_id": user_id,
                "task_id": task_pk,
                "file_id": file_id,
                "asset_type": asset_type,
                "title": title,
                "visibility": "private",
                "metadata": metadata or {},
                "status": 1,
            },
        )

    @staticmethod
    def get_asset_by_output_id(output_id: int):
        """
        根据生成结果ID查询作品。

        仅供服务内部使用。
        """
        return (
            UserAsset.objects.select_related(
                "task",
                "output",
                "file",
            )
            .filter(output_id=output_id)
            .first()
        )

    @staticmethod
    def get_user_asset_by_id(user_id: int, asset_id: int):
        """
        查询当前用户的正常作品。

        必须同时匹配user_id，
        防止越权查询其他用户作品。
        """
        return (
            UserAsset.objects.select_related(
                "task",
                "output",
                "file",
            )
            .filter(id=asset_id, user_id=user_id, status=1)
            .first()
        )

    @staticmethod
    def _build_user_asset_queryset(
        user_id: int,
        asset_type: str | None = None,
        visibility: str | None = None,
        keyword: str | None = None,
    ) -> QuerySet:
        """
        构建当前用户作品查询条件
        """
        queryset = UserAsset.objects.select_related(
            "task",
            "output",
            "file",
        ).filter(user_id=user_id, status=1)

        if asset_type:
            queryset = queryset.filter(asset_type=asset_type)

        if visibility:
            queryset = queryset.filter(visibility=visibility)

        if keyword:
            keyword = keyword.strip()

            if keyword:
                queryset = queryset.filter(
                    Q(title__icontains=keyword) | Q(description__icontains=keyword)
                )

        return queryset

    @staticmethod
    def list_user_assets(
        user_id: int,
        asset_type: str | None = None,
        visibility: str | None = None,
        keyword: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ):
        """
        分页查询当前用户作品
        """
        queryset = AssetMapper._build_user_asset_queryset(
            user_id=user_id,
            asset_type=asset_type,
            visibility=visibility,
            keyword=keyword,
        )

        return queryset.order_by(
            "-created_at",
            "-id",
        )[offset : offset + limit]

    @staticmethod
    def count_user_assets(
        user_id: int,
        asset_type: str | None = None,
        visibility: str | None = None,
        keyword: str | None = None,
    ) -> int:
        """
        查询当前用户作品总数
        """
        queryset = AssetMapper._build_user_asset_queryset(
            user_id=user_id,
            asset_type=asset_type,
            visibility=visibility,
            keyword=keyword,
        )

        return queryset.count()

    @staticmethod
    def update_user_asset(
        user_id: int, asset_id: int, update_data: dict[str, Any]
    ) -> int:
        """
        修改当前用户正常作品。

        返回受影响的记录数量。
        """
        unsupported_fields = set(update_data) - AssetMapper.ALLOWED_UPDATE_FIELDS

        if unsupported_fields:
            field_names = ", ".join(sorted(unsupported_fields))

            raise ValueError(f"不允许修改作品字段：{field_names}")

        if not update_data:
            return 0

        return UserAsset.objects.filter(id=asset_id, user_id=user_id, status=1).update(
            **update_data, updated_at=timezone.now()
        )

    @staticmethod
    def soft_delete_user_asset(user_id: int, asset_id: int) -> int:
        """
        软删除当前用户正常作品。

        只删除作品库记录，
        不删除关联生成任务、输出记录和OSS文件。
        """
        return UserAsset.objects.filter(id=asset_id, user_id=user_id, status=1).update(
            status=2, updated_at=timezone.now()
        )
