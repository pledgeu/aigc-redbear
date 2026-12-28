"""Ark-shaped requests over HiSpeed's existing task, ownership and wallet ledger."""
import hashlib
import json
import secrets
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from ..model.generation_model import GenerateTask, GenerateTaskOutput

from applications.hidata_backend.shared.providers import dreamkey as contract
from ..model.open_platform_model import OpenGeneration
from ..model.files_model import File
from ..schema.open_platform_schema import GenerationRequest
from ..utils.exception import BusinessException
from . import open_generation_reads as reads
from . import open_platform_service as native
from . import open_task_contract as tasks
from .billing_read_snapshot import consistent_billing_read
from . import seedance_inputs as assets
from . import seedance_public


def parse(body):
    if not isinstance(body, dict) or set(body) - ({"model", "content", "tools", "max_points"} | set(contract.PARAMETERS) - {"web_search", "draft_task_id"}):
        assets.invalid("请求包含不支持的 Seedance 字段")
    if body.get("model") not in (contract.CODE, contract.MODEL_ID):
        raise native.OpenError(404, "model_not_found", "此入口仅提供 Seedance 2.5")
    content = body.get("content")
    if not isinstance(content, list) or not content:
        assets.invalid("content 需包含文本、素材或一个 Draft 任务")
    params = {key: value for key, value in body.items() if key in contract.PARAMETERS}
    if "tools" in body:
        if body["tools"] not in ([], [{"type": "web_search"}]):
            assets.invalid("tools 仅支持 web_search")
        params["web_search"] = bool(body["tools"])
    prompt, inputs = [], []
    implicit_frame = False
    for item in content:
        if not isinstance(item, dict) or not isinstance(item.get("type"), str):
            assets.invalid()
        kind = item.get("type")
        if kind == "text" and set(item) == {"type", "text"} and isinstance(item["text"], str):
            prompt.append(item["text"])
        elif kind == "draft_task" and set(item) == {"type", "draft_task"} and len(content) == 1:
            draft = item["draft_task"]
            if not isinstance(draft, dict) or set(draft) != {"id"}:
                assets.invalid()
            params["draft_task_id"] = draft["id"]
        elif kind in {"image_url", "video_url", "audio_url"} and not set(item) - {"type", kind, "role"}:
            source = item.get(kind)
            if not isinstance(source, dict) or set(source) not in ({"url"}, {"file_id"}):
                assets.invalid()
            media = kind.split("_")[0]
            role = item.get("role", "first_frame" if media == "image" else "reference_" + media)
            allowed = {"image": {"first_frame", "last_frame", "reference_image"}, "video": {"reference_video"}, "audio": {"reference_audio"}}
            if not isinstance(role, str) or role not in allowed[media] or (media != "image" and "role" not in item):
                assets.invalid("素材 role 与类型不匹配")
            implicit_frame |= media == "image" and "role" not in item
            if "url" in source:
                asset_id = assets.source_id(source["url"], media)
                if asset_id is not None:
                    source = {"file_id": asset_id}
            if "file_id" in source and (type(source["file_id"]) is not int or not 0 < source["file_id"] < 2**63):
                assets.invalid()
            inputs.append({"kind": media, "role": role, **source})
        else:
            assets.invalid()
    if implicit_frame and len(inputs) != 1:
        assets.invalid("仅单张首帧可省略 role；首尾帧及参考素材必须标明角色")
    try:
        text, params = contract.prompt_options("\n".join(prompt).strip(), params)
    except ValueError as exc:
        raise native.OpenError(422, "invalid_parameter", str(exc)) from None
    if len(text) > 20000 or not (text or inputs or params.get("draft_task_id")):
        assets.invalid("需提供提示词或参考素材，提示词最多 20000 字符")
    try:
        contract.validate(params, [item["role"] for item in inputs])
        # Validate max_points and prompt before importing remote bytes.
        GenerationRequest(model=contract.MODEL_ID, prompt=text or "参考素材生成", parameters=params,
            max_points=body.get("max_points"))
    except ValueError as exc:
        raise native.OpenError(422, "invalid_parameter", str(exc) if not hasattr(exc, "errors") else "请求参数无效") from None
    return params, text or contract.EMPTY_PROMPT, inputs


