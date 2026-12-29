from typing import Literal
from uuid import UUID

from django.db import transaction
from fastapi import APIRouter, Cookie, Depends, Request, Response
from fastapi.responses import JSONResponse

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.model.auth_session_model import (
    AuthSession as SessionModel,
)
from applications.hidata_backend.hidata_common_backend.src.provider.sms import SmsConfig
from applications.hidata_backend.hidata_common_backend.src.schema.auth_schema import (
    AuthLoginRequest,
    AuthRegisterRequest,
    AuthSession,
)
from applications.hidata_backend.hidata_common_backend.src.schema.common_schema import (
    ResponseApi,
    success_response,
)
from applications.hidata_backend.hidata_common_backend.src.schema.phone_auth_schema import (
    PhoneLoginRequest,
    SendCodeRequest,
    SetupCredentialsRequest,
    SmsChallengeRequest,
)
from applications.hidata_backend.hidata_common_backend.src.schema.users_schema import (
    CurrentUserResponseSchema,
    RegistrationPassword,
    UserProfileUpdateSchema,
)
from applications.hidata_backend.hidata_common_backend.src.service.phone_auth_service import PhoneAuthService
from applications.hidata_backend.hidata_common_backend.src.service.sms_code_service import SmsCodeService
from applications.hidata_backend.hidata_common_backend.src.service.users_service import (
    UserService,
)
from applications.hidata_backend.hidata_common_backend.src.utils.auth_cookie import (
    clear_auth_cookies,
    set_auth_cookies,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
    JWT_EXPIRE_MINUTES,
    create_access_token,
    get_current_user_id,
)
from applications.hidata_backend.hidata_common_backend.src.service.auth_session_service import _client_ip
from applications.hidata_backend.hidata_common_backend.src.service.login_guard_service import limit_auth_requests


auth_router = APIRouter(
    prefix="/api/auth",
    tags=["hidata_common_backend模块"],
)


def _build_session(
    user, token: str | None, response: Response, request: Request | None = None
) -> AuthSession:
    if settings.AUTH_SESSIONS_ENABLED:
        from applications.hidata_backend.hidata_common_backend.src.service.auth_session_service import (
            AuthSessionService,
        )

        issued = AuthSessionService.create(user, request)
        set_auth_cookies(response, issued.access_token, issued.refresh_token)
    else:
        set_auth_cookies(response, token or create_access_token(user.id, user.account))
    return AuthSession(
        expires_in=JWT_EXPIRE_MINUTES * 60,
        user=user,
    )


@auth_router.post(
    "/register",
    response_model=ResponseApi[AuthSession],
)
@django_db_connection
@transaction.atomic
def register(
    request_data: AuthRegisterRequest,
    response: Response,
    http_request: Request,
):
    client_ip = _client_ip(http_request)
    limit_auth_requests("register", client_ip)
    registered = UserService.register(request_data, sign_in=True, client_ip=client_ip)
    return success_response(
        data=_build_session(registered, None, response, http_request),
        message="注册成功",
    )


@auth_router.post(
    "/login",
    response_model=ResponseApi[AuthSession],
)
@django_db_connection
def login(
    request_data: AuthLoginRequest,
    response: Response,
    http_request: Request,
):
    client_ip = _client_ip(http_request)
    limit_auth_requests("login", client_ip)
    result = UserService.login(request_data, client_ip=client_ip)
    from ..service.personal_referral_service import record_login_invitation
    if request_data.referral_code:
        record_login_invitation(result.user.id, request_data.referral_code)
    return success_response(
        data=_build_session(result.user, result.token, response, http_request),
        message="登录成功",
    )


