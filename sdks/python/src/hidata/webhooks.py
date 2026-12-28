import base64
import binascii
import hashlib
import hmac
import json
import math
import re
import time
from collections.abc import Mapping, Sequence

from .errors import WebhookVerificationError


def verify_webhook(raw_body: bytes, headers: Mapping[str, str], secret: str | Sequence[str], *,
                   tolerance: float = 300, now: float | None = None) -> dict:
    """Verify the signed, unmodified request bytes before decoding the event."""
    if not isinstance(raw_body, bytes):
        raise TypeError("raw_body must be the original request bytes")
    current = time.time() if now is None else now
    if not math.isfinite(tolerance) or tolerance < 0 or not math.isfinite(current):
        raise ValueError("Invalid verification time or tolerance")
    fields = {name.lower(): value for name, value in headers.items()}
    identifier = fields.get("webhook-id", "")
    timestamp = fields.get("webhook-timestamp", "")
    signature = fields.get("webhook-signature", "")
    if (not isinstance(identifier, str) or not isinstance(timestamp, str) or not isinstance(signature, str)
            or not identifier or len(identifier) > 200 or len(signature) > 4096 or not identifier.isascii()
            or not identifier.isprintable() or not re.fullmatch(r"[0-9]{1,16}", timestamp)
            or abs(current - int(timestamp)) > tolerance):
        raise WebhookVerificationError("Invalid webhook identity or timestamp")
    signatures = []
    for item in signature.split():
        version, _, value = item.partition(",")
        if version == "v1":
            try:
                decoded = base64.b64decode(value, validate=True)
            except (ValueError, binascii.Error):
                continue
            if len(decoded) == hashlib.sha256().digest_size:
                signatures.append(decoded)
    candidates = [secret] if isinstance(secret, str) else list(secret)
    if not candidates:
        raise ValueError("A webhook signing secret is required")
    message = (identifier + "." + timestamp + ".").encode("ascii") + raw_body
    verified = False
    for candidate in candidates:
        if not isinstance(candidate, str) or not candidate.startswith("whsec_"):
            raise ValueError("Webhook signing secrets must start with whsec_")
        try:
            key = base64.b64decode(candidate.removeprefix("whsec_"), validate=True)
        except (ValueError, binascii.Error):
            raise ValueError("Invalid webhook signing secret") from None
        if len(key) != 32:
            raise ValueError("Invalid webhook signing secret")
        expected = hmac.digest(key, message, "sha256")
        for signature_bytes in signatures:
            verified |= hmac.compare_digest(expected, signature_bytes)
    if not verified:
        raise WebhookVerificationError("Webhook signature mismatch")
    try:
        event = json.loads(raw_body)
    except (ValueError, UnicodeDecodeError):
        raise WebhookVerificationError("Verified payload is not JSON") from None
    if not isinstance(event, dict) or event.get("event_id") != identifier:
        raise WebhookVerificationError("Webhook event ID does not match the signed ID")
    return event
