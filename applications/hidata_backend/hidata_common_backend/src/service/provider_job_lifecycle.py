from typing import Any
from uuid import uuid4
import time

from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.config.aiend_client import AiendClientError
from applications.hidata_backend.hidata_common_backend.src.utils.provider_execution import ProviderExecutionLost


# These responses explicitly reject a submission; transport failures do not.
REJECTED_SUBMISSION_STATUSES = {400, 401, 402, 403, 404, 422, 429}


def _poll_request_rejected(exc: Exception) -> bool:
    """AIEND can reject the poll envelope before the supplier is queried."""
    if not isinstance(exc, AiendClientError) or exc.status_code != 422:
        return False
    if exc.error_code in {"VALIDATION_ERROR", "REQUEST_VALIDATION_ERROR"}:
        return True
    if exc.error_code not in {"AIEND_HTTP_422", "AIEND_BUSINESS_422", "AIEND_ERROR"}:
        return False
    # Legacy AIEND does not include a machine code in its validation response.
    # Specific supplier rejection codes retain their normal terminal handling.
    return exc.message.startswith("请求参数校验失败") or exc.message in {
        "当前模型尚未适配持久异步任务", "供应商任务标识无效",
        "AIEND服务请求失败", "AIEND生成任务执行失败",
    }


class ProviderSubmissionUnknown(Exception):
    """A POST may have reached the provider; repeating it could charge twice."""

    def __init__(self, job: dict | None = None):
        super().__init__("供应商任务状态待核对")
        self.job = job or {"phase": "unknown"}


ASYNC_PROVIDERS = {
    "audio": {"token6688_audio"},
    "image": {"wavespeed", "keling", "tencent_tokenhub", "azure_openai"},
    "video": {
        "dreamkey",
        "hispeed",
        "token6688",
        "token6688_video",
        "token6688_video_stable",
        "huoshanfangzhou",
        "xiaojuzi",
        "apiyi",
        "tencent_vod",
        "jinchuan",
        "keling",
        "moma",
        "oasis",
        "minimax",
        "osprey",
        "wavespeed",
        "alibailian",
        "tencent_tokenhub",
        "rayix",
    },
}


def provider_family(task_type: str, provider: str) -> str | None:
    family = (
        "image"
        if task_type in {"text_to_image", "image_to_image"}
        else "video"
        if task_type in {"text_to_video", "image_to_video", "video_to_video"}
        else "audio"
        if task_type == "text_to_audio"
        else ""
    )
    return family if provider in ASYNC_PROVIDERS.get(family, set()) else None


def advance_synchronous_result(*, saved, call, persist):
    """Persist synchronous success before local processing; never replay an unknown POST."""
    if saved.get("phase") == "completed" and isinstance(saved.get("result"), dict):
        return saved["result"]
    if saved.get("phase") in {"submitting", "unknown"}:
        raise ProviderSubmissionUnknown(saved)
    persist({"phase": "submitting", "mode": "synchronous"})
    try:
        result = call()
    except ProviderExecutionLost:
        raise
    except Exception as exc:
        if (
            getattr(exc, "status_code", 502) in REJECTED_SUBMISSION_STATUSES
            or getattr(exc, "submission_rejected", False)
            or getattr(exc, "failover_allowed", False)
        ):
            raise
        raise ProviderSubmissionUnknown(
            {"phase": "unknown", "mode": "synchronous"}
        ) from exc
    job = {
        "phase": "completed",
        "mode": "synchronous",
        "provider_task_id": "sync-" + uuid4().hex,
        "result": result,
    }
    try:
        persist(job)
    except ProviderExecutionLost:
        raise
    except Exception as exc:
        raise ProviderSubmissionUnknown(job) from exc
    return result


