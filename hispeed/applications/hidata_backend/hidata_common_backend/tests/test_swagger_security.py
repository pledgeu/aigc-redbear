from starlette.requests import Request
from starlette.responses import Response

from applications.hidata_backend.hidata_common_backend.src.middleware.security import (
    _is_allowed_request_origin,
    apply_security_headers,
)
from applications.hidata_backend.hidata_common_backend.src.utils.swagger_docs import (
    build_csrf_swagger_ui_html,
)


def test_api_response_keeps_strict_content_security_policy() -> None:
    response = Response()

    apply_security_headers(response, "/api/ark-portrait-assets")

    assert response.headers["Content-Security-Policy"].startswith(
        "default-src 'none'; frame-ancestors"
    )
    assert "cdn.jsdelivr.net" not in response.headers["Content-Security-Policy"]


def test_docs_response_allows_required_swagger_resources() -> None:
    response = Response()

    apply_security_headers(response, "/docs")

    policy = response.headers["Content-Security-Policy"]
    assert "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net" in policy
    assert "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net" in policy
    assert "connect-src 'self'" in policy


def test_swagger_ui_adds_csrf_cookie_to_request_headers() -> None:
    response = build_csrf_swagger_ui_html(
        openapi_url="/openapi.json",
        title="Common Backend - Swagger UI",
        oauth2_redirect_url="/docs/oauth2-redirect",
    )
    html = response.body.decode("utf-8")

    assert "requestInterceptor" in html
    assert 'item.startsWith("csrf_token=")' in html
    assert 'request.headers["X-CSRF-Token"] = csrfToken' in html


def build_request() -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "scheme": "http",
            "path": "/api/auth/login",
            "raw_path": b"/api/auth/login",
            "query_string": b"",
            "headers": [(b"host", b"127.0.0.1:8001")],
            "server": ("127.0.0.1", 8001),
            "client": ("127.0.0.1", 50000),
        }
    )


def test_request_origin_allows_strict_same_origin() -> None:
    assert _is_allowed_request_origin(
        build_request(),
        "http://127.0.0.1:8001",
    )


def test_request_origin_rejects_untrusted_cross_origin() -> None:
    assert not _is_allowed_request_origin(
        build_request(),
        "https://untrusted.example.com",
    )
