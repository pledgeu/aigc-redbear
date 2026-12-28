# ruff: noqa: E402
"""Server session transitions and protocol tests; no database/network allowed."""

from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()
from django.db.backends.base.base import BaseDatabaseWrapper
from fastapi import FastAPI, HTTPException, Response
from fastapi.testclient import TestClient

from applications.hidata_backend.hidata_common_backend.src.middleware.security import (
    SecurityMiddleware,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    auth_session_service as sessions,
)
from applications.hidata_backend.hidata_common_backend.src.utils import (
    auth_cookie,
    jwt_util,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    def blocked(*a, **kw):
        raise AssertionError("Database access forbidden")

    monkeypatch.setattr(BaseDatabaseWrapper, "ensure_connection", blocked)
    from applications.hidata_backend.hidata_common_backend.src.service import login_guard_service
    monkeypatch.setattr(login_guard_service, "check_login_allowed", lambda _: None)
    monkeypatch.setattr(
        sessions.settings,
        "AUTH_SESSION_HASH_SECRET",
        "isolated-refresh-secret-at-least-thirty-two-bytes",
    )
    monkeypatch.setattr(sessions.settings, "REFRESH_TOKEN_EXPIRE_DAYS", 14)
    monkeypatch.setattr(sessions.settings, "REFRESH_ROTATION_GRACE_SECONDS", 10)
    monkeypatch.setattr(sessions.settings, "AUTH_SESSIONS_ENABLED", False)
    monkeypatch.setattr(sessions.settings, "COOKIE_SECURE", False)
    monkeypatch.setattr(sessions.settings, "COOKIE_DOMAIN", None)


class Store:
    def __init__(self, row=None):
        self.row = row
        self.filters = []
        self.locked = False

    def select_for_update(self):
        self.locked = True
        return self

    def select_related(self, *args):
        return self

    def filter(self, **kwargs):
        self.filters.append(kwargs)
        return self

    def first(self):
        return self.row

    def create(self, **kwargs):
        self.created = kwargs
        self.row = SimpleNamespace(id=uuid4(), version=1, **kwargs)
        return self.row


def row(secret="old-secret-value-that-is-at-least-32-chars"):
    now = timezone.now()
    saved = []
    return SimpleNamespace(
        id=uuid4(),
        user_id=7,
        user=SimpleNamespace(id=7, account="qa", status=1),
        refresh_token_hash=sessions._refresh_hash(secret),
        previous_refresh_token_hash=None,
        version=1,
        expires_at=now + timedelta(days=1),
        revoked_at=None,
        rotated_at=None,
        save=lambda **kwargs: saved.append(kwargs),
        saved=saved,
    )


def test_refresh_hash_independent_of_jwt_secret_and_rs256(monkeypatch):
    monkeypatch.setattr(sessions.settings, "JWT_SECRET", None)
    assert len(sessions._refresh_hash("token")) == 64
    monkeypatch.setattr(sessions.settings, "AUTH_SESSION_HASH_SECRET", "")
    with pytest.raises(RuntimeError):
        sessions._refresh_hash("token")


def test_create_stores_only_hash_and_scopes_access_claims(monkeypatch):
    store = Store()
    monkeypatch.setattr(sessions.AuthSession, "objects", store)
    calls = []
    monkeypatch.setattr(
        jwt_util, "create_access_token", lambda *args: calls.append(args) or "access"
    )
    issued = sessions.AuthSessionService.create.__wrapped__(
        SimpleNamespace(id=7, account="qa")
    )
    assert issued.refresh_token not in str(store.created)
    secret = issued.refresh_token.split(".", 1)[1]
    assert store.created["refresh_token_hash"] == sessions._refresh_hash(secret)
    assert calls[0] == (7, "qa", str(issued.session.id), 1)


def test_rotate_locks_replaces_secret_and_increments_access_version(monkeypatch):
    current = row()
    store = Store(current)
    monkeypatch.setattr(sessions.AuthSession, "objects", store)
    monkeypatch.setattr(jwt_util, "create_access_token", lambda *args: "access-v2")
    old_hash = current.refresh_token_hash
    issued = sessions.AuthSessionService._rotate_transaction.__wrapped__(
        str(current.id) + ".old-secret-value-that-is-at-least-32-chars"
    )
    assert store.locked and current.version == 2
    assert current.previous_refresh_token_hash == old_hash
    assert current.refresh_token_hash != old_hash and issued.access_token == "access-v2"


def test_concurrent_rotation_grace_preserves_current_session(monkeypatch):
    current = row("new-secret-value-that-is-at-least-32-chars")
    current.previous_refresh_token_hash = sessions._refresh_hash(
        "old-secret-value-that-is-at-least-32-chars"
    )
    current.rotated_at = timezone.now()
    monkeypatch.setattr(sessions.AuthSession, "objects", Store(current))
    with pytest.raises(BusinessException) as caught:
        sessions.AuthSessionService._rotate_transaction.__wrapped__(
            str(current.id) + ".old-secret-value-that-is-at-least-32-chars"
        )
    assert caught.value.code == 40901 and current.revoked_at is None


def test_late_replay_is_persisted_before_raising(monkeypatch):
    current = row("new-secret-value-that-is-at-least-32-chars")
    current.previous_refresh_token_hash = sessions._refresh_hash(
        "old-secret-value-that-is-at-least-32-chars"
    )
    current.rotated_at = timezone.now() - timedelta(seconds=20)
    monkeypatch.setattr(sessions.AuthSession, "objects", Store(current))
    outcome = sessions.AuthSessionService._rotate_transaction.__wrapped__(
        str(current.id) + ".old-secret-value-that-is-at-least-32-chars"
    )
    assert (
        isinstance(outcome, BusinessException)
        and current.revoked_at
        and current.version == 2
    )
    monkeypatch.setattr(
        sessions.AuthSessionService, "_rotate_transaction", lambda *args: outcome
    )
    with pytest.raises(BusinessException):
        sessions.AuthSessionService.rotate("ignored")


def test_logout_refresh_requires_real_secret(monkeypatch):
    current = row()
    monkeypatch.setattr(sessions.AuthSession, "objects", Store(current))
    assert not sessions.AuthSessionService.revoke_refresh.__wrapped__(
        str(current.id) + ".wrong-secret-value-that-is-at-least-32-chars"
    )
    assert current.revoked_at is None
    assert sessions.AuthSessionService.revoke_refresh.__wrapped__(
        str(current.id) + ".old-secret-value-that-is-at-least-32-chars"
    )
    assert current.revoked_at is not None


def test_access_lookup_binds_owner_version_active_expiry(monkeypatch):
    store = Store(None)
    monkeypatch.setattr(sessions.AuthSession, "objects", store)
    with pytest.raises(HTTPException):
        sessions.AuthSessionService.validate_access_payload(
            {"sid": str(uuid4()), "sv": 2, "sub": "7"}
        )
    query = store.filters[-1]
    assert (
        query["user_id"] == 7
        and query["version"] == 2
        and query["revoked_at__isnull"]
        and query["user__status"] == 1
    )
    assert "expires_at__gt" in query


def test_refresh_cookie_secure_path_lifetime_and_clear(monkeypatch):
    monkeypatch.setattr(sessions.settings, "COOKIE_SECURE", True)
    response = Response()
    auth_cookie.set_auth_cookies(response, "access", "refresh")
    headers = response.headers.getlist("set-cookie")
    refresh = next(value for value in headers if value.startswith("refresh_token="))
    assert (
        "HttpOnly" in refresh
        and "Secure" in refresh
        and "Path=/api/auth" in refresh
        and "Max-Age=1209600" in refresh
    )
    csrf = next(value for value in headers if value.startswith("csrf_token="))
    assert "HttpOnly" not in csrf and "Max-Age=1209600" in csrf
    response = Response()
    auth_cookie.clear_auth_cookies(response)
    assert any(
        "refresh_token=" in value and "Path=/api/auth" in value and "Max-Age=0" in value
        for value in response.headers.getlist("set-cookie")
    )


def test_refresh_requires_csrf_even_after_access_cookie_expiry():
    app = FastAPI()
    app.add_middleware(SecurityMiddleware)

    @app.post("/api/auth/refresh")
    def refresh():
        return {"ok": True}

    with TestClient(app) as client:
        client.cookies.set("refresh_token", "opaque")
        assert client.post("/api/auth/refresh").status_code == 403
        client.cookies.set("csrf_token", "proof")
        assert (
            client.post(
                "/api/auth/refresh", headers={"x-csrf-token": "proof"}
            ).status_code
            == 200
        )


def test_rs256_session_claims_preserve_jwks_and_enforcement(monkeypatch):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    public = (
        key.public_key()
        .public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        .decode()
    )
    monkeypatch.setattr(jwt_util, "JWT_ALGORITHM", "RS256")
    monkeypatch.setattr(jwt_util, "JWT_SIGNING_KEY", private)
    monkeypatch.setattr(jwt_util, "JWT_VERIFICATION_KEY", public)
    monkeypatch.setattr(sessions.settings, "AUTH_SESSIONS_ENABLED", True)
    captured = []
    monkeypatch.setattr(
        sessions.AuthSessionService,
        "validate_access_payload",
        lambda payload: captured.append(payload),
    )
    token = jwt_util.create_access_token(7, "qa", str(uuid4()), 2)
    payload = jwt_util.decode_access_token(token)
    assert payload["sv"] == 2 and payload["sid"] and len(captured) == 1
    jwks = jwt_util.get_jwks()
    assert jwks["keys"][0]["kty"] == "RSA" and "d" not in jwks["keys"][0]


def test_missing_session_claims_rejected():
    with pytest.raises(HTTPException):
        sessions.AuthSessionService.validate_access_payload({"sub": "7"})


def test_refresh_protocol_clears_invalid_cookie_but_keeps_concurrent_cookie(
    monkeypatch,
):
    from fastapi.responses import JSONResponse

    from applications.hidata_backend.hidata_common_backend.src.controller.auth_controller import (
        auth_router,
    )

    monkeypatch.setattr(sessions.settings, "AUTH_SESSIONS_ENABLED", True)
    app = FastAPI()
    app.include_router(auth_router)

    @app.exception_handler(BusinessException)
    def error(request, exc):
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "message": exc.message},
        )

    def failed(*args):
        raise BusinessException("expired", 401)

    monkeypatch.setattr(sessions.AuthSessionService, "rotate", failed)
    with TestClient(app) as client:
        response = client.post(
            "/api/auth/refresh", cookies={"refresh_token": "invalid"}
        )
        assert response.status_code == 401 and any(
            "Max-Age=0" in value for value in response.headers.get_list("set-cookie")
        )

        def conflict(*args):
            raise BusinessException("other tab", 409, code=40901)

        monkeypatch.setattr(sessions.AuthSessionService, "rotate", conflict)
        response = client.post(
            "/api/auth/refresh", cookies={"refresh_token": "previous"}
        )
        assert (
            response.status_code == 409
            and response.json()["code"] == 40901
            and not response.headers.get_list("set-cookie")
        )


