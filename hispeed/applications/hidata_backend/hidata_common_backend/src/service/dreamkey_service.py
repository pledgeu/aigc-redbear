"""Application-owned Seedance preflight, Draft identity and frozen cost quotes."""
from copy import deepcopy
from decimal import Decimal, ROUND_CEILING
from datetime import timedelta

from django.utils import timezone

from applications.hidata_backend.shared.providers import dreamkey as contract
from ..model.open_platform_model import OpenGeneration
from ..utils.exception import BusinessException


def public_error(task):
    import re
    match = re.search(r"错误码：([A-Za-z0-9_.-]{1,100})", task.error_message or "")
    # An upstream code may contain the channel name or an internal routing ID.
    # Classify it here, but only return locally defined codes and messages.
    internal = (match[1] if match else getattr(task, "error_code", None) or "").lower()
    # The production router wraps the terminal failure and removes the original
    # error code from the human-readable message. Never echo that private text.
    route = (getattr(task, "provider_result_snapshot", None) or {}).get("_provider_route") or {}
    history = route.get("failure_history") or []
    last = history[-1] if isinstance(history, list) and history and isinstance(history[-1], dict) else {}
    if (internal == "provider_balance_insufficient" or "供应商余额不足" in (task.error_message or "")
            or last.get("error_code") == "PROVIDER_BALANCE_INSUFFICIENT"):
        code = "PROVIDER_BALANCE_INSUFFICIENT"
        message = "模型服务额度不足，请联系平台管理员处理。"
    elif internal == "generation_access_denied" or last.get("error_code") == "GENERATION_ACCESS_DENIED":
        code = "GENERATION_ACCESS_DENIED"
        message = "本次视频生成请求被拒绝，请保留任务号并联系平台核实该功能的可用性。"
    elif internal.startswith(("invalidparameter", "invalid_parameter")):
        code = "InvalidParameter"
        message = "Seedance 参数或素材组合无效，请检查模式、时长、比例及 Draft 设置。"
    elif "privacy" in internal:
        code = "INPUT_PRIVACY_POLICY_VIOLATION"
        message = "参考素材未通过隐私审核，请检查肖像授权并使用已获授权的素材。"
    elif any(word in internal for word in ("content", "safety", "moderation")):
        code = "CONTENT_POLICY_VIOLATION"
        message = "提示词或参考素材未通过内容审核，请调整后再试。"
    elif internal in {"expired", "taskexpired"}:
        code = "TaskExpired"
        message = "Seedance 任务已超过有效期。"
    else:
        code = "generation_failed"
        message = "Seedance 任务失败，请凭任务号联系支持。"
    return {"code": code, "message": message, "retryable": False}


def checkpoint(task):
    """Read the saved receipt without changing either runtime's task identity."""
    saved = getattr(task, "provider_result_snapshot", None)
    if isinstance(saved, dict):
        route = saved.get("_provider_route") or {}
        response = route.get("response") or saved
        result = response.get("result") if isinstance(response, dict) else None
        return {"provider_task_id": getattr(task, "provider_task_id", None) or route.get("provider_task_id"),
            "result": result or (response if isinstance(response, dict) and response.get("videos") else {})}
    summary = getattr(task, "result_summary", None) or {}
    if summary.get("_provider_job"):
        return summary["_provider_job"]
    return {"provider_task_id": getattr(task, "provider_task_id", None) or summary.get("provider_task_id"),
        "result": summary}


def input_access(record):
    """Bridge local development inputs to private OSS; production already uses OSS."""
    from .showcase_storage import ShowcaseStorage
    ensure_media_info(record)
    if record.storage_type == "local" and (record.metadata or {}).get("hispeed_local"):
        if not (record.metadata or {}).get("dreamkey_oss_copy"):
            import alibabacloud_oss_v2 as oss
            from ..config.oss_client import oss_client
            from ..config.settings import settings
            from .open_local_storage import _path
            from ..model.files_model import File
            try:
                with _path(record.storage_path).open("rb") as stream:
                    oss_client.put_object(oss.models.PutObjectRequest(bucket=settings.ALIYUN_OSS_BUCKET,
                        key=record.storage_path, body=stream, content_length=record.file_size,
                        content_type=record.mime_type, acl="private"))
            except Exception:
                raise BusinessException("Seedance 素材需要可访问的云存储，请检查 OSS 配置", 503) from None
            metadata = {**(record.metadata or {}), "dreamkey_oss_copy": True}
            File.objects.filter(pk=record.pk, user_id=record.user_id).update(metadata=metadata)
            record.metadata = metadata
    return ShowcaseStorage.build_access_url(record.storage_path, public_endpoint=True, expires=timedelta(days=4))


