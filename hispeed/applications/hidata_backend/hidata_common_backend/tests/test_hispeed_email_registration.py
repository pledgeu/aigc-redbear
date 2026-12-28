"""Exercise the HTTP contract with disposable Redis, SQLite and Django's in-memory mailer."""
from concurrent.futures import ThreadPoolExecutor
import re

from django.core import mail
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
import pytest
from redis.exceptions import ConnectionError

from applications.hidata_backend.hidata_common_backend.tests.test_hispeed_registration import (
    browser, environment, harness, login_headers, redis_server, site,  # noqa: F401
)
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import UserPointAccount, UserSubscription
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User, UserProfile
from applications.hidata_backend.hidata_common_backend.src.schema.auth_schema import EmailCodeRequest, EmailRegisterRequest
from applications.hidata_backend.hidata_common_backend.src.service import email_code_service as email_service
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException, request_validation_exception_handler,
)
from applications.hidata_backend.hidata_manage_backend.src.service.user_service import UserManageService


MAILBOX = "demo.user@example.com"
PROOF = {"email": MAILBOX, "agreed_to_terms": True}
PASSWORD = "offline-password"


@pytest.fixture
def inbox(site, harness, monkeypatch):
    service, _ = harness
    monkeypatch.setattr(email_service.redis_util, "_client", service.redis)
    monkeypatch.setenv("HISPEED_EMAIL_AUTH_ENABLED", "true")
    monkeypatch.setenv("HISPEED_EMAIL_CODE_HASH_SECRET", "isolated-test-secret-for-email-" * 2)
    monkeypatch.setenv("HISPEED_EMAIL_DAILY_LIMIT", "1000")
    monkeypatch.setattr(mail, "outbox", [], raising=False)
    for name, value in {
        "EMAIL_BACKEND": "django.core.mail.backends.locmem.EmailBackend",
        "EMAIL_HOST": "offline.example.test", "EMAIL_HOST_USER": "offline",
        "EMAIL_HOST_PASSWORD": "test", "DEFAULT_FROM_EMAIL": "HiSpeed <noreply@example.test>",
        "EMAIL_USE_SSL": True, "EMAIL_USE_TLS": False,
    }.items():
        monkeypatch.setattr(email_service.mail_settings, name, value)
    site.add_exception_handler(RequestValidationError, request_validation_exception_handler)
    return mail.outbox


def delivered_code(inbox):
    return re.search(r"\b[0-9]{6}\b", inbox[-1].body).group()


def test_email_signup_login_and_profile_isolation(site, inbox, environment, monkeypatch):
    # A legacy editable contact cannot reserve the corresponding login or receive its wallet.
    UserProfile.objects.create(user=environment.user, email=MAILBOX)
    monkeypatch.setenv("SMS_AUTH_ENABLED", "true")
    with browser(site) as client:
        config = client.get("/api/auth/sms/config").json()["data"]
        assert config["email_registration"] and not config["account_registration"]
        response = client.post("/api/auth/email/code", json=dict(PROOF, email=f"  {MAILBOX.upper()} "))
        assert response.status_code == 200 and response.json()["data"] == {"retry_after": 60, "expires_in": 600}
        assert len(inbox) == 1 and inbox[0].to == [MAILBOX]
        code = delivered_code(inbox)
        assert code not in response.text and MAILBOX not in response.text
        proof = dict(PROOF, code=code, password=PASSWORD)
        assert client.post("/api/auth/register", json=dict(proof, email="other@example.test")).status_code == 400
        response = client.post("/api/auth/register", json=proof)
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["authenticated"] and data["user"]["account"] == MAILBOX and data["user"]["role"] == "user"
        user_id = data["user"]["id"]
        assert user_id != environment.user.id and PASSWORD not in response.text
        assert UserPointAccount.objects.get(user_id=user_id).balance == 0
        assert UserSubscription.objects.get(user_id=user_id).plan.code == "free"
        assert client.get("/admin").status_code == 403
        [app] = client.get("/api/developers/applications").json()["items"]
        path = f"/api/developers/applications/{app['id']}/keys"
        assert client.post(path, headers=login_headers(client), json={"name": "testing"}).status_code == 201
        assert client.post("/api/auth/register", json=proof).status_code == 400
        assert client.get("/api/auth/me").json()["data"]["profile"]["email"] == MAILBOX
        new_email = "another@example.test"
        assert client.patch("/api/auth/profile", json={"email": new_email}, headers=login_headers(client)).status_code == 200
        assert client.post("/api/auth/logout", headers=login_headers(client)).status_code == 200
        assert client.post("/api/auth/login", json={"account": new_email, "password": PASSWORD}).status_code == 401
        # Disabling new email registrations must not lock out existing customers.
        monkeypatch.setenv("HISPEED_EMAIL_AUTH_ENABLED", "false")
        login = client.post("/api/auth/login", json={"account": f" {MAILBOX.upper()} ", "password": PASSWORD})
        assert login.json()["data"]["user"]["id"] == user_id


