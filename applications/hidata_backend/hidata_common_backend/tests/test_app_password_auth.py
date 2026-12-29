"""Exercise the actual cookie routes and ORM using an isolated SQLite database."""
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from django.db import connections
from django.db.backends.base.base import BaseDatabaseWrapper
from django.db.backends.sqlite3.base import DatabaseWrapper
from fastapi.testclient import TestClient

from applications.hidata_backend.hidata_common_backend.src.main import app
from applications.hidata_backend.hidata_common_backend.src.config.settings import settings
from applications.hidata_backend.hidata_common_backend.src.mapper.users_mapper import UserMapper
from applications.hidata_backend.hidata_common_backend.src.model.auth_session_model import AuthSession
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    Plan, UserPointAccount, UserSubscription,
)
from applications.hidata_backend.hidata_common_backend.src.model.login_guard_model import LoginGuard
from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
    PersonalInvitation, PhoneIdentity, User, UserProfile,
)
from applications.hidata_backend.hidata_common_backend.src.service import login_guard_service as guard
from applications.hidata_backend.hidata_common_backend.src.utils import admin_access
from applications.hidata_backend.hidata_common_backend.src.utils.redis_util import RedisUtilError, redis_util

_ensure_connection = BaseDatabaseWrapper.ensure_connection
SIGNUP = "/api/auth/register"
LOGIN = "/api/auth/login"
CREDENTIALS = {"account": "abc", "password": " test-password "}


@pytest.fixture
def browser(monkeypatch, tmp_path):
    # HTTP worker threads have separate connections. Permit only this test's
    # local SQLite file and keep repository guards on every other connection.
    database = str(tmp_path / "accounts.sqlite")
    config = dict(connections["default"].settings_dict)
    config.update(ENGINE="django.db.backends.sqlite3", NAME=database, OPTIONS={}, TIME_ZONE=None)
    monkeypatch.setitem(connections.settings, "default", config)
    connection = DatabaseWrapper(config, alias="default")
    monkeypatch.setattr(connections._connections, "default", connection)

    def ensure_local(self):
        assert self.settings_dict["NAME"] == database
        return _ensure_connection(self)

    monkeypatch.setattr(DatabaseWrapper, "ensure_connection", ensure_local)
    tables = (User, UserProfile, PhoneIdentity, Plan, UserSubscription, UserPointAccount,
              AuthSession, LoginGuard, PersonalInvitation)
    with connection.schema_editor() as editor:
        for model in tables:
            monkeypatch.setattr(model._meta, "db_table", model._meta.db_table.split(".")[-1].strip('"'))
            editor.create_model(model)
    Plan.objects.create(code="free", name="Free", status=1)
    monkeypatch.setattr(admin_access, "ADMIN_ACCOUNTS", frozenset({"ops"}))
    monkeypatch.setattr(settings, "APP_ENV", "test")
    monkeypatch.setattr(settings, "AUTH_SESSIONS_ENABLED", True)
    monkeypatch.setattr(settings, "AUTH_SESSION_HASH_SECRET", "offline-only-" + "a" * 32)
    monkeypatch.setattr(settings, "REFRESH_TOKEN_EXPIRE_DAYS", 14)
    monkeypatch.setattr(settings, "COOKIE_DOMAIN", None)
    monkeypatch.setattr(settings, "COOKIE_SECURE", True)
    monkeypatch.setattr(redis_util, "ping", lambda: True)
    monkeypatch.setattr(redis_util, "close", lambda: None)
    try:
        with TestClient(app, base_url="https://offline.test", client=("192.0.2.10", 123)) as client:
            yield client
    finally:
        connection.close()


def test_signup_is_a_logged_in_free_user_and_password_remains_exact(browser):
    signup = browser.post(SIGNUP, json={**CREDENTIALS, "account": " abc ", "email": "qa@example.test"})
    assert signup.status_code == 200
    profile = signup.json()["data"]
    assert profile["authenticated"] and not profile["mfa_required"]
    assert profile["user"]["account"] == profile["user"]["username"] == "abc"
    assert profile["user"]["role"] == "user"
    assert "password" not in signup.text and "access_token" not in signup.text
    assert all("HttpOnly" in value and "Secure" in value for value in signup.headers.get_list("set-cookie")
               if value.startswith(("access_token=", "refresh_token=")))
    assert browser.get("/api/auth/me").json()["data"]["profile"]["email"] == "qa@example.test"
    user = User.objects.get()
    assert user.password_hash.startswith("argon2$") and user.last_login_ip == "192.0.2.10"
    assert UserSubscription.objects.get(user=user).plan.code == "free"
    wallet = UserPointAccount.objects.get(user=user)
    assert wallet.balance == wallet.frozen_balance == 0
    assert browser.post(SIGNUP, json=CREDENTIALS).status_code == 409
    csrf = {"x-csrf-token": browser.cookies["csrf_token"]}
    for changes in ({"role": "admin"}, {"metadata": {"platform_membership": {"tier": "team"}}}):
        assert browser.patch("/api/auth/profile", headers=csrf, json=changes).status_code == 422
    assert browser.patch("/api/auth/profile", headers=csrf, json={"username": "ops"}).status_code == 200
    assert not admin_access.can_access_admin(User.objects.get())
    assert browser.post("/api/auth/logout", headers=csrf).status_code == 200
    assert browser.get("/api/auth/me").status_code == 401
    assert browser.post(LOGIN, json={**CREDENTIALS, "password": "test-password"}).status_code == 401
    assert browser.post(LOGIN, json=CREDENTIALS).status_code == 200
    assert browser.get("/api/auth/me").json()["data"]["user"]["id"] == user.id


