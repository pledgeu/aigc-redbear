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
from applications.hidata_backend.hidata_common_backend.src.schema.auth_schema import (
    AuthLoginRequest,
    AuthRegisterRequest,
    AuthSession,
    EmailCodeRequest,
    EmailRegisterRequest,
)
from applications.hidata_backend.hidata_common_backend.src.schema.common_schema import (
    ResponseApi,
    success_response,
)
from applications.hidata_backend.hidata_common_backend.src.schema.users_schema import (
    CurrentUserResponseSchema,
    UserLoginSchema,
    UserProfileUpdateSchema,
    UserRegisterSchema,
)
from applications.hidata_backend.hidata_common_backend.src.service.users_service import (
    UserService,
)
from applications.hidata_backend.hidata_common_backend.src.utils.auth_cookie import (
    ACCESS_COOKIE,
    REFRESH_COOKIE,
    clear_auth_cookies,
    set_auth_cookies,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
    JWT_EXPIRE_MINUTES,
    get_current_user_id,
)

from applications.hidata_backend.hidata_common_backend.src.schema.phone_auth_schema import (
    PhoneRegisterRequest, PhoneLoginRequest, SmsChallengeRequest, SendCodeRequest, SetupCredentialsRequest,
)
from applications.hidata_backend.hidata_common_backend.src.service.phone_auth_service import PhoneAuthService, ReservedPhoneAccounts
from applications.hidata_backend.hidata_common_backend.src.service.open_console_access import self_service_enabled
from applications.hidata_backend.hidata_common_backend.src.service.auth_session_service import _client_ip
from applications.hidata_backend.hidata_common_backend.src.service.sms_code_service import SmsCodeService
from applications.hidata_backend.hidata_common_backend.src.service.email_code_service import (
    EmailCodeService,
    email_auth_enabled,
    email_registration_ready,
)
from applications.hidata_backend.hidata_common_backend.src.provider.sms.tencent_sms import SmsConfig


auth_router = APIRouter(
    prefix="/api/auth",
    tags=["hidata_common_backend模块"],
)