def test_feature_off_and_unverified_paths_do_not_reserve_a_mailbox(site, monkeypatch):
    monkeypatch.setenv("HISPEED_EMAIL_AUTH_ENABLED", "false")
    with browser(site) as client:
        assert client.get("/api/auth/sms/config").json()["data"]["email_registration"] is False
        assert client.post("/api/auth/email/code", json=PROOF).status_code == 503
        assert client.post("/api/auth/register", json={"account": MAILBOX, "password": PASSWORD}).status_code == 422
        with pytest.raises(BusinessException, match="邮箱验证码"):
            UserManageService.invite_user(
                account=MAILBOX, temporary_password=PASSWORD, username=None,
                email=None, role="user", initial_points=0, admin=None,
            )
        assert not User.objects.filter(account=MAILBOX).exists()


def test_missing_secrets_cannot_downgrade_verification(site, inbox, monkeypatch):
    monkeypatch.setenv("HISPEED_EMAIL_CODE_HASH_SECRET", "short")
    with browser(site) as client:
        config = client.get("/api/auth/sms/config").json()["data"]
        assert not config["email_registration"] and not config["account_registration"]
        assert client.post("/api/auth/email/code", json=PROOF).status_code == 503
        assert client.post("/api/auth/register", json=dict(PROOF, code="123456", password=PASSWORD)).status_code == 503
        assert client.post("/api/auth/register", json={"account": "tester", "password": PASSWORD}).status_code == 403
        assert not inbox


@pytest.mark.parametrize("email", [
    "invalid", "abc@localhost", "abc@127.0.0.1", "abc@[127.0.0.1]", "a..b@example.test",
    "abc@example.test\r\nBcc: other@example.test", "test@example.test,other@example.test",
    "a" * 65 + "@example.test", "a" * 64 + "@" + "b" * 32 + ".com",
])
def test_invalid_email_rejected(email):
    with pytest.raises(ValidationError):
        EmailCodeRequest(email=email, agreed_to_terms=True)


def test_malformed_signups_do_not_echo_codes_or_passwords(site, inbox):
    with browser(site) as client:
        proof = dict(PROOF, password=PASSWORD, code="001122")
        assert "001122" not in repr(EmailRegisterRequest(**proof))
        for invalid in ({"code": "01234"}, {"agreed_to_terms": False}, {"agreed_to_terms": 1},
                        {"account": "other"}, {"role": "admin"}):
            response = client.post("/api/auth/register", json={**proof, **invalid})
            assert response.status_code == 422
            assert "001122" not in response.text and PASSWORD not in response.text
        assert not inbox


def test_proof_cannot_overwrite_an_existing_mixed_case_account(site, inbox):
    owner = User.objects.create(account=MAILBOX.upper(), password_hash="!locked")
    with browser(site) as client:
        assert client.post("/api/auth/email/code", json=PROOF).status_code == 200
        proof = dict(PROOF, code=delivered_code(inbox), password=PASSWORD)
        assert client.post("/api/auth/register", json=proof).status_code == 409
        owner.refresh_from_db()
        assert owner.password_hash == "!locked" and User.objects.filter(account__iexact=MAILBOX).count() == 1


def test_hashed_redis_challenge_and_single_concurrent_use(site, inbox, harness):
    service = email_service.EmailCodeService()
    service.send(MAILBOX, "192.0.2.1")
    code = delivered_code(inbox)
    db = harness[0].redis
    [key] = db.keys("*:email:register:v1:code:*")
    assert MAILBOX not in str(db.keys("*"))
    assert 0 < db.ttl(key) <= 600
    assert set(db.hgetall(key)) == {"digest", "attempts"}
    assert re.fullmatch("[a-f0-9]{64}", db.hget(key, "digest"))

    def verify(_):
        try:
            service.consume(MAILBOX, code, "192.0.2.1")
            return True
        except BusinessException:
            return False

    with ThreadPoolExecutor(max_workers=5) as threads:
        assert sum(threads.map(verify, range(5))) == 1
    assert not db.exists(key)


def test_send_quota_cooldown_and_five_failed_attempts(site, inbox, monkeypatch):
    monkeypatch.setenv("HISPEED_EMAIL_DAILY_LIMIT", "2")
    with browser(site) as client:
        assert client.post("/api/auth/email/code", json=PROOF).status_code == 200
        assert client.post("/api/auth/email/code", json=dict(PROOF, email=MAILBOX.upper())).status_code == 429
        code = delivered_code(inbox)
        wrong = "000000" if code != "000000" else "111111"
        for attempt in [wrong] * 5 + [code]:
            proof = dict(PROOF, code=attempt, password=PASSWORD)
            assert client.post("/api/auth/register", json=proof).status_code == 400
        assert client.post("/api/auth/email/code", json=dict(PROOF, email="second@example.test")).status_code == 200
        assert client.post("/api/auth/email/code", json=dict(PROOF, email="third@example.test")).status_code == 429
        assert len(inbox) == 2 and not User.objects.filter(account=MAILBOX).exists()


def test_fail_closed_on_redis_and_smtp_outages(site, inbox, harness, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("sensitive smtp server response with code 123456")

    with browser(site) as client:
        db = harness[0].redis
        with monkeypatch.context() as patch:
            patch.setattr(db, "eval", lambda *args: (_ for _ in ()).throw(ConnectionError("offline")))
            assert client.post("/api/auth/email/code", json=PROOF).status_code == 503
        monkeypatch.setattr(email_service, "send_mail", fail)
        response = client.post("/api/auth/email/code", json=PROOF)
        assert response.status_code == 503 and "sensitive" not in response.text and "123456" not in response.text
        assert client.post("/api/auth/email/code", json=PROOF).status_code == 429
        assert not db.keys("*:email:register:v1:code:*") and not inbox