@auth_router.post("/logout", response_model=ResponseApi[None])
@django_db_connection
def logout(
    response: Response,
    refresh_token: str | None = Cookie(default=None),
    access_token: str | None = Cookie(default=None),
):
    if settings.AUTH_SESSIONS_ENABLED:
        from applications.hidata_backend.hidata_common_backend.src.service.auth_session_service import (
            AuthSessionService,
        )

        if refresh_token:
            AuthSessionService.revoke_refresh(refresh_token)
        elif access_token:
            from fastapi import HTTPException

            from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
                decode_access_token,
            )

            try:
                payload = decode_access_token(access_token)
            except HTTPException:
                payload = None
            if payload:
                AuthSessionService.revoke(payload["sid"], int(payload["sub"]))
    clear_auth_cookies(response)
    return success_response(message="退出登录成功")


@auth_router.get(
    "/me",
    response_model=ResponseApi[CurrentUserResponseSchema],
)
@django_db_connection
def me(user_id: int = Depends(get_current_user_id)):
    return success_response(data=UserService.get_current_user(user_id))


@auth_router.patch(
    "/profile",
    response_model=ResponseApi[CurrentUserResponseSchema],
)
@django_db_connection
def update_profile(
    request_data: UserProfileUpdateSchema,
    user_id: int = Depends(get_current_user_id),
):
    return success_response(
        data=UserService.update_profile(user_id, request_data),
        message="用户资料更新成功",
    )


@auth_router.post("/refresh", response_model=ResponseApi[AuthSession])
@django_db_connection
def refresh(
    http_request: Request,
    response: Response,
    refresh_token: str | None = Cookie(default=None),
):
    if not settings.AUTH_SESSIONS_ENABLED:
        raise BusinessException("持久会话尚未启用，请重新登录", status_code=401)
    from applications.hidata_backend.hidata_common_backend.src.service.auth_session_service import (
        AuthSessionService,
    )

    try:
        issued = AuthSessionService.rotate(refresh_token or "", http_request)
    except BusinessException as exc:
        if exc.status_code != 401:
            raise
        result = JSONResponse(
            status_code=401,
            content={
                "success": False,
                "code": exc.code,
                "message": exc.message,
                "data": None,
            },
        )
        clear_auth_cookies(result)
        return result
    user = UserService.get_current_user(issued.session.user_id)
    set_auth_cookies(response, issued.access_token, issued.refresh_token)
    return success_response(
        data=AuthSession(user=user.user, expires_in=JWT_EXPIRE_MINUTES * 60),
        message="会话已刷新",
    )


def _require_sessions():
    if not settings.AUTH_SESSIONS_ENABLED:
        raise BusinessException("持久会话尚未启用", status_code=409)


@auth_router.get("/sessions")
@django_db_connection
def list_sessions(
    access_token: str = Cookie(default=""), user_id: int = Depends(get_current_user_id)
):
    _require_sessions()
    from applications.hidata_backend.hidata_common_backend.src.service.auth_session_service import (
        AuthSessionService,
    )
    from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
        decode_access_token,
    )

    current_id = decode_access_token(access_token)["sid"]
    return success_response(
        data={
            "items": [
                {
                    "id": str(row.id),
                    "is_current": str(row.id) == current_id,
                    "user_agent": row.user_agent,
                    "ip_address": row.ip_address,
                    "created_at": row.created_at.isoformat(),
                    "last_seen_at": row.last_seen_at.isoformat(),
                    "expires_at": row.expires_at.isoformat(),
                }
                for row in AuthSessionService.list_active(user_id)
            ]
        }
    )


@auth_router.post("/sessions/revoke-others")
@django_db_connection
def revoke_other_sessions(
    access_token: str = Cookie(default=""), user_id: int = Depends(get_current_user_id)
):
    _require_sessions()
    from applications.hidata_backend.hidata_common_backend.src.service.auth_session_service import (
        AuthSessionService,
    )
    from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
        decode_access_token,
    )

    payload = decode_access_token(access_token)
    return success_response(
        data={
            "revoked": AuthSessionService.revoke_all(
                user_id, "revoke_others", payload["sid"]
            )
        }
    )


