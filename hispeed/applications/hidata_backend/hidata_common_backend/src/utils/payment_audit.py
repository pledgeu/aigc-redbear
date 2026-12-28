import hashlib
import json
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from loguru import logger

SENSITIVE_KEY_PARTS = (
    "authorization",
    "ciphertext",
    "key",
    "nonce",
    "private",
    "public",
    "secret",
    "sign",
    "signature",
    "token",
)

MAX_VALUE_LENGTH = 96


def _is_sensitive_key(key: str) -> bool:
    normalized_key = key.lower()
    return any(part in normalized_key for part in SENSITIVE_KEY_PARTS)


def _redact_value(value: Any) -> Any:
    if value is None or isinstance(value, bool | int | float):
        return value

    if isinstance(value, Decimal):
        return str(value)

    if isinstance(value, Mapping):
        return redact_payment_payload(value)

    if isinstance(value, list | tuple):
        return [_redact_value(item) for item in value[:20]]

    text = str(value)
    if len(text) > MAX_VALUE_LENGTH:
        return f"{text[:24]}...<redacted:{len(text)}>"

    return text


def redact_payment_payload(payload: Mapping[str, Any] | None) -> dict[str, Any]:
    """
    Legacy display redaction. Untrusted callback fields can still contain PII.
    Only log_payment_audit_event may construct an audit log event.
    """
    if not payload:
        return {}

    redacted: dict[str, Any] = {}
    for key, value in payload.items():
        key_text = str(key)
        if _is_sensitive_key(key_text):
            redacted[key_text] = "<redacted>"
            continue

        redacted[key_text] = _redact_value(value)

    return redacted


def log_payment_audit_event(
    event: str,
    *,
    channel: str,
    level: str = "info",
    **payload: Any,
) -> None:
    # Callbacks can contain user-controlled fields under arbitrary names, even
    # before verification. Never serialize a callback, an exception message,
    # financial details or provider metadata into application logs.
    safe_payload = {
        key: payload[key]
        for key in ("status_code", "status", "reason")
        if isinstance(payload.get(key), (int, str))
    }
    payment_no = payload.get("payment_no")
    if isinstance(payment_no, str) and payment_no:
        safe_payload["payment_digest"] = hashlib.sha256(payment_no.encode()).hexdigest()
    logger.bind(payment_audit=True, channel=channel, event=event).log(
        level.upper(),
        json.dumps(
            {
                "event": event,
                "channel": channel,
                **safe_payload,
            },
            ensure_ascii=False,
            sort_keys=True,
        ),
    )