def test_disabled_sessions_never_create_database_rows(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.controller.auth_controller import (
        _build_session,
    )
    from applications.hidata_backend.hidata_common_backend.src.schema.users_schema import (
        UserResponseSchema,
    )

    def fail(*args):
        raise AssertionError("Feature off must not create session")

    monkeypatch.setattr(sessions.AuthSessionService, "create", fail)
    response = Response()
    user = UserResponseSchema(
        id=7, account="qa", role="user", status=1, created_at=timezone.now()
    )
    session = _build_session(user, "legacy-access", response)
    assert session.authenticated and not any(
        value.startswith("refresh_token=")
        for value in response.headers.getlist("set-cookie")
    )


def test_refresh_cannot_bypass_password_lockout(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import login_guard_service
    current = row()
    monkeypatch.setattr(sessions.AuthSession, "objects", Store(current))
    def deny(user_id):
        assert user_id == current.user_id
        raise BusinessException("登录已封锁", status_code=403, code=40310)
    monkeypatch.setattr(login_guard_service, "check_login_allowed", deny)
    with pytest.raises(BusinessException) as caught:
        sessions.AuthSessionService._rotate_transaction.__wrapped__(
            str(current.id) + ".old-secret-value-that-is-at-least-32-chars"
        )
    assert caught.value.code == 40310
    assert current.saved == []