def ensure_media_info(record):
    """Existing app-owned files predate media probes; inspect them on first reuse."""
    cached = (record.metadata or {}).get("media_info") or {}
    if cached:
        if record.file_type == "video":
            if ("video_codecs" in cached and record.metadata.get("duration")
                    and record.metadata.get("duration_source") in {"ffprobe_upload", "ffprobe_backfill"}):
                return
        elif record.file_type != "audio" or record.mime_type != "audio/mpeg" or cached.get("decoded_samples"):
            return
    import tempfile
    import alibabacloud_oss_v2 as oss
    from ..config.oss_client import oss_client
    from ..config.settings import settings
    from ..model.files_model import File
    from ..utils.seedance_media import media_info
    body = None
    if not 0 < record.file_size <= 200 * 1024**2:
        raise BusinessException("素材超过 Seedance 文件大小限制", 413)
    try:
        if record.storage_type == "local" and (record.metadata or {}).get("hispeed_local"):
            from .open_local_storage import _path
            with _path(record.storage_path).open("rb") as stream:
                info = media_info(stream, record.mime_type, record.file_ext)
        else:
            body = oss_client.get_object(oss.models.GetObjectRequest(bucket=settings.ALIYUN_OSS_BUCKET,
                key=record.storage_path)).body
            with tempfile.TemporaryFile() as stream:
                count = 0
                for chunk in body.iter_bytes():
                    count += len(chunk)
                    if count > record.file_size:
                        raise ValueError()
                    stream.write(chunk)
                if count != record.file_size:
                    raise ValueError()
                stream.seek(0)
                info = media_info(stream, record.mime_type, record.file_ext)
        if not info:
            raise ValueError()
    except Exception:
        raise BusinessException("无法读取参考素材的尺寸或时长，请重新上传", 422) from None
    finally:
        if body is not None:
            body.close()
    metadata = {**(record.metadata or {}), "media_info": info}
    if "duration" in info:
        metadata["duration"] = info["duration"]
        if record.file_type == "video":
            metadata["duration_source"] = "ffprobe_backfill"
    elif record.file_type == "video":
        raise BusinessException("无法读取视频时长，请重新上传", 422)
    File.objects.filter(pk=record.pk, user_id=record.user_id).update(metadata=metadata)
    record.metadata = metadata


def draft_source(user_id, task_id, *, app_id=None):
    query = OpenGeneration.objects.select_related("task", "task__model").filter(
        task__user_id=user_id, task__status="success", task__model__code=contract.CODE)
    if app_id is not None:
        query = query.filter(application_id=app_id)
    # Production uses a bigint PK and public task_no, development uses task_id.
    from ..model.generation_model import GenerateTask
    field = "task_no" if any(f.name == "task_no" for f in GenerateTask._meta.fields) else "task_id"
    row = query.filter(**{"task__" + field: task_id}).first()
    if row is None or (app_id is not None and row.snapshot.get("_seedance_deleted")) or not (row.task.params or {}).get("draft"):
        raise BusinessException("Draft 不存在、未完成或不属于当前应用", 404)
    if row.task.created_at < timezone.now() - timedelta(days=14):
        raise BusinessException("Draft 已超过 14 天有效期", 422)
    inputs = row.task.input_files
    roles = ("reference_video", "input_video", "first_frame", "last_frame", "reference_image",
             "input_image", "reference_audio", "input_audio")
    if not isinstance(inputs, list) or any(not isinstance(item, dict) or item.get("role") not in roles
                                          for item in inputs):
        raise BusinessException("Draft 原素材信息不完整，无法确认计价档位", 422)
    job = checkpoint(row.task)
    provider_id = job.get("provider_task_id")
    if not provider_id:
        raise BusinessException("Draft 原任务回执尚未完整", 503)
    return row.task, provider_id


