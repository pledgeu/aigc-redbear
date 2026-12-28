"""Direct private uploads become application inputs only after byte verification."""
from datetime import timedelta
from io import BytesIO
import math
import mimetypes
import tempfile
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import alibabacloud_oss_v2 as oss
from django.core import signing
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from fastapi import UploadFile
from starlette.datastructures import Headers

from ..config.oss_client import oss_client, direct_upload_signer
from ..config.settings import settings
from ..mapper.files_mapper import FileMapper
from ..model.files_model import File
from ..model.users_model import User
from ..model.open_platform_model import OpenApplicationFile, OpenApiKey, OpenApplication
from ..utils.oss_util import oss_util
from .files_service import FileService
from .open_platform_service import Caller, OpenError, missing


TTL_SECONDS = 900
CLEANUP_GRACE_SECONDS = 300
CLEANUP_LEASE_SECONDS = 120
SALT = "hispeed.private.input-upload.v1"


def _key():
    key = settings.GENERATION_QUOTE_SECRET
    if not key or len(key) < 32:
        raise OpenError(503, "upload_unavailable", "上传签名服务尚未配置")
    return key


def _response(record):
    return {"file_id": record.pk, "type": record.file_type, "mime_type": record.mime_type,
            "size_bytes": record.file_size, "name": record.original_name, "created_at": record.created_at}


def _lock_owner(user_id):
    # Use the same lock ordering as storage reservations/restoration. Maintenance
    # also handles disabled/deleted owners, so it does not require active status.
    if user_id is not None:
        User.objects.select_for_update().filter(pk=user_id).first()


def _expiry(record, ticket):
    # Legacy tickets predate put_expires_at. Do not delete before the full PUT
    # lifetime from creation even if the logical download expiry is earlier.
    expiry = max(record.created_at.timestamp() + TTL_SECONDS,
                 float(ticket.get("put_expires_at", ticket.get("expires_at", 0))))
    return expiry if math.isfinite(expiry) else float("inf")


def _expire_upload(file_id, user_id):
    with transaction.atomic():
        _lock_owner(user_id)
        record = File.objects.select_for_update().filter(pk=file_id, user_id=user_id).first()
        if record is None or record.status != 0 or (record.metadata or {}).get("source") != "open_platform":
            return False
        ticket = record.metadata.get("direct_upload", {})
        now = timezone.now()
        try:
            expired = _expiry(record, ticket) + CLEANUP_GRACE_SECONDS <= now.timestamp()
        except (TypeError, ValueError, AttributeError):
            return False
        if not ticket or ticket.get("verified") or not expired:
            return False
        record.status = 2
        record.metadata = {**record.metadata, "direct_upload": {**ticket,
            "cleanup": {"state": "pending", "marked_at": now.isoformat(), "attempts": 0}},
            # Keep this terminal marker even after deletion, so older restore
            # handlers that only understand `purging` cannot resurrect the row.
            "lifecycle": {"deleted_at": now.isoformat(), "purge_status": "purging"}}
        record.save(update_fields=["status", "metadata"])
        return True


def _purge_upload(file_id):
    with transaction.atomic():
        record = File.objects.select_for_update().filter(pk=file_id, status=2).first()
        ticket = (record.metadata or {}).get("direct_upload", {}) if record else {}
        cleanup = ticket.get("cleanup", {})
        now = timezone.now()
        if cleanup.get("state") != "pending" or cleanup.get("lease_until", 0) > now.timestamp():
            return None
        lease = uuid4().hex
        cleanup = {**cleanup, "lease": lease, "lease_until": now.timestamp() + CLEANUP_LEASE_SECONDS,
                   "attempts": cleanup.get("attempts", 0) + 1, "last_attempt_at": now.isoformat()}
        record.metadata = {**record.metadata, "direct_upload": {**ticket, "cleanup": cleanup}}
        record.save(update_fields=["metadata"])
        path = record.storage_path
    error_type = None
    try:
        oss_util.delete_object(path)
    except Exception as error:
        # Retain a retryable tombstone without storing URLs, object keys or SDK
        # diagnostics in the public maintenance result.
        error_type = type(error).__name__
    with transaction.atomic():
        record = File.objects.select_for_update().filter(pk=file_id, status=2).first()
        if record is None:
            return error_type is None
        ticket = record.metadata.get("direct_upload", {})
        cleanup = dict(ticket.get("cleanup", {}))
        if cleanup.get("lease") != lease:
            return error_type is None
        cleanup.pop("lease", None)
        cleanup.pop("lease_until", None)
        if error_type is None:
            cleanup.update(state="complete", deleted_at=timezone.now().isoformat())
            cleanup.pop("last_error_type", None)
        else:
            cleanup["last_error_type"] = error_type
        record.metadata = {**record.metadata, "direct_upload": {**ticket, "cleanup": cleanup}}
        record.save(update_fields=["metadata"])
    return error_type is None


