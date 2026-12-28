"""Signed HTTPS POSTs to customer-specified endpoints. Never forward platform credentials."""
import base64
import hashlib
import hmac
import ipaddress
import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from threading import BoundedSemaphore
from urllib.parse import urlsplit

import certifi
import urllib3


class WebhookTransportError(Exception):
    """Public diagnostic code; never includes the callback URL or response body."""


# getaddrinfo has no per-call timeout. Bound both the wait and outstanding resolver work.
_resolver = ThreadPoolExecutor(max_workers=4, thread_name_prefix="webhook-dns")
_resolver_slots = BoundedSemaphore(4)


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


def _public_address(value):
    addr = ipaddress.ip_address(value)
    if not addr.is_global or addr.is_multicast or addr.is_reserved:
        return False
    if addr.version == 6:
        # Accept global unicast only, excluding tunnel/transition encodings.
        return addr in ipaddress.IPv6Network("2000::/3") and not (addr.sixtofour or addr.teredo)
    return True


def resolve_address(host, timeout=3):
    if not _resolver_slots.acquire(blocking=False):
        raise WebhookTransportError("dns_unavailable")
    try:
        future = _resolver.submit(socket.getaddrinfo, host, 443, type=socket.SOCK_STREAM)
    except RuntimeError:
        _resolver_slots.release()
        raise WebhookTransportError("dns_unavailable") from None
    future.add_done_callback(lambda _: _resolver_slots.release())
    try:
        addresses = [row[4][0] for row in future.result(timeout=timeout)]
        if not addresses or not all(_public_address(ip) for ip in addresses):
            raise WebhookTransportError("invalid_destination")
        return addresses[0]
    except (TimeoutError, OSError, ValueError):
        raise WebhookTransportError("dns_unavailable") from None


def signature_headers(event_id, raw: bytes, secret: bytes, timestamp):
    timestamp = str(int(timestamp))
    signed = f"{event_id}.{timestamp}.".encode("ascii") + raw
    signature = base64.b64encode(hmac.digest(secret, signed, hashlib.sha256)).decode("ascii")
    return {"webhook-id": str(event_id), "webhook-timestamp": timestamp, "webhook-signature": "v1," + signature}


def post(url: str, raw: bytes, headers: dict) -> int:
    deadline = time.monotonic() + 10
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
