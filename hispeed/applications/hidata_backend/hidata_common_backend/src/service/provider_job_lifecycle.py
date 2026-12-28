from random import uniform
from typing import Any, Literal
from uuid import uuid4
import time

from applications.hidata_backend.hidata_common_backend.src.config.aiend_client import AiendClientError
from applications.hidata_backend.hidata_common_backend.src.utils.provider_execution import ProviderExecutionLost
from applications.hidata_backend.shared.providers.native_receipt import terminal_outcome


# These responses explicitly reject a submission; transport failures do not.
REJECTED_SUBMISSION_STATUSES = {400, 401, 402, 403, 404, 422, 429}


class ProviderSubmissionUnknown(Exception):
    """A POST may have reached the provider; repeating it could charge twice."""

    def __init__(self, job: dict | None = None):
        super().__init__("供应商任务状态待核对")
        self.job = job or {"phase": "unknown"}


def _known_rejection(saved: dict, error: Exception) -> bool:
    status = getattr(error, "status_code", 502)
    rejected = getattr(error, "submission_rejected", False) is True
    route = saved.get("route") or {}
    if (route.get("open_published_route") and not route.get("open_media_connection_id")
            and not route.get("open_image_connection_id")):
        # Native HiSpeed routes are pinned. A generic 422 may describe an
        # unusable paid response; a legacy failover hint is not a rejection.
        if getattr(error, "submission_uncertain", False):
            return False
        return (rejected and status < 500) or status in REJECTED_SUBMISSION_STATUSES - {422}
    return rejected or status in REJECTED_SUBMISSION_STATUSES or getattr(error, "failover_allowed", False)


def checkpoint_action(
    saved: dict, *, synchronous: bool = False, asset_wait: bool = False
) -> Literal["reuse", "poll", "submit"]:
    """Only a new/ready checkpoint or an explicit pre-acceptance wait may submit."""
    phase = saved.get("phase")
    task_id = saved.get("provider_task_id")
    result = saved.get("result")
    if not saved.get("reconciliation_manual_required"):
        if phase == "completed" and isinstance(result, dict):
            # A synchronous checkpoint uses a synthetic local identifier.
            if synchronous or not task_id or result.get("provider_task_id") in (None, task_id):
                return "reuse"
        elif task_id and not synchronous and phase in (None, "ready", "submitting", "unknown", "polling", "completed"):
            return "poll"
        elif not task_id and phase in ("submitting", "unknown"):
            raise ProviderSubmissionUnknown(saved)
        elif (not task_id and "result" not in saved and not saved.get("reconciliation_required")
              and (phase in (None, "ready") or (asset_wait and phase == "asset_preparing"))):
            return "submit"
    # Unknown versions and incomplete or inconsistent checkpoints are not new work.
    raise ProviderSubmissionUnknown({**saved, "reconciliation_manual_required": True})


def _poll_failure(saved: dict) -> dict:
    """Back off only idempotent queries. A valid poll resets this counter."""
    attempts = saved.get("poll_error_count", 0)
    attempts = min(5, max(0, attempts) + 1) if type(attempts) is int else 1
    ceiling = min(60, 5 * 2**attempts)
    return {**saved, "poll_error_count": attempts,
            "poll_after_seconds": uniform(ceiling / 2, ceiling)}


