"""Phone login over ASGI with local SQLite, ephemeral Redis and an in-memory SMS outbox."""
from datetime import timedelta

import pytest
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.tests.test_app_password_auth import (
    CREDENTIALS, LOGIN, SIGNUP, browser,
)
from applications.hidata_backend.hidata_common_backend.tests.test_sms_codes import harness, redis_server
from applications.hidata_backend.hidata_common_backend.src.config.settings import settings
from applications.hidata_backend.hidata_common_backend.src.controller import auth_controller
from applications.hidata_backend.hidata_common_backend.src.model.auth_session_model import AuthSession
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import UserPointAccount
from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
    PersonalInvitation, PhoneIdentity, User, UserProfile,
)
from applications.hidata_backend.hidata_common_backend.src.service import phone_auth_service

CONFIG = "/api/auth/sms/config"
CHALLENGE = "/api/auth/sms/challenge"
SEND = "/api/auth/sms/code"
PHONE_LOGIN = "/api/auth/phone/login"
SETUP = "/api/auth/credentials"
PHONE = "13800000001"
CONSENT = {"phone": PHONE, "agreed_to_terms": True}
REQUEST = {**CONSENT, "purpose": "login"}


@pytest.fixture
def outbox(monkeypatch, harness):
    service, sent = harness
    monkeypatch.setattr(type(service.config), "load", lambda: service.config)
    monkeypatch.setattr(auth_controller, "SmsCodeService", lambda **kwargs: service)
    # The service takes a transaction-scoped advisory lock in PostgreSQL.
    monkeypatch.setattr(phone_auth_service, "_lock_phone", lambda phone: None)
    return sent


def issue_code(browser, outbox):
    challenge = browser.post(CHALLENGE, json=REQUEST).json()["data"]
    left, right = challenge["left"], challenge["right"]
    answer = left + right if challenge["operator"] == "+" else left - right
    payload = {**REQUEST, "challenge_id": challenge["challenge_id"], "challenge_answer": str(answer)}
    sent = browser.post(SEND, json=payload)
    assert sent.json()["data"] == {"expires_in": 600, "retry_after": 60}
    assert browser.post(SEND, json=payload).status_code == 400
    assert len(outbox) == 1
    number, code, purpose = outbox[0]
    assert number == PHONE and purpose == "login" and code not in sent.text
    return {**CONSENT, "code": code}


def test_signup_then_initialize_credentials_rotates_session_and_enables_both_logins(browser, outbox):
    assert browser.get(CONFIG).json()["data"] == {"enabled": True, "expires_in": 600, "retry_after": 60}
    inviter = User.objects.create(account="inviter", password_hash="!")
    PersonalInvitation.objects.create(user=inviter, code="P-TEST")
    payload = {**issue_code(browser, outbox), "referral_code": "P-TEST"}
    login = browser.post(PHONE_LOGIN, json=payload)
    assert login.status_code == 200 and login.json()["data"]["authenticated"]
    user = login.json()["data"]["user"]
    assert user["phone_masked"] == "138****0001" and user["needs_credentials"]
    assert browser.get("/api/auth/me").json()["data"]["user"] == user
    assert PHONE not in login.text and "access_token" not in login.text
    account = PhoneIdentity.objects.get(phone=PHONE).user
    assert account.id == user["id"] and account.last_login_ip == "192.0.2.10"
    assert account.password_hash.startswith("!") and account.role == "user"
    assert UserPointAccount.objects.get(user=account).balance == 0
    assert PersonalInvitation.objects.get(user=account).inviter_id == inviter.id
    csrf = {"x-csrf-token": browser.cookies["csrf_token"]}
    assert browser.post(PHONE_LOGIN, json=payload, headers=csrf).status_code == 400
    assert browser.post(SETUP, json=CREDENTIALS).status_code == 403
    assert browser.post(SETUP, json={**CREDENTIALS, "account": "ops"}, headers=csrf).status_code == 409
    assert browser.post(SETUP, json={**CREDENTIALS, "password": " " * 8}, headers=csrf).status_code == 422
    previous = AuthSession.objects.get()
    old_cookies = dict(browser.cookies)
    result = browser.post(SETUP, json=CREDENTIALS, headers=csrf)
    assert result.status_code == 200 and result.json()["data"]["authenticated"]
    updated = result.json()["data"]["user"]
    assert updated["id"] == account.id and updated["account"] == "abc" and not updated["needs_credentials"]
    previous.refresh_from_db()
    assert previous.revoked_at and AuthSession.objects.filter(revoked_at__isnull=True).count() == 1
    assert browser.get("/api/auth/me").json()["data"]["user"] == updated
    csrf = {"x-csrf-token": browser.cookies["csrf_token"]}
    assert browser.post(SETUP, json=CREDENTIALS, headers=csrf).status_code == 409
    browser.cookies.clear()
    browser.cookies.update(old_cookies)
    csrf = {"x-csrf-token": browser.cookies["csrf_token"]}
    assert browser.post(SETUP, json=CREDENTIALS, headers=csrf).status_code == 401
    for identifier in ("abc", PHONE):
        browser.cookies.clear()
        result = browser.post(LOGIN, json={**CREDENTIALS, "account": identifier})
        assert result.json()["data"]["user"] == updated