def cleanup_expired_uploads(*, user_id=None, limit=100, purge_limit=100):
    """Release expired reservations first, then retry immutable-object deletion.

    Run maintenance outside a caller-owned transaction: object deletion must only
    follow committed tombstones. Ticket creation uses purge_limit=0 to keep its
    latency independent of OSS availability; the standalone maintenance CLI drains
    pending tombstones even for users who never request another ticket.
    """
    if transaction.get_connection().in_atomic_block:
        raise RuntimeError("Upload cleanup requires its own transaction boundary")
    if type(limit) is not int or not 1 <= limit <= 1000 or type(purge_limit) is not int or not 0 <= purge_limit <= 1000:
        raise ValueError("Cleanup limits must be integers within 1..1000 / 0..1000")
    now = timezone.now()
    pending = File.objects.filter(status=0, metadata__source="open_platform",
        metadata__direct_upload__isnull=False,
        created_at__lte=now - timedelta(seconds=TTL_SECONDS + CLEANUP_GRACE_SECONDS)).filter(
        Q(metadata__direct_upload__put_expires_at__lte=now.timestamp() - CLEANUP_GRACE_SECONDS)
        | (Q(metadata__direct_upload__put_expires_at__isnull=True)
           & Q(metadata__direct_upload__expires_at__lte=now.timestamp() - CLEANUP_GRACE_SECONDS))
    ).filter(Q(metadata__direct_upload__verified__isnull=True) | Q(metadata__direct_upload__verified=False))
    tombstones = File.objects.filter(status=2, metadata__source="open_platform",
        metadata__direct_upload__cleanup__state="pending")
    if user_id is not None:
        pending = pending.filter(user_id=user_id)
        tombstones = tombstones.filter(user_id=user_id)
    candidates = list(pending.order_by("created_at", "pk").values_list("pk", "user_id")[:limit])
    result = {"expired": 0, "delete_attempted": 0, "deleted": 0, "delete_failed": 0}
    for file_id, owner_id in candidates:
        result["expired"] += int(_expire_upload(file_id, owner_id))
    for file_id in list(tombstones.order_by("pk").values_list("pk", flat=True)[:purge_limit]):
        deleted = _purge_upload(file_id)
        if deleted is not None:
            result["delete_attempted"] += 1
            result["deleted" if deleted else "delete_failed"] += 1
    return result


