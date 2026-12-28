from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse
from .auth_cookie import CSRF_COOKIE

SWAGGER_PRESETS_MARKER = "\n    presets: ["
CSRF_REQUEST_INTERCEPTOR = """
    requestInterceptor: (request) => {
        const csrfCookie = document.cookie
            .split("; ")
            .find((item) => item.startsWith("csrf_token="));
        if (csrfCookie) {
            const csrfToken = decodeURIComponent(csrfCookie.split("=").slice(1).join("="));
            request.headers["X-CSRF-Token"] = csrfToken;
        }
        return request;
    },
""".replace("csrf_token=", f"{CSRF_COOKIE}=")


def build_csrf_swagger_ui_html(
    *,
    openapi_url: str,
    title: str,
    oauth2_redirect_url: str | None,
) -> HTMLResponse:
    """构建会自动携带双提交CSRF令牌的Swagger UI。"""
    default_response = get_swagger_ui_html(
        openapi_url=openapi_url,
        title=title,
        oauth2_redirect_url=oauth2_redirect_url,
    )
    html = default_response.body.decode("utf-8")

    if SWAGGER_PRESETS_MARKER not in html:
        raise RuntimeError("无法定位Swagger UI初始化配置")

    html = html.replace(
        SWAGGER_PRESETS_MARKER,
        f"{CSRF_REQUEST_INTERCEPTOR}{SWAGGER_PRESETS_MARKER}",
        1,
    )
    return HTMLResponse(content=html)