def prepare(caller, params, inputs):
    contract.validate(params, [item.role for item in inputs])
    if params.get("callback_url"):
        from .seedance_callbacks import validate_destination
        validate_destination(caller, params["callback_url"])
    if params.get("draft_task_id"):
        draft_source(caller.user_id, params["draft_task_id"], app_id=caller.app_id)
    # Frame mode is selected by its image roles. Omit the implicit omni
    # option before enqueueing, including for workers from earlier releases.
    cleaned = {k: v for k, v in params.items() if k != "callback_url"}
    if cleaned.get("omni_reference_task_type") == "auto" and any(item.role == "first_frame" for item in inputs):
        cleaned.pop("omni_reference_task_type")
    return cleaned


def validate_materials(params, files):
    """Validate trusted upload/probe metadata before freezing any balance."""
    contract.validate(params, [item["role"] for item in files])
    for item in files:
        kind = item.get("file_type")
        mime = item.get("mime_type", "")
        allowed = {"image": {"image/jpeg", "image/png", "image/webp", "image/bmp", "image/tiff", "image/gif", "image/heic", "image/heif"},
            "video": {"video/mp4", "video/quicktime"}, "audio": {"audio/wav", "audio/x-wav", "audio/mpeg"}}
        if mime not in allowed.get(kind, set()):
            raise BusinessException("参考素材格式不符合 Seedance 2.5 要求", 422)
        limit = {"image": 30 * 1024**2 - 1, "video": 200 * 1024**2, "audio": 15 * 1024**2}[kind]
        if not 0 < item.get("file_size", 0) <= limit:
            raise BusinessException("参考素材超过 Seedance 2.5 文件大小限制", 413)
        if kind in {"image", "video"}:
            info = item.get("media_info") or {}
            width, height = info.get("width", 0), info.get("height", 0)
            if not (300 <= width <= 6000 and 300 <= height <= 6000 and 0.4 <= width / height <= 2.5):
                raise BusinessException("参考图片/视频两边需为 300–6000px，比例为 0.4–2.5", 422)
            if kind == "video":
                container = "mp4" if mime == "video/mp4" else "mov"
                if (info.get("container") != container or not info.get("video_codecs")
                        or any(c not in {"h264", "hevc"} for c in info["video_codecs"])):
                    raise BusinessException("参考视频需为 MP4/MOV，视频编码仅支持 H.264 或 H.265", 422)
                if any(c not in {"aac", "mp3"} and not (container == "mov" and c.startswith("pcm_"))
                       for c in info.get("audio_codecs", [])):
                    raise BusinessException("视频音轨支持 AAC、MP3，MOV 还支持 PCM", 422)
            if kind == "video" and (not 407696 <= width * height <= 8847360 or not 24 <= info.get("fps", 0) <= 60):
                raise BusinessException("参考视频需为 24–60fps，且总像素符合官方规格", 422)
    for kind, roles, lower, upper in (
        ("video", {"reference_video"}, 4 if params.get("omni_reference_task_type") == "edit" else 2, 30),
        ("audio", {"reference_audio"}, 2, 30),
    ):
        selected = [item for item in files if item["role"] in roles]
        durations = []
        for item in selected:
            try:
                seconds = Decimal(str(item.get("duration")))
                if not seconds.is_finite() or not lower <= seconds <= upper:
                    raise ValueError()
                durations.append(seconds)
            except Exception:
                raise BusinessException(f"参考{kind}时长必须在 {lower}–{upper} 秒之间，且需可读取时长", 422) from None
        if sum(durations) > 30:
            raise BusinessException(f"参考{kind}总时长不得超过 30 秒", 422)


def _video_seconds(seconds, videos, *, edit):
    if not videos:
        return seconds, 0
    durations = [Decimal(str(item["duration"])) for item in videos]
    # A draft receipt may round an edit to whole seconds. Budget at least the
    # longest measured clip and one input second per output second.
    if edit:
        seconds = max(seconds, max(durations))
    return seconds, max(sum(durations), seconds)