ASYNC_PROVIDERS = {
    "audio": {"token6688_audio"},
    "image": {"wavespeed", "keling", "tencent_tokenhub", "azure_openai"},
    "video": {
        "dreamkey",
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


def advance_synchronous_result(*, saved, call, persist, checkpoint_id: str | None = None):
    """Persist synchronous success before local processing; never replay an unknown POST."""
    if checkpoint_action(saved, synchronous=True) == "reuse":
        if checkpoint_id and saved.get("provider_task_id") not in (None, checkpoint_id):
            raise ProviderSubmissionUnknown({**saved, "reconciliation_manual_required": True})
        return saved["result"]
    persist({"phase": "submitting", "mode": "synchronous"})
    try:
        result = call()
    except ProviderExecutionLost:
        raise
    except Exception as exc:
        if _known_rejection(saved, exc):
            raise
        raise ProviderSubmissionUnknown(
            {"phase": "unknown", "mode": "synchronous"}
        ) from exc
    if not isinstance(result, dict):
        raise ProviderSubmissionUnknown({"phase": "unknown", "mode": "synchronous"})
    job = {
        "phase": "completed",
        "mode": "synchronous",
        "provider_task_id": checkpoint_id or "sync-" + uuid4().hex,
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
    *, family: str, model: str, payload: dict, saved: dict, call: Any, persist: Any,
    terminal_failure_code: str | None = None,
) -> dict | None:
    """One network step per worker; durable ID always precedes later polling."""
    action = checkpoint_action(saved, asset_wait=model == "rayix/rayix-seedance-2-0")
    if action == "reuse":
        return saved["result"]
    task_id = saved.get("provider_task_id")
    local_receipt = ((saved.get("route") or {}).get("open_published_route") and family == "image"
                     and model.partition("/")[0] in {"azure_openai", "tencent_tokenhub"})
    if action == "poll" and local_receipt:
        raise ProviderSubmissionUnknown({**saved, "reconciliation_manual_required": True})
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
        if action == "submit" and not _known_rejection(saved, exc):
            checkpoint({"phase": "unknown"}, unknown=True)
            raise ProviderSubmissionUnknown() from exc
        if action == "poll":
            code = getattr(exc, "error_code", None)
            bound = getattr(exc, "terminal_task_id", None) == task_id
            direct = terminal_outcome(getattr(exc, "provider_error", None), task_id)
            if direct == "unusable" or (bound and code == "INVALID_PROVIDER_OUTPUT"):
                raise ProviderSubmissionUnknown({**saved, "reconciliation_manual_required": True}) from exc
            # Configured connections have a dedicated ID-checked failure
            # code. Native adapters must additionally bind the exact ID.
            if status == 422 and (code == terminal_failure_code if terminal_failure_code else bound or direct == "failed"):
                raise
            if status == 422 and (saved.get("route") or {}).get("open_published_route") and str(code).endswith("_CONFIGURATION"):
                # The worker already retains the hold on configuration failure.
                raise
            checkpoint(_poll_failure(saved) if terminal_failure_code or saved.get("route") else saved, defer=True)
            return None
        raise
    if not isinstance(job, dict):
        if action == "submit":
            checkpoint({"phase": "unknown"}, unknown=True)
            raise ProviderSubmissionUnknown()
        checkpoint(saved, defer=True)
        return None
    returned_id = job.get("provider_task_id")
    if (not isinstance(returned_id, str) or not 1 <= len(returned_id) <= 255 or not returned_id.strip()
            or any(char in returned_id for char in "/\\?#\r\n") or (task_id and returned_id != task_id)):
        if action == "submit":
            checkpoint({"phase": "unknown"}, unknown=True)
            raise ProviderSubmissionUnknown()
        checkpoint(saved, defer=True)
        return None
    durable = {
        "phase": "polling",
        "provider_task_id": returned_id,
        "provider_state": job.get("provider_state", saved.get("provider_state")) or {},
        "poll_after_seconds": job.get("poll_after_seconds", 5),
    }
    if local_receipt:
        result = job.get("result")
        if (job.get("state") != "completed" or not isinstance(result, dict)
                or result.get("provider_task_id") not in (None, returned_id)):
            raise ProviderSubmissionUnknown({**durable, "reconciliation_manual_required": True})
        # Synchronous adapters cannot query this ID, so never persist it alone.
        checkpoint({**durable, "phase": "completed", "result": result})
        return result
    # A successful status check already has a durable, validated ID. Store the
    # new state and next due time in one fenced update. The caller publishes
    # only after this update succeeds. Keep the separate first POST checkpoint.
    if (action == "poll" and model == "dreamkey/dreamkey-seedance-2-5"
            and job.get("state") == "processing"):
        checkpoint(durable, defer=True)
        return None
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
        if not isinstance(result, dict) or result.get("provider_task_id") not in (None, returned_id):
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
