from __future__ import annotations

from django.db import transaction

from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
    UserAsset,
)


class ContentManageService:
    @staticmethod
    @transaction.atomic
    def set_assets_visibility(task_id: str, visible: bool) -> int:
        """按任务把其生成资产的可见性置为 public/private，返回影响条数。"""
        value = "public" if visible else "private"
        return UserAsset.objects.filter(task__task_id=task_id).update(visibility=value)

    @staticmethod
    @transaction.atomic
    def delete_assets_by_task(task_id: str) -> int:
        """按任务软删其生成的用户作品（status 1->2），返回影响条数。"""
        return UserAsset.objects.filter(task__task_id=task_id, status=1).update(
            status=2
        )

    # ================= 统计看板（只读聚合） =================