def test_signed_in_numeric_account_never_uses_a_phone_identity(browser, monkeypatch):
    monkeypatch.setenv("SMS_AUTH_ENABLED", "true")
    creds = {**CREDENTIALS, "account": "13800000001"}
    assert browser.post(SIGNUP, json=creds).status_code == 200
    assert browser.post(LOGIN, json=creds).status_code == 200
    assert browser.get("/api/auth/me").json()["data"]["user"]["needs_credentials"] is False


def test_cannot_register_reserved_accounts_or_inject_privileges(browser, caplog):
    for name in ("ops", "OpS", " ｏｐｓ "):
        assert browser.post(SIGNUP, json={**CREDENTIALS, "account": name}).status_code == 409
    for change in ({"account": "ab"}, {"account": "a b"}, {"password": " " * 9},
                   {"role": "super_admin"}, {"balance": 50}, {"phone": "13800000001", "code": "123456"}):
        assert browser.post(SIGNUP, json={**CREDENTIALS, **change}).status_code == 422
    assert not User.objects.exists()
    assert all(CREDENTIALS["password"] not in str(vars(record)) for record in caplog.records)


def test_signup_handles_racing_duplicate_and_rolls_back_invalid_invite(browser, monkeypatch):
    assert browser.post(SIGNUP, json={**CREDENTIALS, "referral_code": "P-NO-SUCH-CODE"}).status_code == 422
    assert not User.objects.exists()
    User.objects.create(account="abc", password_hash="!")
    lookup = UserMapper.get_user_by_account
    seen = []

    def raced_lookup(name):
        seen.append(name)
        return None if len(seen) == 1 else lookup(name)

    monkeypatch.setattr(UserMapper, "get_user_by_account", raced_lookup)
    assert browser.post(SIGNUP, json=CREDENTIALS).status_code == 409
    assert User.objects.count() == 1 and not AuthSession.objects.exists()


def test_invitation_only_records_attribution_without_any_free_points_or_coupons(browser):
    inviter = User.objects.create(account="inviter", password_hash="!")
    PersonalInvitation.objects.create(user=inviter, code="P-TEST")
    UserPointAccount.objects.create(user=inviter, balance=7)
    assert browser.post(SIGNUP, json={**CREDENTIALS, "referral_code": "P-TEST"}).status_code == 200
    user = User.objects.get(account="abc")
    assert PersonalInvitation.objects.get(user=user).inviter_id == inviter.id
    assert UserPointAccount.objects.get(user_id=user.id).balance == 0
    assert UserPointAccount.objects.get(user_id=inviter.id).balance == 7


def test_phone_checkout_and_mock_credit_routes_are_not_mounted(browser, monkeypatch):
    monkeypatch.setenv("SMS_AUTH_ENABLED", "true")
    monkeypatch.setattr(settings, "ALIPAY_ENABLED", True)
    monkeypatch.setattr(settings, "PAYMENT_MOCK_ENABLED", True)
    assert browser.get("/api/auth/sms/config").json()["data"]["enabled"] is False
    assert browser.get("/api/orders/payments/channels").json() == {"items": []}
    for path in ("auth/sms/code", "auth/sms/challenge", "auth/phone/login", "auth/credentials",
                 "orders", "orders/1/payments", "orders/payments/notify/alipay", "orders/payments/notify/wechat_pay",
                 "orders/payments/1/mock/confirm", "orders/payments/1/sandbox/confirm", "orders/payments/1/alipay/sync"):
        assert browser.post("/api/" + path, json={}).status_code in (404, 405)


@pytest.mark.parametrize("path,operation,limit", [(SIGNUP, "register", 5), (LOGIN, "login", 30)])
def test_ip_limits_fail_closed_and_ignore_untrusted_forwarding(browser, monkeypatch, path, operation, limit):
    monkeypatch.setattr(settings, "APP_ENV", "production")
    increment = Mock(side_effect=[limit + 1, RedisUtilError("offline")])
    monkeypatch.setattr(redis_util, "increment", increment)
    monkeypatch.setattr(redis_util, "ttl", lambda key: 21)
    reply = browser.post(path, headers={"x-forwarded-for": "203.0.113.42"}, json=CREDENTIALS)
    assert reply.status_code == 429 and reply.headers["Retry-After"] == "21"
    increment.assert_called_once_with(guard.guard_key("auth:" + operation, "192.0.2.10"), ttl_seconds=60)
    assert browser.post(path, json=CREDENTIALS).status_code == 503
    assert not User.objects.exists() and not LoginGuard.objects.exists()


@pytest.mark.parametrize("account,role,status,allowed", [
    ("ops", "admin", 1, True), ("ops", "super_admin", 1, True),
    ("ops", "user", 1, False), ("other", "super_admin", 1, False), ("ops", "admin", 2, False),
])
def test_chat_reconciliation_requires_active_role_and_exact_admin_account(monkeypatch, account, role, status, allowed):
    from applications.hidata_backend.hidata_common_backend.src.service import open_chat_reconciliation as reconciliation

    monkeypatch.setattr(admin_access, "ADMIN_ACCOUNTS", frozenset({"ops"}))
    users, tasks = Mock(), Mock()
    users.filter.return_value.first.return_value = SimpleNamespace(account=account, role=role, status=status)
    tasks.filter.return_value.values_list.return_value.first.return_value = None
    monkeypatch.setattr(reconciliation.User, "objects", users)
    monkeypatch.setattr(reconciliation.GenerateTask, "objects", tasks)
    with pytest.raises(reconciliation.native.OpenError) as exc:
        unwrap(reconciliation.resolve)(1, "GT1", None)
    assert exc.value.status == (404 if allowed else 403)
    assert tasks.filter.called is allowed
