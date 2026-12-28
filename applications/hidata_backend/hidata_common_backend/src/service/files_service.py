from datetime import timedelta
from pathlib import Path
from typing import Any

from django.db import close_old_connections, transaction
from django.utils import timezone
from fastapi import UploadFile
from loguru import logger

from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.files_mapper import (
    FileMapper,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.users_mapper import (
    UserMapper,
)
from applications.hidata_backend.hidata_common_backend.src.model.files_model import (
    File,
)
from applications.hidata_backend.hidata_common_backend.src.schema.files_schema import (
    FilePageResponseSchema,
    FileResponseSchema,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_common_backend.src.utils.file_security import (
    FileSecurityError,
    MalwareScannerUnavailable,
    file_security_scanner,
)
from applications.hidata_backend.hidata_common_backend.src.utils.media_metadata import (
    extract_mp4_duration,
)
from applications.hidata_backend.hidata_common_backend.src.utils.oss_util import (
    oss_util,
)


class FileService:
    @staticmethod
    def extract_client_file_id(url):
        import re
        from urllib.parse import urlsplit
        match = re.fullmatch(r"/api/upload/content/([1-9][0-9]*)", urlsplit(str(url)).path)
        return int(match.group(1)) if match else None

    @staticmethod
    def build_client_access_url(record):
        return f"/api/upload/content/{record.id}"

    @staticmethod
    def private_oss(record):
        return settings.ALIYUN_OSS_PRIVATE and getattr(record, "storage_type", None) == "oss"

    @staticmethod
    def response_url(record):
        # Browser state may outlive a signature. The authenticated route checks
        # ownership again and redirects to a fresh, short-lived public signature.
        from .open_local_storage import is_local
        if FileService.private_oss(record) or is_local(record):
            return FileService.build_client_access_url(record)
        return record.public_url

    @staticmethod
    def tenant_oss_key(record):
        """Only accept a canonical key within the owning user's namespace."""
        key = getattr(record, "storage_path", None) or ""
        owner_id = getattr(record, "user_id", None)
        if (record.storage_type == "oss" and key.startswith(f"hidata_ai/users/{owner_id}/")
                and oss_util.OBJECT_KEY_PATTERN.fullmatch(key)):
            return key
        return None

    @staticmethod
    def build_access_url(record):
        from urllib.parse import urlsplit
        from .open_local_storage import is_local, provider_url
        if is_local(record):
            return provider_url(record)
        source = (record.metadata or {}).get("source")
        private = FileService.private_oss(record)
        if private or source in {"showcase_remix", "open_platform"}:
            from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import ShowcaseStorage
            if private:
                key = FileService.tenant_oss_key(record)
                if not key:
                    raise BusinessException("素材地址不可用", status_code=404)
                return ShowcaseStorage.build_access_url(key, public_endpoint=True)
            if source == "open_platform":
                return ShowcaseStorage.build_access_url(record.storage_path, public_endpoint=True)
            return ShowcaseStorage.build_access_url(record.storage_path)
        domain = (settings.ALIYUN_OSS_DOMAIN or "").strip().rstrip("/")
        url = record.public_url or f"{domain}/{record.storage_path.lstrip('/')}"
        if urlsplit(url).hostname != urlsplit(domain).hostname or urlsplit(url).scheme != "https":
            raise BusinessException("素材访问地址不可用", 422)
        return url

    """
    用户文件业务层
    """

    FILE_RULES = {
        "model": {
            "max_size": 20 * 1024 * 1024,
            "mime_types": {"model/gltf-binary": {".glb"}},
        },
        "image": {
            "max_size": 20 * 1024 * 1024,
            "mime_types": {
                "image/jpeg": {
                    ".jpg",
                    ".jpeg",
                },
                "image/png": {
                    ".png",
                },
                "image/webp": {
                    ".webp",
                },
                "image/gif": {
                    ".gif",
                },
            },
        },
        "video": {
            "max_size": 200 * 1024 * 1024,
            "mime_types": {
                "video/mp4": {
                    ".mp4",
                },
                "video/webm": {
                    ".webm",
                },
                "video/quicktime": {
                    ".mov",
                },
            },
        },
        "audio": {
            "max_size": 50 * 1024 * 1024,
            "mime_types": {
                "audio/mpeg": {
                    ".mp3",
                },
                "audio/wav": {
                    ".wav",
                },
                "audio/x-wav": {
                    ".wav",
                },
                "audio/ogg": {
                    ".ogg",
                },
                "audio/mp4": {
                    ".m4a",
                },
            },
        },
        "document": {
            "max_size": 20 * 1024 * 1024,
            "mime_types": {
                "application/pdf": {
                    ".pdf",
                },
                "text/plain": {
                    ".txt",
                },
            },
        },
    }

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
    def _get_file_rule(mime_type: str):
        """
        根据MIME类型取得文件类型和上传规则
        """
        for file_type, rule in FileService.FILE_RULES.items():
            extensions = rule["mime_types"].get(mime_type)

            if extensions:
                return (
                    file_type,
                    rule,
                    extensions,
                )

        raise BusinessException(message="不支持的文件MIME类型", status_code=415)

    @staticmethod
    def _validate_upload_file(upload_file: UploadFile):
        """
        校验上传文件名称、扩展名和MIME类型
        """
        original_name = (upload_file.filename or "").strip()

        # 防止文件名携带客户端本地路径
        original_name = original_name.replace("\\", "/")

        original_name = Path(original_name).name

        if not original_name:
            raise BusinessException(message="文件名不能为空", status_code=400)

        if len(original_name) > 255:
            raise BusinessException(message="文件名不能超过255个字符", status_code=400)

        file_ext = Path(original_name).suffix.lower()

        if not file_ext:
            raise BusinessException(message="文件扩展名不能为空", status_code=400)

        mime_type = (upload_file.content_type or "").strip().lower()

        if not mime_type:
            raise BusinessException(message="文件MIME类型不能为空", status_code=400)

        (
            file_type,
            rule,
            allowed_extensions,
        ) = FileService._get_file_rule(mime_type)

        if file_ext not in allowed_extensions:
            raise BusinessException(
                message="文件扩展名与MIME类型不匹配", status_code=415
            )

        return {
            "original_name": original_name,
            "file_ext": file_ext,
            "mime_type": mime_type,
            "file_type": file_type,
            "max_size": rule["max_size"],
        }

    @staticmethod
    def _inspect_upload_file(
        upload_file: UploadFile,
        file_info: dict[str, Any],
    ) -> tuple[int, str, str]:
        """流式检查大小、摘要、真实文件类型与恶意内容。"""
        try:
            inspection = file_security_scanner.inspect_stream(
                upload_file.file,
                max_size=file_info["max_size"],
                mime_type=file_info["mime_type"],
                file_ext=file_info["file_ext"],
            )
            scan_status = file_security_scanner.scan_stream(upload_file.file)
        except FileSecurityError as exc:
            status_code = 413 if str(exc) == "文件大小超过限制" else 415
            raise BusinessException(message=str(exc), status_code=status_code) from exc
        except MalwareScannerUnavailable as exc:
            raise BusinessException(message=str(exc), status_code=503) from exc

        return (
            int(inspection["file_size"]),
            str(inspection["checksum"]),
            scan_status,
        )

    @staticmethod
    def _build_file_response(file_record: File) -> FileResponseSchema:
        """
        组装文件公开响应
        """
        return FileResponseSchema(
            id=file_record.id,
            file_name=file_record.file_name,
            original_name=file_record.original_name,
            file_type=file_record.file_type,
            mime_type=file_record.mime_type,
            file_ext=file_record.file_ext,
            file_size=file_record.file_size,
            storage_type=file_record.storage_type,
            public_url=FileService.response_url(file_record),
            checksum=file_record.checksum,
            metadata=file_record.metadata or {},
            created_at=file_record.created_at,
        )

    @staticmethod
    def _cleanup_pending_upload(user_id: int, file_record: File):
        """
        清理上传失败的OSS对象和status=0记录

        OSS删除成功后才删除数据库记录。

        如果OSS删除失败，则保留status=0记录，
        方便后续通过定时任务继续执行补偿清理。
        """
        close_old_connections()

        try:
            pending_file = FileMapper.get_pending_file_by_id(
                user_id=user_id, file_id=file_record.id
            )

        except Exception:
            logger.exception(
                "查询上传中文件记录失败，user_id={}，file_id={}",
                user_id,
                file_record.id,
            )

            return

        # 文件已经不再是上传中状态时，不执行补偿删除
        if not pending_file:
            return

        try:
            from .open_local_storage import remove_file
            remove_file(pending_file)

        except Exception:
            logger.exception(
                "清理上传失败的OSS对象失败，user_id={}，file_id={}，key={}",
                user_id,
                pending_file.id,
                pending_file.storage_path,
            )

            return

        # OSS调用结束后，重新检查数据库连接
        close_old_connections()

        try:
            deleted_count = FileMapper.delete_pending_file(
                user_id=user_id, file_id=pending_file.id
            )

            if deleted_count == 0:
                logger.warning(
                    "上传中的文件记录未被删除，user_id={}，file_id={}",
                    user_id,
                    pending_file.id,
                )

        except Exception:
            logger.exception(
                "清理上传中的文件记录失败，user_id={}，file_id={}",
                user_id,
                pending_file.id,
            )

    @staticmethod
    def upload_file(
        user_id: int,
        upload_file: UploadFile,
        extra_metadata: dict[str, Any] | None = None,
        *, open_application_id=None,
    ) -> FileResponseSchema:
        """
        上传用户文件到OSS，并写入files表

        上传流程：
        1. 校验用户和文件
        2. 生成OSS对象信息
        3. 创建status=0的上传中记录
        4. 上传文件到OSS
        5. 将文件状态修改为status=1
        """
        # 1. 校验用户
        user = FileService._validate_active_user(user_id)

        # 2. 校验文件基础信息
        file_info = FileService._validate_upload_file(upload_file)
        if open_application_id is not None and file_info["file_type"] not in {"image", "audio", "video"}:
            raise BusinessException("仅接受图片、音频和视频", status_code=415)

        # 3. 流式校验文件大小、摘要、真实类型和恶意内容
        file_size, checksum, scan_status = FileService._inspect_upload_file(
            upload_file=upload_file,
            file_info=file_info,
        )

        # 4. 预生成OSS对象信息
        from . import open_local_storage
        local_upload = open_local_storage.app_enabled() or (
            open_application_id is not None and open_local_storage.enabled()
        )
        try:
            prepare = open_local_storage.prepare_upload if local_upload else oss_util.prepare_upload
            upload_info = prepare(
                user_id=user_id,
                file_type=file_info["file_type"],
                suffix=file_info["file_ext"],
                **({"private": True} if open_application_id is not None and not local_upload else {}),
            )

        except ValueError as exc:
            raise BusinessException(message=str(exc), status_code=400) from exc

        # 5. 创建上传中的文件记录
        metadata = dict(extra_metadata or {})
        metadata.setdefault("source", "user_upload")
        if open_application_id is not None:
            metadata["source"] = "open_platform"
        if local_upload:
            metadata["app_local" if open_application_id is None else "hispeed_local"] = True
        metadata["malware_scan"] = scan_status
        if not local_upload and open_application_id is None and file_info["file_type"] == "video":
            metadata["playback_job"] = {"attempts": 0}
        if file_info["file_type"] == "video" and file_info["file_ext"] in {
            ".mp4",
            ".mov",
        }:
            duration = extract_mp4_duration(upload_file.file)
            if duration is not None:
                metadata["duration"] = round(duration, 3)

        file_record = File(
            user=user,
            file_name=upload_info["file_name"],
            original_name=file_info["original_name"],
            file_type=file_info["file_type"],
            mime_type=file_info["mime_type"],
            file_ext=file_info["file_ext"],
            file_size=file_size,
            storage_type="local" if local_upload else "oss",
            storage_path=upload_info["key"],
            public_url=None if open_application_id is not None else upload_info["url"],
            checksum=checksum,
            metadata=metadata,
            status=0,
        )

        try:
            if open_application_id is None and metadata.get("upload_recovery_id"):
                from .upload_recovery_service import reserve_upload
                file_record = reserve_upload(file_record)
                if file_record.status == 1:
                    return FileService._build_file_response(file_record)
            else:
                file_record = FileMapper.create_file(file_record)

        except BusinessException:
            raise
        except Exception:
            logger.exception(
                "创建上传中文件记录失败，user_id={}，key={}",
                user_id,
                upload_info["key"],
            )

            raise

        # 上传期间不持有数据库连接
        close_old_connections()

        # 6. 流式上传到OSS，避免把大文件完整载入内存
        try:
            if local_upload:
                open_local_storage.upload_stream(upload_file.file, file_record.storage_path, file_size)
            else:
                oss_util.upload_prepared_stream(
                    stream=upload_file.file,
                    key=file_record.storage_path,
                    content_length=file_size,
                    content_type=file_info["mime_type"],
                    **({"private": True} if open_application_id is not None else {}),
                )

        except Exception as exc:
            FileService._cleanup_pending_upload(
                user_id=user_id, file_record=file_record
            )

            raise BusinessException(
                message="文件上传到OSS失败", status_code=502
            ) from exc

        # OSS调用结束后，重新检查数据库连接
        close_old_connections()

        # 7. 将文件状态从0修改为1
        try:
            if open_application_id is None:
                affected_rows = FileMapper.mark_file_uploaded(user_id=user_id, file_id=file_record.id)
            else:
                from ..model.open_platform_model import OpenApplicationFile
                # No DB transaction is held during remote upload. If linking fails, the pending
                # record survives the rollback so the existing compensation can remove the object.
                with transaction.atomic():
                    affected_rows = FileMapper.mark_file_uploaded(user_id=user_id, file_id=file_record.id)
                    if affected_rows == 1:
                        OpenApplicationFile.objects.create(application_id=open_application_id, file_id=file_record.id)

        except Exception:
            FileService._cleanup_pending_upload(
                user_id=user_id, file_record=file_record
            )

            raise

        if affected_rows != 1:
            FileService._cleanup_pending_upload(
                user_id=user_id, file_record=file_record
            )

            raise BusinessException(message="更新文件上传状态失败", status_code=500)

        file_record.status = 1

        if open_application_id is None and file_record.file_type == "video":
            from .video_preview_jobs import schedule_preview
            schedule_preview(file_record)

        logger.info(
            "用户文件上传成功，user_id={}，file_id={}，file_type={}，file_size={}",
            user_id,
            file_record.id,
            file_record.file_type,
            file_record.file_size,
        )

        # 8. 返回正常文件信息
        return FileService._build_file_response(file_record)

    @staticmethod
    def get_user_file(user_id: int, file_id: int) -> FileResponseSchema:
        """
        查询当前用户的文件详情
        """
        FileService._validate_active_user(user_id)

        if file_id <= 0:
            raise BusinessException(message="文件ID不正确", status_code=400)

        file_record = FileMapper.get_user_file_by_id(user_id=user_id, file_id=file_id)

        if not file_record:
            raise BusinessException(message="文件不存在", status_code=404)

        return FileService._build_file_response(file_record)

    @staticmethod
    def list_user_files(
        user_id: int, file_type: str | None = None, offset: int = 0, limit: int = 20
    ) -> FilePageResponseSchema:
        """
        分页查询当前用户文件
        """
        FileService._validate_active_user(user_id)

        if offset < 0:
            raise BusinessException(message="offset不能小于0", status_code=400)

        if limit < 1 or limit > 100:
            raise BusinessException(message="limit必须在1到100之间", status_code=400)

        if file_type:
            file_type = file_type.strip().lower()

            if file_type not in FileService.FILE_RULES:
                raise BusinessException(message="不支持的文件类型", status_code=400)

        files = FileMapper.list_user_files(
            user_id=user_id, file_type=file_type, offset=offset, limit=limit
        )

        total = FileMapper.count_user_files(user_id=user_id, file_type=file_type)

        items = [FileService._build_file_response(file_record) for file_record in files]

        return FilePageResponseSchema(
            items=items, total=total, offset=offset, limit=limit
        )

    @staticmethod
    def delete_user_file(user_id: int, file_id: int):
        """
        软删除当前用户文件

        对象进入删除宽限期，期间可以恢复；到期后由独立清理任务
        异步执行 OSS 物理删除。
        """
        FileService._validate_active_user(user_id)

        if file_id <= 0:
            raise BusinessException(message="文件ID不正确", status_code=400)

        now = timezone.now()
        purge_after = now + timedelta(days=settings.FILE_DELETE_GRACE_DAYS)

        with transaction.atomic():
            file_record = (
                File.objects.select_for_update()
                .filter(id=file_id, user_id=user_id, status=1)
                .first()
            )

            if file_record is None:
                raise BusinessException(message="文件不存在", status_code=404)

            metadata = dict(file_record.metadata or {})
            metadata["lifecycle"] = {
                "deleted_at": now.isoformat(),
                "purge_after": purge_after.isoformat(),
                "purge_status": "scheduled",
                "purge_attempts": 0,
            }
            file_record.metadata = metadata
            file_record.status = 2
            file_record.save(update_fields=["metadata", "status"])

        logger.info("用户文件软删除成功，user_id={}，file_id={}", user_id, file_id)

        return {"file_id": file_id, "purge_after": purge_after}

    @staticmethod
    def restore_user_file(user_id: int, file_id: int) -> FileResponseSchema:
        """在物理清理前恢复用户误删的文件。"""
        from applications.hidata_backend.hidata_common_backend.src.service.storage_quota_service import (
            ensure_storage_available, lock_storage_owner,
        )

        FileService._validate_active_user(user_id)

        if file_id <= 0:
            raise BusinessException(message="文件ID不正确", status_code=400)

        with transaction.atomic():
            lock_storage_owner(user_id)
            file_record = (
                File.objects.select_for_update()
                .filter(id=file_id, user_id=user_id, status=2)
                .first()
            )

            if file_record is None:
                raise BusinessException(
                    message="文件不存在或已无法恢复", status_code=404
                )

            metadata = dict(file_record.metadata or {})
            lifecycle = dict(metadata.get("lifecycle") or {})

            if metadata.get("direct_upload", {}).get("cleanup"):
                raise BusinessException(
                    message="过期上传已回收，请重新申请上传票据", status_code=409
                )

            if lifecycle.get("purge_status") == "purging":
                raise BusinessException(
                    message="文件正在物理清理，无法恢复", status_code=409
                )

            lifecycle.update(
                {
                    "purge_status": "restored",
                    "restored_at": timezone.now().isoformat(),
                }
            )
            metadata["lifecycle"] = lifecycle
            file_record.metadata = metadata
            ensure_storage_available(user_id, file_record.file_size)
            file_record.status = 1
            file_record.save(update_fields=["metadata", "status"])

        logger.info("用户文件恢复成功，user_id={}，file_id={}", user_id, file_id)
        return FileService._build_file_response(file_record)

    @staticmethod
    def validate_input_files(
        user_id: int, file_ids: list[int], allowed_file_types: set[str] | None = None
    ) -> list[File]:
        """
        校验生成任务提交的输入文件

        校验内容：
        - 文件是否存在
        - 文件是否属于当前用户
        - 文件状态是否正常
        - MIME类型是否合法
        - 文件扩展名是否合法
        - 文件大小是否合法
        - 文件类型是否符合当前任务要求
        """
        FileService._validate_active_user(user_id)

        if len(file_ids) != len(set(file_ids)):
            raise BusinessException(message="输入文件不能重复", status_code=400)

        file_records = []

        for file_id in file_ids:
            if file_id <= 0:
                raise BusinessException(message="输入文件ID不正确", status_code=400)

            file_record = FileMapper.get_user_file_by_id(
                user_id=user_id, file_id=file_id
            )

            if not file_record:
                raise BusinessException(
                    message=(f"文件不存在或无权访问：{file_id}"), status_code=400
                )

            try:
                (
                    expected_file_type,
                    rule,
                    allowed_extensions,
                ) = FileService._get_file_rule(file_record.mime_type or "")

            except BusinessException as exc:
                raise BusinessException(
                    message=(f"文件MIME类型不合法：{file_id}"), status_code=400
                ) from exc

            if file_record.file_type != expected_file_type:
                raise BusinessException(
                    message=(f"文件类型不合法：{file_id}"), status_code=400
                )

            if file_record.file_ext not in allowed_extensions:
                raise BusinessException(
                    message=(f"文件扩展名不合法：{file_id}"), status_code=400
                )

            if (
                file_record.file_size is None
                or file_record.file_size <= 0
                or file_record.file_size > rule["max_size"]
            ):
                raise BusinessException(
                    message=(f"文件大小不合法：{file_id}"), status_code=400
                )

            if allowed_file_types and file_record.file_type not in allowed_file_types:
                raise BusinessException(
                    message=(f"当前任务不支持该文件类型：{file_id}"), status_code=400
                )

            file_records.append(file_record)

        return file_records
