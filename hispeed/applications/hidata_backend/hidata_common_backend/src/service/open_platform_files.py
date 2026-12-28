from collections import Counter

from django.db.models import Exists, F, OuterRef, Q

from .open_platform_errors import OpenError, missing
from ..config.model_capabilities import get_model_capabilities
from ..model.files_model import File
from ..model.generation_model import GenerateTaskOutput
from ..model.open_platform_model import OpenApplicationFile, OpenGeneration
from ..utils.exception import BusinessException
from .billing_read_snapshot import consistent_billing_read
from .files_service import FileService
from .open_inference_access import restrict

_UNRESOLVED = object()


def upload(caller, file):
    result = FileService.upload_file(caller.user_id, file, open_application_id=caller.app_id)
    return {"file_id": result.id, "type": result.file_type, "mime_type": result.mime_type,
            "size_bytes": result.file_size, "name": result.original_name, "created_at": result.created_at}


def application_file(caller, file_id):
    require_app_files(caller.user_id, caller.app_id, [file_id], caller=caller)
    record = File.objects.filter(pk=file_id, user_id=caller.user_id, status=1,
                                 file_type__in=["image", "audio", "video"]).first()
    if record is None:
        raise BusinessException("素材不存在或未授权", 404)
    return record


def describe_file(caller, file_id):
    return _file_info(application_file(caller, file_id))


def _file_info(record):
    return {"file_id": record.pk, "type": record.file_type, "mime_type": record.mime_type,
            "size_bytes": record.file_size, "name": record.original_name or f"素材 {record.pk}",
            "created_at": record.created_at}


@consistent_billing_read
def list_application_files(caller, *, limit, offset, media_type=None):
    # Page the file table so multiple references to one file cannot duplicate it.
    # No materialization of the application's full task/file history in Python.
    uploads = OpenApplicationFile.objects.filter(application_id=caller.app_id)
    tasks = OpenGeneration.objects.filter(
        application_id=caller.app_id, task__user_id=caller.user_id, task__status="success",
    ).filter(Q(snapshot___console_archived=False) | ~Q(snapshot__has_key="_console_archived"))
    tasks = restrict(caller, tasks)
    outputs = GenerateTaskOutput.objects.filter(
        task_id__in=tasks.values("task_id"), user_id=caller.user_id, file__file_type=F("output_type"),
        output_type__in=("image", "audio", "video"),
    )
    records = File.objects.filter(
        Q(pk__in=uploads.values("file_id")) | Q(pk__in=outputs.values("file_id")),
        user_id=caller.user_id, status=1, file_type__in=("image", "audio", "video"),
        file_size__gt=0, mime_type__isnull=False,
    )
    if media_type:
        records = records.filter(file_type=media_type)
    page = records.annotate(
        is_upload=Exists(uploads.filter(file_id=OuterRef("pk"))),
    ).only("id", "file_type", "mime_type", "file_size", "original_name", "created_at").order_by("-created_at", "-id")
    return {
        "items": [{**_file_info(record), "source": "upload" if record.is_upload else "generation"}
                  for record in page[offset:offset + limit]],
        "total": records.count(),
    }


def stream_file(record, range_header=None):
    """Read only an already authorized record; never expose storage URLs."""
    import alibabacloud_oss_v2 as oss
    from ..config.oss_client import oss_client
    from ..config.settings import settings
    from ..utils.oss_util import OssUtil
    from .media_content_service import stream_image_content, stream_open_audio_video

    def open_object(path, byte_range=None):
        if record.storage_type == "local" and (record.metadata or {}).get("hispeed_local"):
            from .open_local_storage import open_object as open_local
            try:
                return open_local(path, byte_range)
            except FileNotFoundError:
                raise missing() from None
        key = OssUtil._validate_object_key(path)
        try:
            result = oss_client.get_object(oss.models.GetObjectRequest(bucket=settings.ALIYUN_OSS_BUCKET, key=key,
                **({"range_header": byte_range} if byte_range else {})))
            if byte_range and result.content_range != f"bytes {byte_range[6:]}/{record.file_size}":
                result.body.close()
                raise OpenError(503, "download_unavailable", "文件范围暂不可用", retryable=True)
            return result.body
        except oss.exceptions.ServiceError as exc:
            if exc.status_code == 404:
                raise missing() from None
            raise OpenError(503, "download_unavailable", "文件暂不可用", retryable=True) from None

    if record.file_type == "image":
        return stream_image_content(record, open_object)
    return stream_open_audio_video(record, open_object, range_header)