def _build_session(
    user, token: str, response: Response, request: Request | None = None
) -> AuthSession:
    if settings.AUTH_SESSIONS_ENABLED:
        from applications.hidata_backend.hidata_common_backend.src.service.auth_session_service import (
            AuthSessionService,
        )

        issued = AuthSessionService.create(user, request)
        set_auth_cookies(response, issued.access_token, issued.refresh_token)
    else:
        set_auth_cookies(response, token)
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
    request_data: PhoneRegisterRequest | EmailRegisterRequest | AuthRegisterRequest,
    response: Response,
    http_request: Request,
):
    if isinstance(request_data, PhoneRegisterRequest):
        return _phone_login_response(request_data, response, http_request, registration=True)
    if isinstance(request_data, EmailRegisterRequest):
        EmailCodeService().consume(request_data.email, request_data.code, _sms_client_ip(http_request))
        if ReservedPhoneAccounts.is_admin(request_data.email):
            raise BusinessException("该账号不可使用，请更换邮箱", 409)
        user = UserService.register(
            UserRegisterSchema(account=request_data.email, password=request_data.password,
                               username=request_data.email.partition("@")[0][:50]),
            verified_email=request_data.email,
        )
        result = UserService.login(
            UserLoginSchema(account=user.account, password=request_data.password),
            client_ip=_client_ip(http_request),
        )
        return success_response(
            data=_build_session(result.user, result.token, response, http_request),
            message="注册成功",
        )
    if self_service_enabled():
        # A broken verification channel must never switch signup to password-only.
        if email_auth_enabled():
            raise BusinessException("请使用验证码注册", 403)
        if SmsConfig.load().enabled:
            raise BusinessException("请使用手机号和短信验证码注册", 403)
        if request_data.account.strip() != request_data.account or not request_data.account.isprintable():
            raise BusinessException("账号不能有首尾空格或控制字符", 422)
        if ReservedPhoneAccounts.is_admin(request_data.account):
            raise BusinessException("该账号不可使用，请更换账号", 409)
    registered = UserService.register(
        UserRegisterSchema(
            account=request_data.account,
            password=request_data.password,
            username=request_data.username,
            referral_code=request_data.referral_code,
        )
    )
    if request_data.email:
        UserService.update_profile(
            registered.id,
            UserProfileUpdateSchema(email=request_data.email),
        )

    login_result = UserService.login(
        UserLoginSchema(
            account=request_data.account,
            password=request_data.password,
        ),
        client_ip=_client_ip(http_request),
    )

    return success_response(
        data=_build_session(
            login_result.user, login_result.token, response, http_request
        ),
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
    result = UserService.login(
        UserLoginSchema(
            account=request_data.account,
            password=request_data.password,
        ),
        client_ip=_client_ip(http_request),
    )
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
    refresh_token: str | None = Cookie(default=None, alias=REFRESH_COOKIE),
    access_token: str | None = Cookie(default=None, alias=ACCESS_COOKIE),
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
    refresh_token: str | None = Cookie(default=None, alias=REFRESH_COOKIE),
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
    access_token: str = Cookie(default="", alias=ACCESS_COOKIE), user_id: int = Depends(get_current_user_id)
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
    access_token: str = Cookie(default="", alias=ACCESS_COOKIE), user_id: int = Depends(get_current_user_id)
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
def session_status(access_token: str = Cookie(default="", alias=ACCESS_COOKIE)):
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


def _sms_client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


@auth_router.get("/sms/config")
def sms_configuration():
    config = SmsConfig.load()
    data = {"enabled": bool(config.ready and settings.AUTH_SESSIONS_ENABLED),
            "retry_after": config.cooldown, "expires_in": config.ttl}
    if self_service_enabled():
        data["account_registration"] = not config.enabled and not email_auth_enabled()
        data["email_registration"] = email_registration_ready()
    return success_response(data=data)


@auth_router.post("/email/code")
def email_code(payload: EmailCodeRequest, request: Request):
    # Give no indication of account existence until the mailbox has been verified.
    return success_response(data=EmailCodeService().send(payload.email, _sms_client_ip(request)))


@auth_router.post("/sms/challenge")
def sms_challenge(payload: SmsChallengeRequest, request: Request):
    _require_sessions()
    return success_response(data=SmsCodeService().create_math_challenge(payload.phone, payload.purpose, _sms_client_ip(request)))


@auth_router.post("/sms/code")
def sms_code(payload: SendCodeRequest, request: Request):
    _require_sessions()
    return success_response(data=SmsCodeService().send_verified(payload.phone, payload.purpose,
        _sms_client_ip(request), payload.challenge_id, payload.challenge_answer))


def _issue_phone_session(user, response, request):
    from applications.hidata_backend.hidata_common_backend.src.service.auth_session_service import AuthSessionService
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import PhoneIdentity
    issued = AuthSessionService.create(user, request)
    set_auth_cookies(response, issued.access_token, issued.refresh_token)
    profile = UserService.get_current_user(user.id).user.model_dump(mode="json")
    identity = PhoneIdentity.objects.get(user_id=user.id)
    profile.update(phone_masked=identity.phone[:3] + "****" + identity.phone[-4:], needs_credentials=not identity.credentials_initialized)
    return success_response(data={"authenticated": True, "expires_in": JWT_EXPIRE_MINUTES * 60, "user": profile})


def _phone_login_response(payload, response, request, *, registration=False):
    _require_sessions()
    SmsCodeService().consume(payload.phone, "register" if registration else "login", payload.code, _sms_client_ip(request))
    user = PhoneAuthService.authenticate(payload, registration=registration, client_ip=_client_ip(request))
    return _issue_phone_session(user, response, request)


@auth_router.post("/phone/login")
@django_db_connection
@transaction.atomic
def phone_login(payload: PhoneLoginRequest, response: Response, request: Request):
    return _phone_login_response(payload, response, request)


@auth_router.post("/credentials")
@django_db_connection
@transaction.atomic
def setup_credentials(payload: SetupCredentialsRequest, response: Response, request: Request,
                      access_token: str = Cookie(default="", alias=ACCESS_COOKIE), user_id: int = Depends(get_current_user_id)):
    _require_sessions()
    from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import decode_access_token
    from applications.hidata_backend.hidata_common_backend.src.service.auth_session_service import AuthSessionService
    from applications.hidata_backend.hidata_common_backend.src.model.auth_session_model import AuthSession as SessionModel
    token = decode_access_token(access_token)
    session = SessionModel.objects.filter(id=token["sid"], user_id=user_id, revoked_at__isnull=True).first()
    if session is None:
        raise BusinessException("登录会话已失效，请重新登录", 401)
    user = PhoneAuthService.setup_credentials(session, payload)
    AuthSessionService.revoke_all(user.id, "credentials_initialized")
    return _issue_phone_session(user, response, request)
