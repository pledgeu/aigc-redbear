"""Distinguish failures before sending a paid request from ambiguous responses."""
import httpx

from applications.hidata_aiend.src.utils.exception import BusinessException


PRE_SEND_ERRORS = (httpx.ConnectTimeout, httpx.ConnectError, httpx.PoolTimeout)


def has_submission_identity(value, depth=0):
    """Recognize IDs in known reply envelopes without retaining the response."""
    if not isinstance(value, (dict, list)):
        return False
    if depth >= 6:
        return True  # malformed/deep envelopes cannot prove non-acceptance
    if isinstance(value, list):
        return len(value) > 32 or any(has_submission_identity(row, depth + 1) for row in value)
    return bool(
        value.get("submission_has_task_id")
        or any(value.get(key) for key in ("id", "task_id", "provider_task_id", "TaskId"))
        or any(has_submission_identity(value.get(key), depth + 1)
               for key in ("data", "task", "output", "result"))
    )


def raise_received_response_error(raise_error, response, payload):
    """Retain response provenance without forwarding upstream bodies."""
    try:
        raise_error(response.status_code, payload)
    except BusinessException as exc:
        exc.provider_error = {**exc.provider_error,
            'upstream_http_status': response.status_code,
            'submission_has_task_id': has_submission_identity(payload)}
        raise


def failed_submission_response(exc: Exception) -> bool:
    """Allow the next route for a received 5xx without an accepted job.

    Never replay the same POST. Lost responses, accepted IDs and checkpoint
    failures still require reconciliation. The caller must establish submit.
    """
    received_failure = False
    current: BaseException | None = exc
    for _ in range(8):
        if current is None:
            break
        details = getattr(current, "provider_error", {}) or {}
        if has_submission_identity(details) or has_submission_identity(getattr(current, "body", None)):
            return False
        status = details.get("upstream_http_status", details.get("status_code"))
        received_failure |= type(status) is int and 500 <= status <= 599
        response = getattr(current, "response", None)
        if response is not None:
            try:
                if has_submission_identity(response.json()):
                    return False
            except (ValueError, TypeError):
                pass
            status = getattr(response, "status_code", None)
            received_failure |= type(status) is int and 500 <= status <= 599
        current = current.__cause__
    return received_failure


def unavailable_before_send(method: str, provider: str, exc: Exception) -> BusinessException:
    return BusinessException(
        f"{provider}暂时无法连接，尚未提交生成任务" if method == "POST" else f"{provider}任务查询暂时不可用",
        503,
        submission_rejected=method == "POST",
        provider_error={"provider_code": provider, "transport_error_type": type(exc).__name__,
                        "phase": "provider_submit" if method == "POST" else "provider_poll"},
    )


def video_request_timeout(method: str, *, submit_read: int) -> httpx.Timeout:
    # Keep time to receive a paid submission ID; only read-only status queries
    # use the short deadline. A scheduler performs subsequent GET attempts.
    return httpx.Timeout(submit_read if method == "POST" else 15, connect=5)