def test_only_login_purpose_is_served_and_sessions_are_required(browser, outbox, monkeypatch):
    assert browser.post(CHALLENGE, json={**REQUEST, "purpose": "register"}).status_code == 422
    assert browser.post(CHALLENGE, json={**REQUEST, "agreed_to_terms": False}).status_code == 422
    assert browser.post(CHALLENGE, json=REQUEST, headers={"origin": "https://foreign.test"}).status_code == 403
    assert browser.post(SEND, json={**REQUEST, "purpose": "register",
                                    "challenge_id": "a" * 32, "challenge_answer": "0"}).status_code == 422
    assert browser.post(SETUP, json=CREDENTIALS).status_code == 401
    monkeypatch.setattr(settings, "AUTH_SESSIONS_ENABLED", False)
    assert not browser.get(CONFIG).json()["data"]["enabled"]
    for path in (CHALLENGE, SEND, PHONE_LOGIN, SETUP):
        assert browser.post(path, json=REQUEST).status_code == 404
    assert not outbox and not User.objects.exists()


def test_first_login_never_claims_a_legacy_numeric_account(browser, outbox):
    owner = User.objects.create(account=PHONE, password_hash="!")
    UserProfile.objects.create(user=owner)
    assert browser.post(PHONE_LOGIN, json=issue_code(browser, outbox)).status_code == 409
    assert User.objects.count() == 1 and not PhoneIdentity.objects.exists()
    assert not AuthSession.objects.exists()


def test_verified_number_cannot_be_registered_and_stale_session_cannot_set_password(browser, outbox):
    assert browser.post(SIGNUP, json={**CREDENTIALS, "account": PHONE}).status_code == 409
    assert browser.post(PHONE_LOGIN, json=issue_code(browser, outbox)).status_code == 200
    assert browser.post(SIGNUP, json={**CREDENTIALS, "account": PHONE}).status_code == 409
    assert User.objects.count() == 1
    AuthSession.objects.update(created_at=timezone.now() - timedelta(minutes=16))
    csrf = {"x-csrf-token": browser.cookies["csrf_token"]}
    assert browser.post(SETUP, json=CREDENTIALS, headers=csrf).status_code == 403
    assert not PhoneIdentity.objects.get().credentials_initialized


def test_password_registration_and_existing_sms_sign_in_remain_independent(browser, outbox):
    signup = browser.post(SIGNUP, json=CREDENTIALS)
    assert signup.status_code == 200
    browser.cookies.clear()
    existing = User.objects.create(account="another_creator", password_hash="!")
    UserProfile.objects.create(user=existing, phone=PHONE)
    PhoneIdentity.objects.create(user=existing, phone=PHONE)
    signed_in = browser.post(PHONE_LOGIN, json=issue_code(browser, outbox))
    assert signed_in.json()["data"]["user"]["id"] == existing.id
    assert User.objects.count() == 2 and PhoneIdentity.objects.count() == 1
