"""Decide whether a native provider's task-bound evidence permits settlement."""
from typing import Literal


def terminal_outcome(details: object, expected_id: object) -> Literal["failed", "unusable"] | None:
    """No inference from HTTP status, user-facing text or a missing task identity."""
    if (not isinstance(details, dict) or not isinstance(expected_id, str)
            or not 1 <= len(expected_id) <= 255 or not expected_id.strip()
            or details.get("terminal") is not True or details.get("phase") != "provider_terminal"
            or details.get("provider_status") != "failed" or details.get("provider_task_id") != expected_id):
        return None
    reported = str(details.get("provider_reported_status") or "").strip().lower()
    code = details.get("provider_error_code")
    if code == "INVALID_PROVIDER_OUTPUT":
        return "unusable"
    if reported in {"failed", "fail", "failure", "error", "canceled", "cancelled",
                    "expired", "timeout", "aborted", "deleted", "rejected"}:
        return "failed"
    # Tencent VOD reports FINISH for both success and failure.
    if reported == "finish" and isinstance(code, str) and code.strip() not in ("", "0"):
        return "failed"
    return None
