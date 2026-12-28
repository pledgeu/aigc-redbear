import hashlib
import hmac
import ipaddress
import json
import os
import socket
import time
from urllib.parse import urljoin, urlsplit

import oss2
import requests


def _response(status: int, data: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json; charset=utf-8"},
        "body": json.dumps(data, ensure_ascii=False),
    }


def _request(event) -> tuple[dict, dict, str]:
    envelope = json.loads(event) if isinstance(event, (str, bytes)) else event
    headers = {
        str(key).lower(): str(value)
        for key, value in envelope.get("headers", {}).items()
    }
    raw_body = envelope.get("body", "")
    if isinstance(raw_body, dict):
        raw_body = json.dumps(raw_body, separators=(",", ":"), ensure_ascii=False)
    return json.loads(raw_body or "{}"), headers, raw_body


def _authorize(headers: dict, raw_body: str) -> None:
    secret = os.environ["OSS_TRANSFER_FUNCTION_SECRET"]
    timestamp = headers.get("x-hidata-timestamp", "")
    signature = headers.get("x-hidata-signature", "")
    if not timestamp.isdigit() or abs(time.time() - int(timestamp)) > 300:
        raise PermissionError("request expired")
    expected = hmac.new(
        secret.encode(), f"{timestamp}.{raw_body}".encode(), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(signature, expected):
        raise PermissionError("invalid signature")


def _bucket():
    auth = oss2.StsAuth(
        os.environ["ALIBABA_CLOUD_ACCESS_KEY_ID"],
        os.environ["ALIBABA_CLOUD_ACCESS_KEY_SECRET"],
        os.environ["ALIBABA_CLOUD_SECURITY_TOKEN"],
    )
    return oss2.Bucket(auth, os.environ["OSS_ENDPOINT"], os.environ["OSS_BUCKET"])


def _object_key(value: str) -> str:
    key = value.lstrip("/")
    allowed_prefix = os.getenv("OSS_OBJECT_PREFIX", "hidata_ai/")
    if not key.startswith(allowed_prefix) or ".." in key.split("/"):
        raise ValueError("object_key is outside the allowed prefix")
    return key


def _source_url(value: str) -> str:
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        raise ValueError("source_url must be a public HTTPS URL")
    allowlist = {
        item.strip().lower()
        for item in os.getenv("SOURCE_HOST_ALLOWLIST", "").split(",")
        if item.strip()
    }
    if not allowlist or parsed.hostname.lower() not in allowlist:
        raise ValueError("source_url host is not allowlisted")
    for item in socket.getaddrinfo(parsed.hostname, 443, type=socket.SOCK_STREAM):
        if not ipaddress.ip_address(item[4][0]).is_global:
            raise ValueError("source_url cannot resolve to a private address")
    return value


def _issue_upload(payload: dict) -> dict:
    key = _object_key(str(payload["object_key"]))
    content_type = str(payload.get("content_type") or "application/octet-stream")
    content_length = int(payload["content_length"])
    if not 1 <= content_length <= 200 * 1024 * 1024:
        raise ValueError("content_length exceeds the allowed range")
    expires = min(900, max(60, int(payload.get("expires_in") or 900)))
    signed_headers = {
        "Content-Type": content_type,
        "Content-Length": str(content_length),
    }
    upload_url = _bucket().sign_url(
        "PUT", key, expires, headers=signed_headers, slash_safe=True
    )
    return {
        "mode": "production",
        "transfer": "browser-direct-to-oss",
        "method": "PUT",
        "upload_url": upload_url,
        "object_key": key,
        "expires_in": expires,
        "required_headers": signed_headers,
    }


def _transfer_remote(payload: dict) -> dict:
    source_url = _source_url(str(payload["source_url"]))
    key = _object_key(str(payload["object_key"]))
    response = None
    for _ in range(4):
        response = requests.get(
            source_url, stream=True, allow_redirects=False, timeout=(10, 900)
        )
        if response.is_redirect:
            source_url = _source_url(urljoin(source_url, response.headers["Location"]))
            response.close()
            continue
        response.raise_for_status()
        break
    if response is None or response.is_redirect:
        raise ValueError("source URL redirected too many times")
    response.raw.decode_content = True
    content_type = str(
        payload.get("content_type")
        or response.headers.get("Content-Type")
        or "application/octet-stream"
    )
    _bucket().put_object(key, response.raw, headers={"Content-Type": content_type})
    response.close()
    public_base_url = os.environ["OSS_PUBLIC_BASE_URL"].rstrip("/")
    return {
        "status": "completed",
        "transfer": "function-stream-to-oss",
        "object_key": key,
        "object_url": f"{public_base_url}/{key}",
    }


def _verify_upload(payload: dict) -> dict:
    key = _object_key(str(payload["object_key"]))
    expected_length = int(payload["content_length"])
    actual_length = int(_bucket().head_object(key).content_length)
    if actual_length != expected_length:
        raise ValueError("OSS object size does not match the upload receipt")
    public_base_url = os.environ["OSS_PUBLIC_BASE_URL"].rstrip("/")
    return {
        "status": "completed",
        "mode": "production",
        "object_key": key,
        "object_url": f"{public_base_url}/{key}",
        "content_length": actual_length,
    }


def handler(event, context):
    try:
        payload, headers, raw_body = _request(event)
        _authorize(headers, raw_body)
        action = payload.get("action")
        if action == "health":
            result = {"status": "ok", "mode": "production"}
        elif action == "issue_upload":
            result = _issue_upload(payload)
        elif action == "transfer_remote":
            result = _transfer_remote(payload)
        elif action == "verify_upload":
            result = _verify_upload(payload)
        else:
            return _response(400, {"message": "unsupported action"})
        return _response(200, result)
    except PermissionError as exc:
        return _response(401, {"message": str(exc)})
    except (KeyError, ValueError) as exc:
        return _response(400, {"message": str(exc)})
    except Exception:  # noqa: BLE001 - return a safe FC boundary response.
        return _response(500, {"message": "OSS transfer function failed"})
