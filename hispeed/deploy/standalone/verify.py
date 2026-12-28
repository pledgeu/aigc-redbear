"""Check one HTTPS release without sending SMS, charging money or creating users."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import socket
from urllib.parse import urlsplit

import httpx
from dotenv import dotenv_values


def connect(origin, port=None):
    host = urlsplit(origin).hostname
    if not host or origin != f"https://{host}":
        raise ValueError("Expected an HTTPS origin without a path")
    if port:
        resolver = socket.getaddrinfo
        def resolve(name, service, *args, **kwargs):
            if name == host and int(service) == 443:
                return resolver("127.0.0.1", port, *args, **kwargs)
            return resolver(name, service, *args, **kwargs)
        socket.getaddrinfo = resolve
    return httpx.Client(base_url=origin, trust_env=False, timeout=35, headers={"Origin": origin})


def call(client, method, path, payload=None, expected=(200, 201), **kwargs):
    headers = {"X-CSRF-Token": client.cookies.get("hispeed_csrf_token", ""), **kwargs.pop("headers", {})}
    reply = client.request(method, path, json=payload, headers=headers, **kwargs)
    if reply.status_code not in expected:
        raise RuntimeError(f"{method} {path.split('?')[0]} HTTP {reply.status_code}")
    data = reply.json()
    return data.get("data", data) if isinstance(data, dict) and "success" in data else data


def verify(client, config, origin, web):
    result = {}
    for uri in ("/", "/login", "/register", "/hispeed/dashboard", "/hispeed/accesskey",
                "/payment", "/payment/result", "/admin/", "/admin/ai/open-platform"):
        page = client.get(uri)
        entry = "admin/index.html" if uri.startswith("/admin/") else "index.html"
        assert page.status_code == 200 and page.content == (web / entry).read_bytes(), uri
    files = [f for f in web.rglob("*") if f.is_file() and f.name != "index.html"]
    for f in files:
        path = "/" + f.relative_to(web).as_posix()
        page = client.get(path)
        assert page.status_code == 200 and page.content == f.read_bytes(), path
    result["assets"] = len(files)
    client.cookies.set("access_token", "unrelated", domain=client.base_url.host)
    client.cookies.set("csrf_token", "unrelated", domain=client.base_url.host)
    for uri in ("/api/auth/me", "/api/admin/auth/me", "/api/developers/entitlement",
                "/api/developers/applications", "/api/billing/points/overview", "/api/open/v1/models",
                "/api/v3/contents/generations/tasks", "/api/orders"):
        assert client.get(uri).status_code == 401, uri
    assert client.post("/api/auth/refresh", headers={"Origin": "https://foreign.invalid"}).status_code == 403
    assert client.get("/health").status_code == 404
    sms = call(client, "GET", "/api/auth/sms/config")
    assert sms["enabled"] and not sms["account_registration"]
    result["email_registration"] = sms.get("email_registration") is True
    status = call(client, "GET", "/api/orders/payments/config/status")
    assert status["environment"] == "production" and not status["mock_enabled"] and not status["sandbox_enabled"]
    result["payment_channels"] = call(client, "GET", "/api/orders/payments/channels")["items"]
    assert {"alipay", "wechat_pay"} == set(result["payment_channels"])
    schema = call(client, "GET", "/api/open/v1/openapi.json")
    result["schema_digest"] = hashlib.sha256(json.dumps(schema, sort_keys=True).encode()).hexdigest()
    result["paths"] = len(schema["paths"])
    for name in ("models", "generations", "chat/completions", "images/generations"):
        assert "/api/open/v1/" + name in schema["paths"]
    assert origin == config["AUTH_PUBLIC_BASE_URL"]
    login = call(client, "POST", "/api/auth/login", {
        "account": config["HISPEED_ADMIN_ACCOUNT"], "password": config["HISPEED_ADMIN_PASSWORD"]})
    assert login["user"]["role"] == "admin"
    try:
        for cookie in client.cookies.jar:
            if cookie.name.startswith("hispeed_"):
                assert cookie.secure and not cookie.domain_specified
        assert all("hispeed_" + k in client.cookies for k in ("access_token", "csrf_token", "refresh_token"))
        assert client.post("/api/auth/refresh", headers={"X-CSRF-Token": "unrelated"}).status_code == 403
        call(client, "POST", "/api/auth/refresh")
        for uri in ("auth/me", "auth/sessions", "developers/entitlement", "admin/auth/me",
                    "admin/open-platform/operations", "admin/billing/orders", "admin/users",
                    "billing/points/overview", "orders", "referral/personal/coupons"):
            call(client, "GET", "/api/" + uri)
        app = call(client, "GET", "/api/developers/applications")["items"][0]
        path = f"/api/developers/applications/{app['id']}/keys"
        key = call(client, "POST", path, {"name": "release-check", "spend_limit_cny": "0.01"})
        auth = {"Authorization": "Bearer " + key["secret"]}
        with httpx.Client(base_url=origin, trust_env=False, headers=auth, timeout=45) as api:
            try:
                models = call(api, "GET", "/api/open/v1/models")
                result["models"] = Counter(model["modality"] for model in models["items"])
                assert all(result["models"][k] for k in ("text", "video", "audio", "image"))
                assert any(m["id"] == "doubao-seedance-2-5-260628" for m in models["items"])
                assert api.get("/api/open/v1/generations/GTmissing").status_code == 404
                result["seedance_points"] = call(api, "POST", "/api/open/v1/quotes", {
                    "model": "doubao-seedance-2-5-260628", "prompt": "Blue sky",
                    "parameters": {"resolution": "480p", "duration": 4}})["quoted_points"]
            finally:
                call(client, "POST", path + "/" + key["id"] + "/revoke", {})
            assert api.get("/api/open/v1/models").status_code == 401
    finally:
        call(client, "POST", "/api/auth/logout", {})
    assert client.get("/api/auth/me").status_code == 401
    result.update(sms_configured=True, roles=True, key_revoked=True, session_isolation=True)
    return result


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("web", type=Path)
    parser.add_argument("--tunnel-port", type=int)
    parser.add_argument("--require-email", action="store_true")
    args = parser.parse_args()
    config = dotenv_values(args.config)
    origin = config["AUTH_PUBLIC_BASE_URL"]
    with connect(origin, args.tunnel_port) as client:
        result = verify(client, config, origin, args.web)
        if args.require_email:
            assert result["email_registration"], "Email registration not available"
        print(json.dumps(result, indent=2))