@auth_router.delete("/sessions/{session_id}")
@django_db_connection
def revoke_session(session_id: UUID, user_id: int = Depends(get_current_user_id)):
    _require_sessions()
    from applications.hidata_backend.hidata_common_backend.src.service.auth_session_service import (
        AuthSessionService,
    )

    if not AuthSessionService.revoke(session_id, user_id, "user_revoked"):
        raise BusinessException("会话不存在或已撤销", status_code=404)
    return success_response(message="会话已撤销")


@auth_router.get("/session-status")
@django_db_connection
def session_status(access_token: str = Cookie(default="")):
    from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
        decode_access_token,
    )

    payload = decode_access_token(access_token)
    return success_response(
        data={
            "sessions_enabled": settings.AUTH_SESSIONS_ENABLED,
            "user_id": str(payload["sub"]),
            "session_id": payload.get("sid"),
            "version": payload.get("sv"),
        }
    )


@auth_router.get("/sms/config")
def sms_configuration():
    config = SmsConfig.load()
    return success_response(data={
        "enabled": bool(config.ready and settings.AUTH_SESSIONS_ENABLED),
        "retry_after": config.cooldown,
        "expires_in": config.ttl,
    })


def _require_sms() -> SmsConfig:
    config = SmsConfig.load()
    if not config.ready or not settings.AUTH_SESSIONS_ENABLED:
        raise BusinessException("短信登录暂未开放，请使用账号登录", 404)
    return config


# A first verified login creates the account. /register stays password-only.
class LoginChallengeRequest(SmsChallengeRequest, extra="forbid"):
    purpose: Literal["login"]


class LoginCodeRequest(SendCodeRequest, extra="forbid"):
    purpose: Literal["login"]


class InitialCredentialsRequest(SetupCredentialsRequest, extra="forbid"):
    password: RegistrationPassword


@auth_router.post("/sms/challenge")
def sms_challenge(payload: LoginChallengeRequest, request: Request, config: SmsConfig = Depends(_require_sms)):
    return success_response(data=SmsCodeService(config=config).create_math_challenge(
        payload.phone, payload.purpose, _client_ip(request) or "unknown",
    ))


@auth_router.post("/sms/code")
def sms_code(payload: LoginCodeRequest, request: Request, config: SmsConfig = Depends(_require_sms)):
    return success_response(data=SmsCodeService(config=config).send_verified(
        payload.phone, payload.purpose, _client_ip(request) or "unknown",
        payload.challenge_id, payload.challenge_answer,
    ))


@auth_router.post("/phone/login", response_model=ResponseApi[AuthSession])
@django_db_connection
@transaction.atomic
def phone_login(
    payload: PhoneLoginRequest, request: Request, response: Response,
    config: SmsConfig = Depends(_require_sms),
):
    client_ip = _client_ip(request)
    limit_auth_requests("login", client_ip)
    SmsCodeService(config=config).consume(payload.phone, "login", payload.code, client_ip or "unknown")
    user = PhoneAuthService.authenticate(payload, client_ip=client_ip)
    profile = UserService.get_current_user(user.id).user
    return success_response(data=_build_session(profile, None, response, request), message="登录成功")


@auth_router.post("/credentials", response_model=ResponseApi[AuthSession], dependencies=[Depends(_require_sms)])
@django_db_connection
@transaction.atomic
def setup_credentials(
    payload: InitialCredentialsRequest, request: Request, response: Response,
    access_token: str = Cookie(default=""), user_id: int = Depends(get_current_user_id),
):
    from ..service.auth_session_service import AuthSessionService
    from ..utils.jwt_util import decode_access_token

    token = decode_access_token(access_token)
    session = SessionModel.objects.filter(id=token["sid"], user_id=user_id, revoked_at__isnull=True).first()
    if session is None:
        raise BusinessException("登录会话已失效，请重新登录", 401)
    user = PhoneAuthService.setup_credentials(session, payload)
    AuthSessionService.revoke_all(user.id, "credentials_initialized")
    profile = UserService.get_current_user(user.id).user
    return success_response(data=_build_session(profile, None, response, request), message="账号和密码已设置")