def create_upload(caller, filename, size, content_type=None):
    if not isinstance(filename, str) or not filename.strip() or len(filename) > 255:
        raise OpenError(422, "invalid_upload", "filename 格式无效")
    if content_type is not None and (not isinstance(content_type, str) or not 1 <= len(content_type) <= 100):
        raise OpenError(422, "invalid_upload", "content_type 格式无效")
    if type(size) is not int or size < 1:
        raise OpenError(422, "invalid_upload", "size 须为正整数字节数")
    signing_key = _key()
    mime = content_type or mimetypes.guess_type(filename)[0] or "application/octet-stream"
    upload = UploadFile(BytesIO(), filename=filename, headers=Headers({"content-type": mime}))
    info = FileService._validate_upload_file(upload)
    if info["file_type"] not in {"image", "audio", "video"}:
        raise OpenError(415, "unsupported_media_type", "仅支持上传图片、音频或视频素材")
    if size > info["max_size"]:
        raise OpenError(413, "upload_too_large", "文件大小超出该类型素材的上传限制")
    cleanup_expired_uploads(user_id=caller.user_id, purge_limit=0)
    prepared = oss_util.prepare_upload(caller.user_id, info["file_type"], info["file_ext"], private=True)
    expires = timezone.now() + timedelta(seconds=TTL_SECONDS)
    record = FileMapper.create_file(File(
        user_id=caller.user_id, file_name=prepared["file_name"], original_name=info["original_name"],
        file_type=info["file_type"], mime_type=info["mime_type"], file_ext=info["file_ext"], file_size=size,
        storage_type="oss", storage_path=prepared["key"], public_url=None, status=0,
        metadata={"source": "open_platform", "direct_upload": {
            "application": str(caller.app_id), "key_id": str(caller.key_id) if caller.key_id else None,
            "expires_at": expires.timestamp()}}))
    claims = {"file": record.pk, "application": str(caller.app_id), "user": caller.user_id,
              "key": str(caller.key_id) if caller.key_id else None}
    token = signing.dumps(claims, key=signing_key, salt=SALT)
    try:
        signed = direct_upload_signer().presign(oss.models.PutObjectRequest(
            bucket=settings.ALIYUN_OSS_BUCKET, key=record.storage_path, content_type=record.mime_type,
            content_length=size, acl="private", forbid_overwrite=True), expires=timedelta(seconds=TTL_SECONDS))
        # Use the actual SDK expiry; a slow credential/signing operation must not
        # allow cleanup while its PUT URL can still create an object.
        put_expiry = getattr(signed, "expiration", None) or timezone.now() + timedelta(seconds=TTL_SECONDS)
        record.metadata["direct_upload"]["put_expires_at"] = put_expiry.timestamp()
        record.save(update_fields=["metadata"])
    except Exception as error:
        FileService._cleanup_pending_upload(caller.user_id, record)
        raise OpenError(503, "upload_unavailable", "无法创建上传票据", retryable=True) from error
    return {"file_id": record.pk, "type": record.file_type, "filename": record.file_name, "size": size,
            "download_url": f"/api/open/v1/files/{record.pk}/content?token={token}",
            "complete_url": f"/api/open/v1/files/uploads/{record.pk}/complete",
            "upload": {"method": signed.method, "url": signed.url,
                       "headers": dict(signed.signed_headers or {}), "expires_at": expires}}


def _owned(caller, file_id):
    record = File.objects.filter(pk=file_id, user_id=caller.user_id).first()
    ticket = (record.metadata or {}).get("direct_upload", {}) if record else {}
    if not record or ticket.get("application") != str(caller.app_id):
        raise missing()
    return record, ticket


