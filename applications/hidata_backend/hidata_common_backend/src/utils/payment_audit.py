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
    Build a log-safe copy of payment callback data.

    Provider callbacks contain signatures, encrypted resources, certificate ids,
    and sometimes raw PEM values. Audit logs must keep traceability without
    leaking those secrets.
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
    safe_payload = redact_payment_payload(payload)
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
