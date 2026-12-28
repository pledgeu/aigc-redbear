"""Rename an owned media File without moving its object or changing its identity."""
from urllib.parse import urlsplit, urlunsplit

from django.db import transaction
from django.db.models import Q
from pydantic import BaseModel, ConfigDict, Field, model_validator

from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.service.files_service import FileService
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.hidata_common_backend.src.utils.oss_util import OssUtil


class MediaNameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    file_id: int | None = Field(default=None, gt=0)
    url: str = Field(default="", max_length=8192)

    @model_validator(mode="after")
    def validate_name(self):
        self.name = self.name.strip()
        self.url = self.url.strip()
        if not self.name or any(ord(char) < 32 for char in self.name):
            raise ValueError("素材名称不能为空或包含控制字符")
        if not self.file_id and not self.url:
            raise ValueError("缺少素材文件编号或地址")
        return self


@transaction.atomic
def rename_media(user_id: int, request: MediaNameRequest) -> dict:
    user = FileService._validate_active_user(user_id)
    if getattr(user, "role", "") == "project_viewer":
        raise BusinessException("项目审阅模式不能修改素材", status_code=403)
    lookup = Q(id=request.file_id) if request.file_id else None
    if request.url:
        # Never fetch a supplied URL. Resolve it only against owned File rows.
        try:
            parsed = urlsplit(request.url)
        except ValueError as exc:
            raise BusinessException("素材地址无效", status_code=422) from exc
        file_id = FileService.extract_client_file_id(request.url)
        key = OssUtil.extract_managed_object_key(request.url)
        stable_url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
        by_url = Q(id=file_id) if file_id else Q(public_url__in=[request.url, stable_url]) | Q(storage_path__in=[request.url, stable_url])
        if key:
            by_url |= Q(storage_path=key)
        lookup = by_url if lookup is None else lookup & by_url
    records = list(File.objects.select_for_update().filter(
        lookup, user_id=user_id, status=1, file_type__in=["image", "video", "audio"],
    ).order_by("id")[:2])
    if len(records) != 1:
        raise BusinessException("素材不存在、映射不明确或无权修改，请重新选择素材", status_code=404)
    record = records[0]
    record.metadata = {**(record.metadata or {}), "library_name": request.name}
    record.save(update_fields=["metadata"])
    return {"file_id": record.id, "name": request.name}
