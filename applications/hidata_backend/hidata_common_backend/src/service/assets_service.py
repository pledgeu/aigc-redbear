from uuid import uuid4
from django.db.models import Q, TextField
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Coalesce
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User, UserProfile
from applications.hidata_backend.hidata_common_backend.src.schema.assets_schema import AssetLibraryBatchRequest

from django.db import transaction

from applications.hidata_backend.hidata_common_backend.src.mapper.assets_mapper import (
    AssetMapper,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.generation_mapper import (
    GenerationMapper,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.users_mapper import (
    UserMapper,
)
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
    GenerateTask,
    GenerateTaskOutput,
    UserAsset,
)
from applications.hidata_backend.hidata_common_backend.src.schema.assets_schema import (
    AssetDetailResponseSchema,
    AssetFileResponseSchema,
    AssetListItemSchema,
    AssetPageResponseSchema,
    AssetUpdateSchema,
)
from .files_service import FileService
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


class AssetService:
    """
    用户作品资产业务层
    """

    ASSET_TYPES = {
        "image",
        "video",
        "audio",
        "text",
        "document",
    }

    VISIBILITIES = {
        "private",
        "public",
    }

    CONTENT_PREVIEW_LENGTH = 200

    @staticmethod
    def _validate_active_user(user_id: int):
        """
        校验当前用户是否存在且状态正常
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
    def _build_file_response(asset: UserAsset) -> AssetFileResponseSchema | None:
        """
        构建作品关联文件响应。

        已删除或不可用的文件不再返回公开地址。
        """
        file_record = asset.file

        if file_record is None or file_record.status != 1:
            return None

        return AssetFileResponseSchema(
            id=file_record.id,
            file_name=file_record.file_name,
            original_name=(file_record.original_name),
            file_type=file_record.file_type,
            mime_type=file_record.mime_type,
            file_ext=file_record.file_ext,
            file_size=file_record.file_size,
            public_url=FileService.response_url(file_record),
            metadata=file_record.metadata or {},
            created_at=file_record.created_at,
        )

    @staticmethod
    def _get_asset_content(asset: UserAsset) -> str | None:
        """
        取得文本作品内容
        """
        output = asset.output

        if output is None:
            return None

        content = output.content

        if not isinstance(content, str):
            return None

        return content

    @staticmethod
    def _build_common_response_data(asset: UserAsset) -> dict:
        """
        构建作品公共响应字段
        """
        task_id = None

        if asset.task is not None:
            task_id = asset.task.task_id

        return {
            "id": asset.id,
            "task_id": task_id,
            "output_id": asset.output_id,
            "asset_type": asset.asset_type,
            "title": asset.title,
            "visibility": asset.visibility,
            "status": asset.status,
            "file": (AssetService._build_file_response(asset)),
            "created_at": asset.created_at,
            "updated_at": asset.updated_at,
        }

    @staticmethod
    def _to_list_item(asset: UserAsset) -> AssetListItemSchema:
        """
        转换作品列表项
        """
        content = AssetService._get_asset_content(asset)

        content_preview = None

        if content:
            content = content.strip()

            if content:
                content_preview = content[: AssetService.CONTENT_PREVIEW_LENGTH]

        return AssetListItemSchema(
            **(AssetService._build_common_response_data(asset)),
            content_preview=content_preview,
        )

    @staticmethod
    def _to_detail_response(asset: UserAsset) -> AssetDetailResponseSchema:
        """
        转换作品详情响应
        """
        return AssetDetailResponseSchema(
            **(AssetService._build_common_response_data(asset)),
            description=asset.description,
            content=(AssetService._get_asset_content(asset)),
            metadata=asset.metadata or {},
        )

    @staticmethod
    def create_generated_asset(
        task: GenerateTask, output: GenerateTaskOutput
    ) -> tuple[UserAsset, bool]:
        """
        根据生成结果创建用户作品。

        该方法仅供生成任务成功结算流程调用。
        """
        if output.task_id != task.id:
            raise RuntimeError("生成结果不属于当前任务")

        if output.user_id != task.user_id:
            raise RuntimeError("生成结果不属于当前用户")

        if output.output_type not in AssetService.ASSET_TYPES:
            raise RuntimeError("生成结果类型不支持创建作品")

        if output.file is not None and output.file.user_id != task.user_id:
            raise RuntimeError("生成文件不属于当前用户")

        return AssetMapper.get_or_create_generated_asset(
            user_id=task.user_id,
            task_pk=task.id,
            output_id=output.id,
            file_id=output.file_id,
            asset_type=output.output_type,
            title=task.title,
            metadata={
                "source": "generation",
                "sort_order": (output.sort_order),
            },
        )

    @staticmethod
    def create_task_assets(task: GenerateTask) -> list[UserAsset]:
        """
        为任务的全部生成结果创建作品。

        使用事务保证同一任务的作品要么全部创建，
        要么全部回滚。
        """
        outputs = list(
            GenerationMapper.list_task_outputs(task_pk=task.id, user_id=task.user_id)
        )

        if not outputs:
            raise RuntimeError("生成任务不存在可创建的作品")

        assets: list[UserAsset] = []

        with transaction.atomic():
            for output in outputs:
                asset, _ = AssetService.create_generated_asset(task=task, output=output)

                assets.append(asset)

        return assets

    @staticmethod
    def list_user_assets(
        user_id: int,
        asset_type: str | None = None,
        visibility: str | None = None,
        keyword: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> AssetPageResponseSchema:
        """
        分页查询当前用户作品
        """
        AssetService._validate_active_user(user_id)

        if asset_type is not None and asset_type not in AssetService.ASSET_TYPES:
            raise BusinessException(message="作品类型不正确", status_code=400)

        if visibility is not None and visibility not in AssetService.VISIBILITIES:
            raise BusinessException(message="作品可见性不正确", status_code=400)

        if offset < 0:
            raise BusinessException(message="offset不能小于0", status_code=400)

        if not 1 <= limit <= 100:
            raise BusinessException(message="limit必须在1到100之间", status_code=400)

        keyword = keyword.strip() if keyword else None

        if keyword and len(keyword) > 200:
            raise BusinessException(
                message="搜索关键词不能超过200个字符", status_code=400
            )

        assets = AssetMapper.list_user_assets(
            user_id=user_id,
            asset_type=asset_type,
            visibility=visibility,
            keyword=keyword,
            offset=offset,
            limit=limit,
        )

        total = AssetMapper.count_user_assets(
            user_id=user_id,
            asset_type=asset_type,
            visibility=visibility,
            keyword=keyword,
        )

        return AssetPageResponseSchema(
            items=[AssetService._to_list_item(asset) for asset in assets],
            total=total,
            offset=offset,
            limit=limit,
        )

    @staticmethod
    def get_user_asset_detail(user_id: int, asset_id: int) -> AssetDetailResponseSchema:
        """
        查询当前用户作品详情
        """
        AssetService._validate_active_user(user_id)

        asset = AssetMapper.get_user_asset_by_id(user_id=user_id, asset_id=asset_id)

        if not asset:
            raise BusinessException(message="作品不存在", status_code=404)

        return AssetService._to_detail_response(asset)

    @staticmethod
    def update_user_asset(
        user_id: int, asset_id: int, request: AssetUpdateSchema
    ) -> AssetDetailResponseSchema:
        """
        修改当前用户作品
        """
        AssetService._validate_active_user(user_id)

        update_data = request.model_dump(exclude_unset=True)

        affected = AssetMapper.update_user_asset(
            user_id=user_id, asset_id=asset_id, update_data=update_data
        )

        if affected != 1:
            raise BusinessException(message="作品不存在", status_code=404)

        asset = AssetMapper.get_user_asset_by_id(user_id=user_id, asset_id=asset_id)

        if not asset:
            raise RuntimeError("修改作品后重新查询失败")

        return AssetService._to_detail_response(asset)

    @staticmethod
    def delete_user_asset(user_id: int, asset_id: int) -> None:
        """
        从当前用户作品库中移除作品
        """
        AssetService._validate_active_user(user_id)

        affected = AssetMapper.soft_delete_user_asset(
            user_id=user_id, asset_id=asset_id
        )

        if affected != 1:
            raise BusinessException(message="作品不存在", status_code=404)

    @staticmethod
    def library_folders(user_id: int) -> list[dict]:
        AssetService._validate_active_user(user_id)
        profile = UserProfile.objects.filter(user_id=user_id).first()
        return list((profile.metadata or {}).get("canvas_asset_folders", [])) if profile else []

    @staticmethod
    def _require_library_folder(user_id: int, folder_id: str) -> None:
        if folder_id and not any(item["id"] == folder_id for item in AssetService.library_folders(user_id)):
            raise BusinessException("文件夹不存在或无权访问", status_code=404)

    @staticmethod
    @transaction.atomic
    def create_library_folder(user_id: int, name: str) -> dict:
        AssetService._validate_active_user(user_id)
        # Serialize creation and metadata changes without replacing unrelated profile fields.
        User.objects.select_for_update().get(id=user_id)
        profile, _ = UserProfile.objects.select_for_update().get_or_create(user_id=user_id)
        metadata = dict(profile.metadata or {})
        folders = list(metadata.get("canvas_asset_folders", []))
        if any(item["name"].casefold() == name.casefold() for item in folders):
            raise BusinessException("文件夹名称已存在", status_code=409)
        if len(folders) >= 100:
            raise BusinessException("最多创建 100 个资产文件夹", status_code=400)
        folder = {"id": uuid4().hex, "name": name}
        metadata["canvas_asset_folders"] = [*folders, folder]
        profile.metadata = metadata
        profile.save(update_fields=["metadata", "updated_at"])
        return folder

    @staticmethod
    @transaction.atomic
    def update_library_files(user_id: int, request: AssetLibraryBatchRequest) -> dict:
        AssetService._validate_active_user(user_id)
        if request.action == "move":
            AssetService._require_library_folder(user_id, request.folder_id)
        records = list(File.objects.select_for_update().filter(
            user_id=user_id, status=1, id__in=request.file_ids,
            file_type__in=["image", "video", "audio"],
        ).order_by("id"))
        if len(records) != len(request.file_ids):
            raise BusinessException("部分文件不存在或无权访问，未作任何修改", status_code=404)
        for record in records:
            metadata = dict(record.metadata or {})
            if request.action == "rename":
                metadata["library_name"] = request.name
            elif request.action == "move":
                metadata["library_folder"] = request.folder_id
            elif request.action in {"favorite", "unfavorite"}:
                metadata["library_favorite"] = request.action == "favorite"
            else:
                metadata["library_archived"] = request.action == "archive"
            record.metadata = metadata
            record.save(update_fields=["metadata"])
        return {"updated": len(records)}

    @staticmethod
    def list_library_files(user_id: int, *, kind: str, page: int, page_size: int,
                           keyword: str, source: str, sort: str, folder_id: str | None,
                           favorite: bool, archived: bool) -> dict:
        AssetService._validate_active_user(user_id)
        if folder_id:
            AssetService._require_library_folder(user_id, folder_id)
        query = File.objects.filter(user_id=user_id, status=1, file_type__in=["image", "video", "audio"])
        query = query.filter(Q(storage_type="oss") | Q(public_url__isnull=False)
                             | Q(storage_type="local", metadata__app_local=True))
        if kind != "all":
            query = query.filter(file_type=kind)
        if archived:
            query = query.filter(metadata__library_archived=True)
        else:
            query = query.filter(Q(metadata__library_archived__isnull=True) | Q(metadata__library_archived=False))
        if keyword.strip():
            query = query.filter(Q(metadata__library_name__icontains=keyword.strip()) |
                                 Q(original_name__icontains=keyword.strip()) | Q(file_name__icontains=keyword.strip()))
        if folder_id is not None:
            query = query.filter(metadata__library_folder=folder_id) if folder_id else query.filter(
                Q(metadata__library_folder__isnull=True) | Q(metadata__library_folder=""))
        if favorite:
            query = query.filter(metadata__library_favorite=True)
        uploaded = Q(metadata__source__isnull=True) | Q(metadata__source=None) | Q(metadata__source__in=["", "upload", "user_upload"])
        if source != "all":
            query = query.filter(uploaded) if source == "upload" else query.exclude(uploaded)
        if sort == "oldest":
            query = query.order_by("created_at", "id")
        elif sort == "name":
            query = query.annotate(library_sort_name=Coalesce(KeyTextTransform("library_name", "metadata"),
                                  "original_name", "file_name", output_field=TextField())).order_by("library_sort_name", "id")
        else:
            query = query.order_by("-created_at", "-id")
        total = query.count()
        records = []
        for item in query[(page - 1) * page_size:page * page_size]:
            metadata = item.metadata or {}
            content_url = f"/api/upload/content/{item.id}"
            records.append({
                "id": item.id, "file_id": item.id, "kind": item.file_type,
                "name": metadata.get("library_name") or item.original_name or item.file_name,
                "folder_id": metadata.get("library_folder", ""), "favorite": bool(metadata.get("library_favorite")),
                "size": item.file_size, "width": metadata.get("width"), "height": metadata.get("height"),
                "url": content_url, "thumbnail_url": f"{content_url}?thumbnail=true",
                "created_at": item.created_at, "duration": metadata.get("duration"),
                "source": "upload" if metadata.get("source") in (None, "", "upload", "user_upload") else "generated",
            })
        return {"records": records, "total": total, "page": page, "page_size": page_size}
