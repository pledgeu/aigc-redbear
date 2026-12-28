"""Classify failures after the lifecycle establishes eligibility for failover.

Eligible cases include rejection, a terminal job, or a received failed response
without an accepted ID. A lost response alone never authorizes another call.
"""
import json

from applications.hidata_backend.hidata_common_backend.src.utils.generation_error import normalize_generation_error


def is_terminal_provider_failure(error):
    code = str(getattr(error, "error_code", "") or "").upper()
    message = str(getattr(error, "message", "") or "")
    raw = getattr(error, "raw_error", None)
    if isinstance(raw, dict):
        raw = json.dumps(raw, ensure_ascii=False)
    normalized = normalize_generation_error(code, message, raw)
    if normalized.category in {
        "content_policy", "input_content_policy", "output_content_policy",
        "input_privacy_policy", "output_copyright_restriction", "invalid_input_media",
        "provider_no_image", "invalid_parameter", "invalid_parameters",
    }:
        return True
    if code.startswith(("INPUT_", "INVALID_", "INVALIDPARAMETER")) or code in {
        "AIEND_INTERNAL_AUTH", "PROVIDER_SUBMISSION_UNKNOWN", "PROVIDER_ROUTES_EXHAUSTED",
    }:
        return True
    details = f"{message} {raw or ''}".lower()
    if any(marker in details for marker in ("invalidparameter", "invalid_parameter")):
        return True
    if "reference video duration" in details and "out of range" in details:
        return True
    if normalized.category == "provider_submission_uncertain":
        return not getattr(error, "failover_allowed", False)
    return message.startswith(("请求参数校验失败", "内部服务认证失败"))


def is_retryable_provider_failure(error):
    return not is_terminal_provider_failure(error)
