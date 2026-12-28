"""Self-service registration, browser sessions and customer Key isolation."""
import pytest
from django.db import connection
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import (
    auth, environment,  # noqa: F401
)
from applications.hidata_backend.hidata_common_backend.tests.test_sms_codes import (
    harness, math_answer, redis_server,  # noqa: F401
)
from applications.hidata_backend.hidata_common_backend.src.config.settings import settings
from applications.hidata_backend.hidata_common_backend.src.controller import auth_controller, open_platform_controller
from applications.hidata_backend.hidata_common_backend.src.middleware.security import SecurityMiddleware
from applications.hidata_backend.hidata_common_backend.src.model.auth_session_model import AuthSession
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import Plan, UserPointAccount, UserSubscription
from applications.hidata_backend.hidata_common_backend.src.model.login_guard_model import LoginGuard
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenApplication
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User, UserProfile, PhoneIdentity
from applications.hidata_backend.hidata_common_backend.src.service import phone_auth_service
from applications.hidata_backend.hidata_common_backend.src.utils.auth_cookie import (
    ACCESS_COOKIE, COOKIE_PREFIX, CSRF_COOKIE, REFRESH_COOKIE,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException, business_exception_handler
from applications.hidata_backend.hidata_manage_backend.src.utils.security import require_admin


@pytest.fixture
def site(environment, monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("HISPEED_CONSOLE_ACCOUNTS", "*")
    monkeypatch.setenv("ADMIN_ALLOWED_ACCOUNTS", "site_admin")
    monkeypatch.setenv("SMS_AUTH_ENABLED", "false")
    monkeypatch.setattr(settings, "AUTH_SESSIONS_ENABLED", True)
    monkeypatch.setattr(settings, "AUTH_SESSION_HASH_SECRET", "isolated-session-" * 3)
    monkeypatch.setattr(settings, "REFRESH_TOKEN_EXPIRE_DAYS", 14)
    monkeypatch.setattr(settings, "REFRESH_ROTATION_GRACE_SECONDS", 10)
    monkeypatch.setattr(settings, "COOKIE_DOMAIN", None)
    monkeypatch.setattr(settings, "COOKIE_SECURE", True)
    with connection.schema_editor() as editor:
        for model in (Plan, UserSubscription, UserProfile, PhoneIdentity, AuthSession, LoginGuard):
            monkeypatch.setattr(model._meta, "db_table", model._meta.db_table.split(".")[-1].strip('"'))
            editor.create_model(model)
    Plan.objects.create(code="free", name="免费套餐")
    app = FastAPI()
    app.add_middleware(SecurityMiddleware)
    app.add_exception_handler(BusinessException, business_exception_handler)
    app.include_router(auth_controller.auth_router)
    app.include_router(open_platform_controller.developer_router)

    @app.get("/admin")
    def admin(identity=Depends(require_admin)):
        return {"account": identity.account}

    return app


def browser(site):
    return TestClient(site, base_url="https://standalone.example.test")


def login_headers(client):
    return {"X-CSRF-Token": client.cookies[CSRF_COOKIE]}


def test_only_the_configured_cookie_namespace_is_used_and_cleared(site):
    # Rerun this suite with HISPEED_COOKIE_PREFIX=hispeed_ to exercise both deployments.
    other = "" if COOKIE_PREFIX else "hispeed_"
    with browser(site) as client:
        for name in ("access_token", "refresh_token", "csrf_token"):
            client.cookies.set(other + name, "foreign", domain=".example.test")
        assert client.get("/api/auth/me").status_code == 401
        credentials = {"account": "session_owner", "password": "test-password"}
        response = client.post("/api/auth/register", json=credentials)
        assert response.status_code == 200
        issued = response.headers.get_list("set-cookie")
        expected = {ACCESS_COOKIE, REFRESH_COOKIE, CSRF_COOKIE}
        assert {line.split("=", 1)[0] for line in issued} == expected
        assert all("Secure" in line and "Domain=" not in line for line in issued)
        assert client.get("/api/auth/sessions").json()["data"]["items"][0]["is_current"]
        assert client.post("/api/auth/refresh", headers={"X-CSRF-Token": "foreign"}).status_code == 403
        assert client.post("/api/auth/refresh", headers=login_headers(client)).status_code == 200
        response = client.post("/api/auth/logout", headers=login_headers(client))
        assert response.status_code == 200
        assert {line.split("=", 1)[0] for line in response.headers.get_list("set-cookie")} == expected
        assert client.cookies[other + "access_token"] == "foreign"
        assert client.get("/api/auth/me").status_code == 401


def test_password_registration_key_use_and_account_boundaries(site, environment):
    credentials = {"account": "member_a", "password": "test-password"}
    with browser(site) as owner, browser(site) as other:
        assert owner.get("/api/auth/sms/config").json()["data"]["account_registration"] is True
        result = owner.post("/api/auth/register", json={**credentials, "email": "a@example.test"})
        assert result.status_code == 200 and result.json()["data"]["user"]["role"] == "user"
        user_id = result.json()["data"]["user"]["id"]
        assert UserPointAccount.objects.get(user_id=user_id).balance == 0
        assert UserSubscription.objects.get(user_id=user_id).plan.code == "free"
        assert owner.get("/admin").status_code == 403
        assert owner.get("/api/auth/me").json()["data"]["profile"]["email"] == "a@example.test"
        assert owner.post("/api/auth/register", json=credentials).status_code == 409
        assert other.post("/api/auth/register", json={**credentials, "account": "SITE_ADMIN"}).status_code == 409
        assert other.post("/api/auth/register", json={**credentials, "account": "member_b"}).status_code == 200

        applications = "/api/developers/applications"
        [app] = owner.get(applications).json()["items"]
        [another] = other.get(applications).json()["items"]
        assert app["id"] != another["id"]
        path = f"{applications}/{app['id']}/keys"
        assert owner.post(path, json={"name": "demo"}).status_code == 403
        assert other.post(path, json={"name": "demo"}, headers=login_headers(other)).status_code == 404
        key = owner.post(path, json={"name": "demo"}, headers=login_headers(owner)).json()
        assert "secret" not in owner.get(path).json()["items"][0]
        assert other.get(path).status_code == 404
        api = environment.external
        assert api.get("/api/open/v1/models", headers=auth(key)).json()["items"][0]["id"] == "image-v1"
        body = {"model": "image-v1", "prompt": "a porcelain cup"}
        assert api.post("/api/open/v1/generations", json=body, headers=auth(key)).status_code == 402
        assert environment.sent == []
        UserPointAccount.objects.filter(user_id=user_id).update(balance=10)
        assert api.post("/api/open/v1/generations", json=body, headers=auth(key)).status_code == 202
        account = UserPointAccount.objects.get(user_id=user_id)
        assert (account.balance, account.frozen_balance) == (3, 7)
        assert UserPointAccount.objects.get(user__account="member_b").balance == 0
        assert owner.post("/api/auth/refresh", headers=login_headers(owner)).status_code == 200
        assert owner.post("/api/auth/logout", headers=login_headers(owner)).status_code == 200
        assert owner.get(applications).status_code == 401
        assert owner.post("/api/auth/login", json=credentials).status_code == 200
        assert owner.get(applications).json()["items"] == [app]
        User.objects.filter(pk=user_id).update(status=2)
        assert owner.get(applications).status_code == 401
        assert api.get("/api/open/v1/models", headers=auth(key)).status_code == 401


def test_allowlist_and_protected_profile_fields(site, monkeypatch):
    with browser(site) as client:
        credentials = {"account": "customer", "password": "test-password"}
        assert client.post("/api/auth/register", json=credentials).status_code == 200
        for body in ({"phone": "13800000001"}, {"metadata": {"platform_membership": {"tier": "team"}}}):
            assert client.patch("/api/auth/profile", json=body, headers=login_headers(client)).status_code == 403
        assert client.patch("/api/auth/profile", json={"username": "edited"}, headers=login_headers(client)).status_code == 200
        monkeypatch.setenv("HISPEED_CONSOLE_ACCOUNTS", "site_admin")
        assert client.get("/api/developers/applications").status_code == 403
        assert "account_registration" not in client.get("/api/auth/sms/config").json()["data"]
        monkeypatch.setenv("HISPEED_CONSOLE_ACCOUNTS", "site_admin, customer")
        assert client.get("/api/developers/applications").status_code == 200
        assert client.get("/admin").status_code == 403


def test_incomplete_sms_config_cannot_enable_password_signup(site, monkeypatch):
    monkeypatch.setenv("SMS_AUTH_ENABLED", "true")
    monkeypatch.setenv("TENCENT_SMS_SECRET_ID", "")
    with browser(site) as client:
        config = client.get("/api/auth/sms/config").json()["data"]
        assert config["enabled"] is False and config["account_registration"] is False
        assert client.post("/api/auth/register", json={"account": "customer", "password": "test-password"}).status_code == 403
        assert not User.objects.filter(account="customer").exists()


@pytest.mark.parametrize("purpose", ["register", "login"])
def test_verified_phone_signup_provisions_one_wallet_and_application(site, harness, monkeypatch, purpose):
    service, sent = harness
    monkeypatch.setattr(auth_controller.SmsConfig, "load", lambda: service.config)
    monkeypatch.setattr(auth_controller, "SmsCodeService", lambda: service)
    monkeypatch.setattr(phone_auth_service, "_lock_phone", lambda _: None)  # PostgreSQL only.
    with browser(site) as client:
        body = {"phone": "13800000001", "purpose": purpose, "agreed_to_terms": True}
        challenge = client.post("/api/auth/sms/challenge", json=body).json()["data"]
        proof = dict(body, challenge_id=challenge["challenge_id"], challenge_answer=math_answer(challenge))
        assert client.post("/api/auth/sms/code", json=proof).status_code == 200
        assert len(sent) == 1
        credentials = {"account": "customer", "password": "test-password"}
        signup = {"phone": body["phone"], "code": sent[0][1], "agreed_to_terms": True}
        path = "/api/auth/phone/login"
        if purpose == "register":
            signup.update(credentials)
            path = "/api/auth/register"
        response = client.post(path, json=signup)
        assert response.status_code == 200
        user_id = response.json()["data"]["user"]["id"]
        assert PhoneIdentity.objects.get(user_id=user_id).phone == body["phone"]
        assert client.post(path, json=signup, headers=login_headers(client)).status_code == 400
        if purpose == "login":
            assert client.post("/api/auth/credentials", json=credentials, headers=login_headers(client)).status_code == 200
        assert UserPointAccount.objects.get(user_id=user_id).balance == 0
        assert OpenApplication.objects.filter(owner_id=user_id).count() == 1
        [app] = client.get("/api/developers/applications").json()["items"]
        path = f"/api/developers/applications/{app['id']}/keys"
        assert client.post(path, json={"name": "demo"}, headers=login_headers(client)).status_code == 201