def finalize_upload(caller, file_id):
    record, ticket = _owned(caller, file_id)
    if record.status == 1:
        return _response(record)
    if record.status != 0 or ticket.get("verified"):
        raise missing()
    if ticket.get("expires_at", 0) < timezone.now().timestamp():
        raise OpenError(410, "upload_expired", "上传票据已到期")
    # The signed PUT prohibits overwriting. Pin the GET to the observed version
    # as well, so inspected bytes and the final private object cannot diverge.
    try:
        head = oss_client.head_object(oss.models.HeadObjectRequest(bucket=settings.ALIYUN_OSS_BUCKET, key=record.storage_path))
        if int(head.content_length) != record.file_size:
            raise OpenError(422, "upload_size_mismatch", "上传内容大小不符")
        result = oss_client.get_object(oss.models.GetObjectRequest(bucket=settings.ALIYUN_OSS_BUCKET,
            key=record.storage_path, if_match=head.etag))
        try:
            with tempfile.TemporaryFile() as stream:
                received = 0
                for chunk in result.body.iter_bytes():
                    received += len(chunk)
                    if received > record.file_size:
                        raise OpenError(413, "upload_too_large", "上传内容超过声明大小")
                    stream.write(chunk)
                if received != record.file_size:
                    raise OpenError(422, "upload_size_mismatch", "上传内容不完整")
                stream.seek(0)
                uploaded = UploadFile(stream, filename=record.original_name, headers=Headers({"content-type": record.mime_type}))
                info = FileService._validate_upload_file(uploaded)
                size, checksum, scanned = FileService._inspect_upload_file(uploaded, info)
                duration = None
                if record.file_type == "video" and record.file_ext in {".mp4", ".mov"}:
                    from ..utils.media_metadata import extract_mp4_duration
                    stream.seek(0)
                    duration = extract_mp4_duration(stream)
        finally:
            result.body.close()
    except OpenError:
        raise
    except Exception as error:
        from ..utils.exception import BusinessException
        if isinstance(error, BusinessException):
            raise
        raise OpenError(503, "upload_not_ready", "文件尚未上传完成或暂时无法校验", retryable=True) from error
    with transaction.atomic():
        _lock_owner(caller.user_id)
        record = File.objects.select_for_update().get(pk=record.pk, user_id=caller.user_id)
        if record.status == 1:
            return _response(record)
        if record.status != 0 or record.metadata.get("direct_upload", {}).get("verified"):
            raise missing()
        if record.metadata["direct_upload"].get("expires_at", 0) < timezone.now().timestamp():
            raise OpenError(410, "upload_expired", "上传票据已到期")
        record.checksum = checksum
        record.metadata = {**record.metadata, "malware_scan": scanned,
                           "direct_upload": {**record.metadata["direct_upload"], "verified": True},
                           **({"duration": round(duration, 3)} if duration is not None else {})}
        record.status = 1
        record.save(update_fields=["checksum", "metadata", "status"])
        OpenApplicationFile.objects.get_or_create(file=record, defaults={"application_id": caller.app_id})
    return _response(record)


def caller_from_token(file_id, token):
    try:
        claims = signing.loads(token, key=_key(), salt=SALT, max_age=TTL_SECONDS)
        if claims["file"] != file_id:
            raise ValueError()
        if claims["key"] is None:
            app = OpenApplication.objects.filter(pk=claims["application"], owner_id=claims["user"], owner__status=1).first()
            if not app:
                raise ValueError()
            return Caller(app.owner_id, app.id)
        key = OpenApiKey.objects.select_related("application").filter(
            pk=claims["key"], active=True, application_id=claims["application"],
            application__owner_id=claims["user"], application__owner__status=1).first()
        if not key:
            raise ValueError()
        return Caller(key.application.owner_id, key.application_id, key.id)
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        raise missing() from None


def resolve_input_url(caller, url):
    parsed = urlsplit(url)
    import re
    matched = re.fullmatch(r"/api/open/v1/files/([1-9][0-9]*)/content", parsed.path)
    if not matched:
        raise OpenError(422, "unsupported_input_url", "请使用 HiSpeed 上传票据返回的文件地址")
    file_id = int(matched[1])
    signed_caller = caller_from_token(file_id, parse_qs(parsed.query).get("token", [""])[0])
    if (signed_caller.user_id, signed_caller.app_id) != (caller.user_id, caller.app_id):
        raise missing()
    finalize_upload(caller, file_id)
    return file_id


def input_content(file_id, token, range_header=None):
    from .media_content_service import stream_image_content, stream_open_audio_video
    caller = caller_from_token(file_id, token)
    finalize_upload(caller, file_id)
    record, _ = _owned(caller, file_id)
    def open_object(path, byte_range=None):
        return oss_client.get_object(oss.models.GetObjectRequest(bucket=settings.ALIYUN_OSS_BUCKET, key=path,
            **({"range_header": byte_range} if byte_range else {}))).body
    return (stream_image_content(record, open_object) if record.file_type == "image"
            else stream_open_audio_video(record, open_object, range_header))
