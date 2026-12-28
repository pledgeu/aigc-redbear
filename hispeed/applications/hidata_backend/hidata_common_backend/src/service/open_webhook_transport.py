"""Signed HTTPS POSTs to customer-specified endpoints. Never forward platform credentials."""
import base64
import hashlib
import hmac
import re
import time
from urllib.parse import urlsplit

import certifi
import urllib3
from applications.shared.public_dns import resolve_public_address


class WebhookTransportError(Exception):
    """Public diagnostic code; never includes the callback URL or response body."""


def parse_url(url):
    try:
        if not isinstance(url, str) or not 1 <= len(url) <= 2048 or not url.isascii():
            raise ValueError()
        if any(ord(ch) <= 32 or ord(ch) == 127 or ch == "\\" for ch in url):
            raise ValueError()
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                or parsed.password is not None or "#" in url or parsed.port not in (None, 443)
                or "%" in parsed.hostname):
            raise ValueError()
        host = parsed.hostname
        if ":" not in host and (not re.fullmatch(r"[a-z0-9.-]+", host) or "." not in host):
            raise ValueError()
        return parsed
    except ValueError:
        raise WebhookTransportError("invalid_destination") from None


def resolve_address(host, timeout=3):
    try:
        return resolve_public_address(host, timeout)
    except ValueError:
        raise WebhookTransportError("invalid_destination") from None
    except OSError:
        raise WebhookTransportError("dns_unavailable") from None


def signature_headers(event_id, raw: bytes, secret: bytes, timestamp):
    timestamp = str(int(timestamp))
    signed = f"{event_id}.{timestamp}.".encode("ascii") + raw
    signature = base64.b64encode(hmac.digest(secret, signed, hashlib.sha256)).decode("ascii")
    return {"webhook-id": str(event_id), "webhook-timestamp": timestamp, "webhook-signature": "v1," + signature}


def post(url: str, raw: bytes, headers: dict, *, timeout=10) -> int:
    deadline = time.monotonic() + timeout
    parsed = parse_url(url)
    ip = resolve_address(parsed.hostname)
    remaining = max(0.1, deadline - time.monotonic())
    pool = urllib3.HTTPSConnectionPool(ip, port=443, server_hostname=parsed.hostname, assert_hostname=parsed.hostname,
        cert_reqs="CERT_REQUIRED", ca_certs=certifi.where(), timeout=urllib3.Timeout(total=remaining, connect=min(4, remaining)))
    response = None
    try:
        target = (parsed.path or "/") + (("?" + parsed.query) if parsed.query else "")
        host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
        response = pool.request("POST", target, body=raw, headers={
            **headers, "Host": host, "Content-Type": "application/json", "User-Agent": "Webhooks/1"
        }, redirect=False, retries=False, preload_content=False)
        return int(response.status)
    except (urllib3.exceptions.HTTPError, OSError):
        raise WebhookTransportError("network_error") from None
    finally:
        if response is not None:
            response.close()
        pool.close()