def advance_provider_job(
    *, family: str, model: str, payload: dict, saved: dict, call: Any, persist: Any
) -> dict | None:
    """One network step per worker; durable ID always precedes later polling."""
    if saved.get("phase") == "completed" and isinstance(saved.get("result"), dict):
        return saved["result"]
    task_id = saved.get("provider_task_id")
    if not task_id and saved.get("phase") in {"submitting", "unknown"}:
        raise ProviderSubmissionUnknown(saved)
    action = "poll" if task_id else "submit"
    asset_started = saved.get("asset_wait_started_at")
    if action == "submit" and saved.get("phase") == "asset_preparing":
        if time.time() - float(asset_started or 0) >= 300:
            raise AiendClientError("RayiX素材准备超过5分钟，请稍后重试",
                                   "RAYIX_ASSET_PREPARATION_TIMEOUT", 422,
                                   submission_rejected=True)
        if time.time() < float(saved.get("asset_retry_at") or 0):
            persist(saved, defer=True)
            return None

    def checkpoint(job, **options):
        try:
            persist(job, **options)
        except ProviderExecutionLost:
            raise
        except Exception as exc:
            raise ProviderSubmissionUnknown(job) from exc

    if action == "submit":
        persist({"phase": "submitting", **({"asset_wait_started_at": asset_started} if asset_started else {})})
    try:
        job = call(
            {
                "family": family,
                "model": model,
                "action": action,
                "payload": payload if action == "submit" else {},
                "provider_task_id": task_id or "",
                "provider_state": saved.get("provider_state") or {},
            }
        )
    except ProviderExecutionLost:
        raise
    except Exception as exc:
        status = getattr(exc, "status_code", 502)
        if (action == "submit" and model == "rayix/rayix-seedance-2-0"
                and status == 409 and getattr(exc, "submission_rejected", False)
                and getattr(exc, "asset_preparing", False)):
            now = time.time()
            checkpoint({"phase": "asset_preparing", "asset_wait_started_at": asset_started or now,
                        "asset_retry_at": now + 5}, defer=True)
            return None
        if (
            action == "submit"
            and status not in REJECTED_SUBMISSION_STATUSES
            and not getattr(exc, "submission_rejected", False)
            and not getattr(exc, "failover_allowed", False)
        ):
            checkpoint({"phase": "unknown"}, unknown=True)
            raise ProviderSubmissionUnknown() from exc
        if action == "poll":
            if _poll_request_rejected(exc):
                checkpoint({
                    **saved, "reconciliation_required": True,
                    "reconciliation_started_at": saved.get("reconciliation_started_at") or timezone.now().isoformat(),
                }, defer=True)
                return None
            # Only a task-bound invalid delivery can end a 424 poll. Preserve
            # the original job for ambiguous responses and mixed-version peers.
            if isinstance(exc, AiendClientError) and exc.error_code == "INVALID_PROVIDER_OUTPUT":
                if status in {422, 424} and exc.terminal_output_task_id == task_id:
                    raise
            elif status == 422:
                raise
            checkpoint(saved, defer=True)
            return None
        raise
    if not isinstance(job, dict):
        if action == "submit":
            checkpoint({"phase": "unknown"}, unknown=True)
            raise ProviderSubmissionUnknown()
        checkpoint(saved, defer=True)
        return None
    returned_id = str(job.get("provider_task_id") or "")
    if not returned_id or (task_id and returned_id != task_id):
        if action == "submit":
            checkpoint({"phase": "unknown"}, unknown=True)
            raise ProviderSubmissionUnknown()
        checkpoint(saved, defer=True)
        return None
    durable = {
        "phase": "polling",
        "provider_task_id": returned_id,
        "provider_state": job.get("provider_state") or {},
        "poll_after_seconds": job.get("poll_after_seconds", 5),
    }
    # Chat completions have no separate poll URL. Save the text and ID atomically.
    if (action == "submit" and family == "text" and model.startswith("redbearhub/")
            and job.get("state") == "completed" and isinstance(job.get("result"), dict)):
        checkpoint({**durable, "phase": "completed", "result": job["result"]})
        return job["result"]
    # Persist the identifier even if the result envelope is subsequently invalid.
    try:
        checkpoint(durable)
    except ProviderExecutionLost:
        raise
    except Exception as exc:
        # The paid POST already happened. Never turn a local write failure into
        # a refunded task that can be submitted again under a new key.
        raise ProviderSubmissionUnknown(durable) from exc
    if job.get("state") == "completed":
        result = job.get("result")
        if not isinstance(result, dict):
            checkpoint(durable, defer=True)
            return None
        checkpoint({**durable, "phase": "completed", "result": result})
        return result
    if job.get("state") not in {"submitted", "processing"}:
        checkpoint(durable, defer=True)
        return None
    try:
        checkpoint(durable, defer=True)
    except ProviderExecutionLost:
        raise
    except Exception as exc:
        raise ProviderSubmissionUnknown(durable) from exc
    return None
