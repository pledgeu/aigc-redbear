from applications.hidata_backend.hidata_common_backend.src.model.files_model import (
    File,
)


class FileMapper:
    """
    用户文件数据访问层

    文件状态：
    0 上传中
    1 正常
    2 删除
    """

    @staticmethod
    def create_file(file_record: File) -> File:
        """
        创建文件元数据记录
        """
        from applications.hidata_backend.hidata_common_backend.src.service.storage_quota_service import (
            save_new_file,
        )

        return save_new_file(file_record)

    @staticmethod
    def create_uploaded_file(**values) -> File:
        """Register a newly uploaded object, cleaning it if quota reservation fails."""
        from loguru import logger
        from applications.hidata_backend.hidata_common_backend.src.utils.oss_util import OssUtil

        try:
            return FileMapper.create_file(File(**values))
        except Exception:
            try:
                OssUtil.delete_object(values["storage_path"])
            except Exception:
                logger.warning("Failed to clean unregistered object: {}", values["storage_path"])
            raise

    @staticmethod
    def get_user_file_by_id(user_id: int, file_id: int):
        """
        根据文件ID查询当前用户的正常文件

        必须同时匹配user_id，防止越权查询。
        只允许查询status=1的正常文件。
        """
        return File.objects.filter(id=file_id, user_id=user_id, status=1).first()

    @staticmethod
    def list_owned_files_by_ids(user_id: int, file_ids: list[int]):
        return File.objects.filter(id__in=file_ids, user_id=user_id, status=1)

    @staticmethod
    def get_pending_file_by_id(user_id: int, file_id: int):
        """
        查询当前用户上传中的文件

        主要用于上传流程内部校验和补偿处理。
        """
        return File.objects.filter(id=file_id, user_id=user_id, status=0).first()

    @staticmethod
    def list_user_files(
        user_id: int, file_type: str | None = None, offset: int = 0, limit: int = 20
    ):
        """
        分页查询当前用户的正常文件
        """
        queryset = File.objects.filter(user_id=user_id, status=1)

        if file_type:
            queryset = queryset.filter(file_type=file_type)

        return queryset.order_by("-created_at")[offset : offset + limit]

    @staticmethod
    def count_user_files(user_id: int, file_type: str | None = None) -> int:
        """
        查询当前用户正常文件总数
        """
        queryset = File.objects.filter(user_id=user_id, status=1)

        if file_type:
            queryset = queryset.filter(file_type=file_type)

        return queryset.count()

    @staticmethod
    def mark_file_uploaded(user_id: int, file_id: int) -> int:
        """
        将上传中的文件标记为正常

        只允许将状态从0修改为1。

        返回受影响的记录数量：
        1 修改成功
        0 文件不存在或状态不正确
        """
        return File.objects.filter(id=file_id, user_id=user_id, status=0).update(
            status=1
        )

    @staticmethod
    def soft_delete_user_file(user_id: int, file_id: int) -> int:
        """
        软删除当前用户的正常文件

        只允许将状态从1修改为2。

        返回受影响的记录数量：
        1 删除成功
        0 文件不存在或已经删除
        """
        return File.objects.filter(id=file_id, user_id=user_id, status=1).update(
            status=2
        )

    @staticmethod
    def delete_pending_file(user_id: int, file_id: int) -> int:
        """
        物理删除上传失败的文件记录

        只允许删除status=0的上传中记录，
        不会影响正常文件和已经软删除的文件。
        """
        deleted_count, _ = File.objects.filter(
            id=file_id, user_id=user_id, status=0
        ).delete()

        return deleted_count
