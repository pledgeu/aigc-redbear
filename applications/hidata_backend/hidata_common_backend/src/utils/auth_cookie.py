import secrets

from fastapi import Response

from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
    JWT_EXPIRE_MINUTES,
)

ACCESS_COOKIE = "access_token"
CSRF_COOKIE = "csrf_token"
REFRESH_COOKIE = "refresh_token"
REFRESH_COOKIE_PATH = "/api/auth"


def _cookie_options() -> dict[str, str | bool | None]:
    return {
        "secure": settings.COOKIE_SECURE,
        "samesite": "lax",
        "domain": settings.COOKIE_DOMAIN,
    }


def set_auth_cookies(
    response: Response, access_token: str, refresh_token: str | None = None
) -> None:
    max_age = JWT_EXPIRE_MINUTES * 60
    response.set_cookie(
        key=ACCESS_COOKIE,
        value=access_token,
        httponly=True,
        path="/",
        max_age=max_age,
        **_cookie_options(),
    )
    if refresh_token is not None:
        refresh_age = int(settings.REFRESH_TOKEN_EXPIRE_DAYS) * 86400
        response.set_cookie(
            key=REFRESH_COOKIE,
            value=refresh_token,
            httponly=True,
            path=REFRESH_COOKIE_PATH,
            max_age=refresh_age,
            **_cookie_options(),
        )
    response.set_cookie(
        key=CSRF_COOKIE,
        value=secrets.token_urlsafe(32),
        httponly=False,
        path="/",
        max_age=int(settings.REFRESH_TOKEN_EXPIRE_DAYS) * 86400
        if refresh_token is not None
        else max_age,
        **_cookie_options(),
    )


def clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(
        key=REFRESH_COOKIE, path=REFRESH_COOKIE_PATH, httponly=True, **_cookie_options()
    )
    response.delete_cookie(
        key=ACCESS_COOKIE,
        path="/",
        httponly=True,
        **_cookie_options(),
    )
    response.delete_cookie(
        key=CSRF_COOKIE,
        path="/",
        httponly=False,
        **_cookie_options(),
    )