def require_app_files(user_id, app_id, file_ids, *, caller=None):
    """Resolve both uploaded inputs and successful outputs produced by this application."""
    wanted = set(file_ids)
    if not wanted:
        return
    uploads = OpenApplicationFile.objects.filter(application_id=app_id, file_id__in=wanted, file__user_id=user_id)
    uploaded = uploads.filter(file__status=1).values_list("file_id", flat=True)
    missing = wanted.difference(uploaded)
    if missing:
        tasks = OpenGeneration.objects.filter(application_id=app_id, task__user_id=user_id,
                                              task__status="success")
        tasks = restrict(caller, tasks).values("task_id")
        outputs = GenerateTaskOutput.objects.filter(
            task_id__in=tasks, file_id__in=missing, user_id=user_id, file__user_id=user_id,
            file__file_type=F("output_type"), output_type__in=["image", "video", "audio"],
        )
        missing.difference_update(outputs.filter(file__status=1).values_list("file_id", flat=True))
        if missing:
            known = set(uploads.filter(file_id__in=missing).values_list("file_id", flat=True))
            known.update(outputs.filter(file_id__in=missing).values_list("file_id", flat=True))
            if known == missing:
                raise BusinessException("应用素材已失效", 422)
            raise BusinessException("素材不存在或未授权", 404)


def file_rules(publication, *, runtime=_UNRESOLVED):
    if publication.model.code == "dreamkey-seedance-2-5":
        from applications.hidata_backend.shared.providers.dreamkey import file_rules
        return file_rules()
    from .open_runtime_service import runtime_connection
    if runtime is _UNRESOLVED:
        runtime = runtime_connection(getattr(publication, "open_media_connection_id", None))
    if runtime:
        return runtime.catalog["file_inputs"]
    from .generation_policy import GENERATION_TASK_RULES, GENERATION_ROLE_FILE_TYPES, GENERATION_TEXT_IMAGE_MODEL_CODES
    task = GENERATION_TASK_RULES[publication.task_type]
    if publication.task_type == "text_to_text" and publication.model.code not in GENERATION_TEXT_IMAGE_MODEL_CODES:
        return {"min_files": 0, "max_files": 0, "roles": []}
    caps = get_model_capabilities(publication.model.code, publication.model.provider.code)
    if publication.task_type in {"text_to_audio", "text_to_text", "video_to_video"}:
        limits = {"image": caps.get("max_reference_images"), "audio": caps.get("max_reference_audios"),
                  "video": caps.get("max_reference_videos")}
        roles = []
        for role in sorted(task["allowed_roles"]):
            kind = GENERATION_ROLE_FILE_TYPES[role]
            if kind not in (publication.model.input_types or []):
                continue
            maximum = 1 if role == "input_video" else limits[kind]
            maximum = min(task["max_files"], maximum if type(maximum) is int else task["max_files"])
            if maximum > 0:
                roles.append({"role": role, "type": kind, "required": False, "max_count": maximum})
        groups = [[r["role"] for r in roles if r["type"] == "video"]] if publication.task_type == "video_to_video" else []
        return {"min_files": task["min_files"], "max_files": min(task["max_files"], sum(r["max_count"] for r in roles)),
                "roles": roles, "required_groups": groups}
    if publication.task_type not in {"image_to_image", "image_to_video"}:
        return {"min_files": 0, "max_files": 0, "roles": []}
    if getattr(publication, "open_media_connection_id", None):
        return {"min_files": 1, "max_files": 1, "roles": [
            {"role": "first_frame", "type": "image", "required": True, "max_count": 1}]}
    modes = set(caps.get("modes") or [])
    if publication.task_type == "image_to_image":
        maximum = min(16, caps.get("max_reference_images") or 1)
        return {"min_files": 1, "max_files": maximum, "roles": [
            {"role": "reference_image", "type": "image", "required": True, "max_count": maximum}]}
    roles = []
    reference_mode = "reference_to_video" in modes
    requires_last_frame = "first_last" in modes and not (modes & {"image_to_video", "reference_to_video"})
    if not reference_mode or modes & {"image_to_video", "first_last"}:
        roles.append({"role": "first_frame", "type": "image", "required": not reference_mode, "max_count": 1})
    if "first_last" in modes:
        roles.append({"role": "last_frame", "type": "image", "required": requires_last_frame, "max_count": 1})
    if reference_mode:
        roles.append({"role": "reference_image", "type": "image", "required": not roles,
                      "max_count": min(50, caps.get("max_reference_images") or 1)})
    maximum = min(50, caps.get("max_reference_images") or sum(role["max_count"] for role in roles))
    image_roles = [role["role"] for role in roles if role["role"] in {"first_frame", "reference_image"}]
    audio_maximum = caps.get("max_reference_audios")
    if ("reference_audio" in task["allowed_roles"] and "audio" in (publication.model.input_types or [])
            and type(audio_maximum) is int and audio_maximum > 0):
        audio_maximum = min(task["max_files"], audio_maximum)
        roles.append({"role": "reference_audio", "type": "audio", "required": False, "max_count": audio_maximum})
        maximum = min(task["max_files"], maximum + audio_maximum)
        materials = caps.get("max_reference_materials")
        if type(materials) is int and materials > 0:
            maximum = min(maximum, materials)
    return {"min_files": 2 if requires_last_frame else 1, "max_files": maximum, "roles": roles,
            "required_groups": [image_roles] if image_roles else []}