def create(caller, body, idempotency_key):
    from .open_platform_files import upload, require_app_files
    from .open_platform_limits import enforce_submission_limits
    from .open_compat_service import _active_caller
    if caller.key_id is not None:
        _active_caller(caller)
    native.access.require_model(caller, contract.MODEL_ID)
    digest = hashlib.sha256(json.dumps({"protocol": "seedance_v1", "body": body}, sort_keys=True,
        separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    key = idempotency_key or "seedance:" + secrets.token_hex(24)
    key_digest = native._digest(key)
    links = OpenGeneration.objects.filter(application_id=caller.app_id, idempotency_digest=key_digest)

    def replay(prior):
        if prior.request_hash != digest:
            raise native.OpenError(409, "idempotency_conflict", "同一幂等键已用于其他请求")
        return reads.one(prior, native.access.bind(caller))

    prior = links.first()
    if prior:
        return replay(prior)
    # New validation rules must not invalidate an exact replay of an accepted task.
    params, prompt, inputs = parse(body)
    if not params.get('draft_task_id'):
        # Pin official defaults before the supplier gateway can supply its own.
        # Draft finalization must omit the parameters inherited from its sample.
        params = {**contract.PUBLIC_DEFAULTS, **params}
    if "callback_url" in params:
        from .seedance_callbacks import validate_destination
        validate_destination(caller, params["callback_url"])
    native._publication(caller.user_id, contract.MODEL_ID)
    from .dreamkey_service import prepare
    prepare(caller, params, []) if params.get("draft_task_id") else None
    # Only remote imports need preflight. Native admission already checks
    # idempotency before counting the owner's outstanding jobs.
    if inputs:
        try:
            with transaction.atomic():
                enforce_submission_limits(caller)
        except BusinessException as exc:
            # A concurrent winner can take the final slot while we wait for
            # the owner lock. Replay it before reporting a quota rejection.
            prior = links.first() if exc.status_code == 429 and idempotency_key else None
            if prior:
                return replay(prior)
            raise
    created: list[File] = []
    files: list[dict] = []
    try:
        for item in inputs:
            if "file_id" in item:
                file_id = item["file_id"]
                require_app_files(caller.user_id, caller.app_id, [file_id], caller=caller)
                if not any(saved["file_id"] == file_id for saved in files):
                    files.append({"file_id": file_id, "role": item["role"]})
                    continue
                # Native tasks require unique file rows, while Ark permits identical
                # first/last frames. Import the repeated bytes as a new owned file.
                from .dreamkey_service import input_access
                record = File.objects.get(pk=file_id, user_id=caller.user_id, status=1)
                url = input_access(record)
            else:
                url = item["url"]
            uploaded = assets.materialize(url, item["kind"])
            try:
                result = upload(caller, uploaded)
            finally:
                uploaded.file.close()
            file_id = result["file_id"]
            created.append(File.objects.get(pk=file_id, user_id=caller.user_id))
            files.append({"file_id": file_id, "role": item["role"]})
        request = GenerationRequest(model=contract.MODEL_ID, prompt=prompt, parameters=params, input_files=files,
            max_points=body.get("max_points"))
        return native.create(caller, request, key, request_fingerprint=digest)
    finally:
        # Concurrent identical requests can import different objects. Only the
        # winning task's inputs survive; never delete media after a commit.
        if created:
            link = links.first()
            used = {item["file_id"] for item in (link.snapshot.get("input_files", []) if link and link.task_id else [])}
            for record in created:
                if record.pk not in used:
                    try:
                        if record.storage_type == "local" and (record.metadata or {}).get("hispeed_local"):
                            from .open_local_storage import remove_file
                            remove_file(record)
                        else:
                            from ..utils.oss_util import oss_util
                            oss_util.delete_object(record.storage_path)
                        File.objects.filter(pk=record.pk, user_id=caller.user_id).delete()
                    except Exception:
                        import logging
                        logging.getLogger(__name__).warning("seedance_input_cleanup_pending", extra={"file_id": record.pk})


EXPIRED_ERROR = Q(task__status="failed", task__error_message__iregex=r"错误码：(TaskExpired|Expired)）")


def visible(caller):
    now = timezone.now()
    # The polling and list responses never render the prompt, input files,
    # publication, full price snapshot or model catalogue. Mutations lock a
    # fresh, unprojected link in find_task below.
    return (reads.scoped(caller).select_related("task").only(
                tasks.NUMBER_LOOKUP, f"task__{tasks.JOB_FIELD}", "task__params", "task__status",
                "task__provider_task_id", "task__error_code", "task__error_message",
                "task__created_at", "task__updated_at", "task__cost_point", "task__quoted_point",
            ).filter(public_model__in=(contract.CODE, contract.MODEL_ID))
            .exclude(snapshot__has_key="_seedance_deleted")
            .filter(Q(task__created_at__gt=now - timedelta(days=7)) |
                    Q(task__params__draft=True, task__created_at__gt=now - timedelta(days=14)))
            .exclude(task__status="cancelled", task__finished_at__lte=now - timedelta(hours=24)))


def find_task(caller, task_id, *, lock=False):
    query = visible(caller).filter(**{tasks.NUMBER_LOOKUP: task_id})
    if lock:
        # Some deployments use a schema-qualified db_table. PostgreSQL rejects
        # FOR UPDATE OF "schema"."table". Lock the scoped link only, then lock
        # the task explicitly when cancellation also needs a task lock.
        query = OpenGeneration.objects.select_for_update().filter(pk__in=query.values("pk"))
    link = query.first()
    if link is None or (lock and link.snapshot.get("_seedance_deleted")):
        raise native.missing()
    return link


@transaction.atomic
def delete_task(caller, task_id):
    from .generation_service import GenerateService
    link = find_task(caller, task_id, lock=True)
    task = GenerateTask.objects.select_for_update().get(pk=link.task_id, user_id=caller.user_id)
    if task.status == "pending":
        # Pending also covers polling, retries and uncertain submissions. Never
        # refund an attempt that may already have reached the upstream queue.
        job = (getattr(task, "provider_result_snapshot", None) or {}).get("_provider_route") or (
            getattr(task, "result_summary", None) or {}).get("_provider_job") or {}
        if (task.provider_task_id or job.get("provider_task_id") or job.get("phase") not in (None, "ready")
                or "result" in job or job.get("reconciliation_required") or job.get("reconciliation_manual_required")
                or getattr(task, "attempt_count", 0) or getattr(task, "lease_expires_at", None)):
            raise native.OpenError(409, "task_running", "任务已开始执行，无法取消")
        GenerateService.cancel_task(caller.user_id, task_id)
    elif task.status in {"success", "failed", "cancelled"}:
        # Keep the native ledger, artifacts and idempotency reservation intact.
        link.snapshot = {**link.snapshot, "_seedance_deleted": True}
        link.snapshot.pop("_seedance_callback", None)
        link.save(update_fields=["snapshot"])
    else:
        raise native.OpenError(409, "task_running", "任务运行中，无法取消或删除")
    return {}


@consistent_billing_read
def list_tasks(caller, server, page_num, page_size, model, service_tier, status, task_ids):
    if service_tier != "default" or model not in (None, contract.CODE, contract.MODEL_ID):
        return {"total": 0, "items": []}
    query = visible(caller)
    if task_ids:
        query = query.filter(**{tasks.NUMBER_LOOKUP + "__in": task_ids})
    if status == "expired":
        query = query.filter(EXPIRED_ERROR)
    else:
        query = reads.filter_status(query, status)
        if status == "failed":
            query = query.exclude(EXPIRED_ERROR)
    total = query.count()
    offset = (page_num - 1) * page_size
    if offset >= total:
        return {"total": total, "items": []}
    links = list(query.order_by("-created_at", "-pk")[offset:offset + page_size])
    return {"total": total, "items": render(caller, links, server)}


def result(caller, task_id, server):
    return render(caller, [find_task(caller, task_id)], server)[0]


def retry_after(item):
    """Advisory only. Old fixed-interval clients can still read every status."""
    if item["status"] not in {"queued", "running"} or timezone.now().timestamp() - item["created_at"] < 30:
        return 5
    return 15 + hashlib.blake2s(item["id"].encode(), digest_size=1).digest()[0] % 5


def ark_result(item):
    result = {k: v for k, v in item.items() if k not in
              {"quoted_points", "charged_points", "reconciliation_required", "status_url"}}
    if result.get("error"):
        result["error"] = {k: result["error"][k] for k in ("code", "message")}
    return result


def render(caller, links, server):
    outputs = reads.output_files(links, caller)
    frames = set(GenerateTaskOutput.objects.filter(task_id__in=list(outputs), user_id=caller.user_id,
        output_type="image", metadata__role="last_frame").values_list("task_id", "file_id"))
    return [_render_one(caller, link, server, outputs.get(link.task_id, []), frames) for link in links]


def _render_one(caller, link, server, files, frames):
    from .open_compat_service import media_ticket, PREFIX
    from .dreamkey_service import checkpoint, public_error
    task = link.task
    status = reads.public_status(task)
    error = public_error(task) if status == "failed" else None
    task_id = tasks.number(task)
    receipt = checkpoint(task).get("result") or {}
    metadata = receipt.get("provider_metadata") or {}
    params = task.params or {}
    content = {}
    for file_id, kind in files:
        if kind != "video" and (link.task_id, file_id) not in frames:
            continue
        token = media_ticket(caller, task_id, file_id, seedance=True)
        url = f"{server}{PREFIX}/media/{task_id}/{file_id}?token={token}"
        content["video_url" if kind == "video" else "last_frame_url"] = url
    usage = receipt.get("usage") or {}
    echo = {key: params.get(key, contract.PUBLIC_DEFAULTS[key]) for key in
            ("priority", "execution_expires_after", "service_tier", "draft")}
    for key in ("safety_identifier", "draft_task_id"):
        if key in params:
            echo[key] = params[key]
    echo.update(seedance_public.receipt_fields(metadata))
    if "duration" in echo:
        echo.pop("frames", None)
    if error and error.get("code", "").lower() in {"expired", "taskexpired"}:
        status = "expired"
    return {"id": task_id, "model": contract.MODEL_ID, "status": status, "content": content,
        "created_at": int(task.created_at.timestamp()), "updated_at": int(task.updated_at.timestamp()),
        "error": error, "usage": seedance_public.receipt_usage(usage),
        **echo, "quoted_points": task.quoted_point, "charged_points": task.cost_point,
        "reconciliation_required": reads.reconciliation_required(task), "status_url": f"{caller.base}/generations/{task_id}"}


@transaction.atomic
def count_download(caller, task_id, file_id):
    # Count authorized download requests per output, across re-signed tickets.
    link = find_task(caller, task_id, lock=True)
    counts = link.snapshot.get("_seedance_downloads", {})
    key = str(file_id)
    if counts.get(key, 0) >= 100:
        raise native.OpenError(429, "download_limit", "该产物已达 100 次下载上限")
    link.snapshot = {**link.snapshot, "_seedance_downloads": {**counts, key: counts.get(key, 0) + 1}}
    link.save(update_fields=["snapshot"])