def _draft_seconds(source, provider_id):
    """Only reduce a successful draft's hold using its own receipt and frozen probes."""
    params = source.params or {}
    requested = params.get("duration")
    fixed = requested if type(requested) is int and 4 <= requested <= 30 else 0
    videos = [{**item, "role": "reference_video"} for item in source.input_files
              if item["role"] in {"reference_video", "input_video"}]
    fallback = (fixed or 30, 30 if videos else 0)
    result = checkpoint(source).get("result")
    if (not isinstance(result, dict) or result.get("provider_task_id") != provider_id
            or result.get("model", contract.MODEL_ID) != contract.MODEL_ID):
        return fallback
    metadata = result.get("provider_metadata")
    if (not isinstance(metadata, dict) or metadata.get("draft") is not True
            or metadata.get("resolution") != "480p" or metadata.get("model_code", contract.CODE) != contract.CODE
            or metadata.get("task_status", "succeeded") not in ("succeeded", "completed", "success")):
        return fallback
    duration = metadata.get("duration")
    if type(duration) is not int or not 4 <= duration <= 30:
        return fallback
    if videos:
        fallback = (max(fallback[0], duration), 30)
        # Older snapshots can contain only a header duration. The trusted
        # upload/backfill probe stores the measured value in both fields.
        try:
            if any(item.get("file_type") != "video" or type(item.get("duration")) not in (int, float)
                   or item["duration"] != item["media_info"]["duration"] for item in videos):
                return fallback
            validate_materials(params, videos)
        except (BusinessException, ValueError, KeyError, TypeError, AttributeError):
            return fallback
    return _video_seconds(max(fixed, duration), videos, edit=params.get("omni_reference_task_type") == "edit")


def quoted_config(config, params, files, *, user_id):
    validate_materials(params, files)
    if params.get("draft_task_id"):
        source, provider_id = draft_source(user_id, params["draft_task_id"])
        seconds, input_seconds = _draft_seconds(source, provider_id)
    else:
        videos = [item for item in files if item["role"] == "reference_video"]
        duration = params.get("duration", -1)
        edit = params.get("omni_reference_task_type") == "edit"
        seconds = 30 if duration == -1 else duration
        seconds, input_seconds = _video_seconds(0 if edit else seconds, videos, edit=edit)
    has_video = input_seconds > 0
    resolution = params.get("resolution", "720p")
    token_count = (Decimal(contract.TOKENS_PER_SECOND[resolution]) *
        Decimal(seconds + input_seconds) * Decimal("1.1")).to_integral_value(rounding=ROUND_CEILING)
    estimate = contract.cost(token_count, resolution, has_video)
    result = deepcopy(config)
    result.update(currency="CNY", cost_basis="effective",
        quote_rule={"strategy": "fixed", "price": str(estimate)},
        settlement_rule={"strategy": "fixed", "price": str(estimate)},
        provider_price_snapshot={"rates": deepcopy(contract.RATES), "video_rates": deepcopy(contract.VIDEO_RATES),
            "source": contract.ENDPOINT + "/models/" + contract.MODEL_ID})
    return result


def provider_payload(task, payload):
    """Map published scalar parameters without letting callers set private fields."""
    params = task.params or {}
    # The generic capability filter may omit a native field. Use exactly the
    # validated task snapshot that was priced, including false and zero.
    for name in contract.NATIVE_FIELDS:
        if name in params:
            payload[name] = params[name]
        else:
            payload.pop(name, None)
    options = {name: params[name] for name in contract.OPTION_FIELDS if name in params and name != "callback_url"}
    if params.get("draft_task_id"):
        source, provider_id = draft_source(task.user_id, params["draft_task_id"])
        from .seedance_receipts import channel
        origin = channel(getattr(source, "result_summary", None), provider_id)
        if not origin:
            raise BusinessException("Draft 来源不一致，请核对原任务", 422)
        options["_draft_channel"] = origin
        options["draft_task_id"] = provider_id
        options["_draft_has_video"] = any(item["role"] in {"reference_video", "input_video"} for item in source.input_files)
        for name in contract.REUSE_FORBIDDEN:
            payload.pop(name, None)
    frozen = ((task.pricing_snapshot or {}).get("model_pricing") or {}).get("provider_price_snapshot") or {}
    has_video = options.get("_draft_has_video") or any(i["role"] == "reference_video" for i in task.input_files)
    options["_token_rates"] = frozen.get("video_rates" if has_video else "rates")
    payload["provider_options"] = options
    payload["prompt"] = task.prompt
    return payload