def validate_owned_file_types(caller, publication, inputs, rules):
    """Call after application ownership checks; errors contain only owned IDs and
    published role names, never raw validation exceptions or supplier details.
    """
    if not inputs:
        return
    records = File.objects.filter(pk__in=[item.file_id for item in inputs], user_id=caller.user_id, status=1).in_bulk()
    roles = {role["role"]: role for role in rules["roles"]}
    for index, item in enumerate(inputs):
        record, role = records.get(item.file_id), roles[item.role]
        if record is None:
            raise OpenError(404, "not_found", "素材不存在或未授权")
        details = {"field": f"input_files[{index}]", "file_id": item.file_id, "role": role["role"], "expected_type": role["type"]}
        if record.file_type != role["type"]:
            raise OpenError(422, "invalid_file_type", f"素材角色 {role['role']} 需要 {role['type']} 类型文件，请更换素材",
                details={**details, "actual_type": record.file_type})
        if record.file_type not in (publication.model.input_types or []):
            raise OpenError(422, "invalid_file_type", "此模型不接受该类型的输入素材", details=details)
        if role.get("max_bytes") is not None and record.file_size > role["max_bytes"]:
            raise OpenError(413, "file_too_large", "素材超过此模型允许的文件大小，请压缩或更换素材",
                details={**details, "max_bytes": role["max_bytes"]})


def validate_file_roles(inputs, rules):
    if not rules["min_files"] <= len(inputs) <= rules["max_files"]:
        raise ValueError("输入素材数量不符合模型要求")
    counts = Counter(item.role for item in inputs)
    for field in {r["field"] for r in rules["roles"] if "field" in r}:
        bindings = [r for r in rules["roles"] if r.get("field") == field]
        if sum(counts[r["role"]] for r in bindings) > bindings[0]["max_count"]:
            raise ValueError("同一附件字段的素材总数超过模型限制")
    for role in rules["roles"]:
        count = counts.pop(role["role"], 0)
        if count > role["max_count"] or (role["required"] and not count):
            raise ValueError(f"素材角色 {role['role']} 数量不符合模型要求")
    if counts:
        raise ValueError("模型不支持指定的素材角色")
    roles = {item.role for item in inputs}
    if any(not roles.intersection(group) for group in rules.get("required_groups", [])):
        raise ValueError("缺少模型要求的附件素材")
    if "last_frame" in roles and "first_frame" not in roles:
        raise ValueError("尾帧需要同时提供首帧")
    if "reference_image" in roles and roles.intersection({"first_frame", "last_frame"}):
        raise ValueError("请选择参考图模式或首尾帧模式")
