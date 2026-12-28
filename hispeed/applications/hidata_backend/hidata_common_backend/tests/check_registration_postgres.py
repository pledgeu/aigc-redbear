"""Check standalone bootstrap and verified signup with isolated PostgreSQL + Redis.

Put initdb, pg_ctl and redis-server on PATH, then from hispeed/ run
.venv/bin/python -m applications.hidata_backend.hidata_common_backend.tests.check_registration_postgres
Both message sinks stay in memory. No real delivery, payment or generation is attempted.
"""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import secrets
import subprocess
from tempfile import TemporaryDirectory
from time import sleep
from unittest.mock import patch

from fastapi.testclient import TestClient
from redis import Redis
from redis.exceptions import ConnectionError


ORIGIN = "https://hispeed.example.test"


def verify(root, redis, admin_check):
    from scripts import bootstrap
    from scripts.test import env

    os.environ.clear()
    os.environ.update(
        env, APP_ENV="production", DATABASE_HOST=str(root), DATABASE_PORT="55493",
        DATABASE_NAME="postgres", DATABASE_USER="signup_test", COOKIE_SECURE="true", COOKIE_DOMAIN="",
        JWT_LEGACY_CLAIMS_ALLOWED="false", JWT_ISSUER="test-issuer", AUTH_SESSIONS_ENABLED="true",
        HISPEED_CONSOLE_ACCOUNTS="*", HISPEED_COOKIE_PREFIX="hispeed_", ADMIN_ALLOWED_ACCOUNTS="test_admin",
        HISPEED_STORAGE="oss", HISPEED_OSS_PREFIX="hispeed", ALIYUN_OSS_DOMAIN="https://files.example.test/hispeed",
        HISPEED_INITIAL_POINTS="0", HISPEED_LOCAL_STORAGE_DIR="",
        HISPEED_ADMIN_ACCOUNT="test_admin", HISPEED_ADMIN_PASSWORD=secrets.token_urlsafe(32),
        ADMIN_MOCK_ENABLED="false", INTEGRATION_MOCK_ENABLED="false", INTERNAL_MEDIA_MOCK_ENABLED="false",
        SMS_AUTH_ENABLED="true", TENCENT_SMS_SECRET_ID="offline", TENCENT_SMS_SECRET_KEY="offline",
        TENCENT_SMS_SDK_APP_ID="offline", TENCENT_SMS_SIGN_NAME="offline",
        TENCENT_SMS_LOGIN_TEMPLATE_ID="offline", TENCENT_SMS_REGISTER_TEMPLATE_ID="offline",
        HISPEED_EMAIL_AUTH_ENABLED="true", HISPEED_EMAIL_CODE_HASH_SECRET=secrets.token_urlsafe(40),
        EMAIL_HOST="mail.example.test", EMAIL_HOST_USER="test", EMAIL_HOST_PASSWORD="offline",
        EMAIL_USE_TLS="true", EMAIL_USE_SSL="false", DEFAULT_FROM_EMAIL="noreply@example.test",
        AUTH_PUBLIC_BASE_URL=ORIGIN, CORS_ALLOWED_ORIGINS=ORIGIN, PAYMENT_PUBLIC_BASE_URL=ORIGIN,
        PAYMENT_MOCK_ENABLED="false", PAYMENT_SANDBOX_ENABLED="false", WECHAT_PAY_ENABLED="false",
        ALIPAY_ENABLED="true", ALIPAY_APP_ID="offline", ALIPAY_PRIVATE_KEY="offline", ALIPAY_PUBLIC_KEY="offline",
        ALIPAY_GATEWAY_URL="https://offline.example.test", ALIPAY_RETURN_URL=ORIGIN + "/payment/result",
        ALIPAY_NOTIFY_URL=ORIGIN + "/api/orders/payments/notify/alipay",
    )
    from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
    setup_django()
    from django.db import connection
    if connection.settings_dict["HOST"] != str(root):
        raise RuntimeError("Expected the private Unix socket")
    with connection.cursor() as cursor:
        cursor.execute("SHOW data_directory")
        if Path(cursor.fetchone()[0]).resolve() != (root / "pg").resolve():
            raise RuntimeError("Expected a disposable cluster")

    # Only the model definitions are needed. Do not import any private catalog.
    (root / "applications").symlink_to(Path(bootstrap.__file__).resolve().parents[1] / "applications")
    with patch.object(bootstrap, "__file__", str(root / "scripts/bootstrap.py")):
        bootstrap.initialize()
        bootstrap.initialize()

    import backend
    from django.conf import settings
    from django.core import mail
    from applications.hidata_backend.hidata_common_backend.src.controller import auth_controller
    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import UserPointAccount, UserSubscription
    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenApplication
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
    from applications.hidata_backend.hidata_common_backend.src.service.sms_code_service import SmsCodeService
    from applications.hidata_backend.hidata_manage_backend.src.main import app as admin_app

    sent = []
    service = SmsCodeService(redis=redis, sender=lambda phone, code, purpose, config: sent.append(code))
    with (
        patch.object(backend.redis_util, "_client", redis),
        patch.object(auth_controller, "SmsCodeService", return_value=service),
        patch.object(settings, "EMAIL_BACKEND", "django.core.mail.backends.locmem.EmailBackend"),
        TestClient(backend.app, base_url=ORIGIN) as customer,
        TestClient(admin_app, base_url=ORIGIN) as management,
    ):
        for name in ("access_token", "refresh_token", "csrf_token"):
            customer.cookies.set(name, "parent-cookie", domain=".example.test")
        assert customer.get("/api/auth/me").status_code == 401
        config = customer.get("/api/auth/sms/config").json()["data"]
        assert config["enabled"] and config["email_registration"] and not config["account_registration"]
        email = "Client+Test@Example.Test"
        proof = {"email": email, "agreed_to_terms": True}
        assert customer.post("/api/auth/email/code", json=proof).status_code == 200
        [message] = mail.outbox
        assert message.to == [email.lower()]
        code = re.search(r"\b[0-9]{6}\b", message.body).group()
        password = secrets.token_urlsafe(24)

        def signup_mailbox(address):
            client = TestClient(backend.app, base_url=ORIGIN)
            try:
                payload = dict(proof, email=address, code=code, password=password)
                return client.post("/api/auth/register", json=payload).status_code
            finally:
                client.close()

        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(signup_mailbox, (email, email.lower(), email.upper())))
        assert sorted(results) == [200, 400, 400]
        member = User.objects.get(account__iexact=email)
        assert member.account == email.lower() and member.role == "user"
        assert UserPointAccount.objects.get(user=member).balance == 0
        assert OpenApplication.objects.filter(owner=member).count() == 1
        assert customer.post("/api/auth/login", json={"account": email, "password": password}).status_code == 200
        assert customer.post("/api/auth/logout", headers={"X-CSRF-Token": customer.cookies["hispeed_csrf_token"]}).status_code == 200
        credentials = {"account": "test_member", "password": secrets.token_urlsafe(24)}
        assert customer.post("/api/auth/register", json=credentials).status_code == 403
        body = {"phone": "13800000001", "purpose": "register", "agreed_to_terms": True}
        challenge = customer.post("/api/auth/sms/challenge", json=body).json()["data"]
        n, m = challenge["left"], challenge["right"]
        answer = n + m if challenge["operator"] == "+" else n - m
        proof = dict(body, challenge_id=challenge["challenge_id"], challenge_answer=str(answer))
        assert customer.post("/api/auth/sms/code", json=proof).status_code == 200 and len(sent) == 1
        signup = dict(credentials, code=sent[0], phone=body["phone"], agreed_to_terms=True)
        result = customer.post("/api/auth/register", json=signup)
        assert result.status_code == 200
        user_id = result.json()["data"]["user"]["id"]
        assert UserPointAccount.objects.get(user_id=user_id).balance == 0
        assert UserSubscription.objects.get(user_id=user_id).plan.code == "free"
        management.cookies.update(customer.cookies)
        assert management.get("/api/admin/auth/me").status_code == 403
        [app] = customer.get("/api/developers/applications").json()["items"]
        keys = f"/api/developers/applications/{app['id']}/keys"
        assert customer.post(keys, json={"name": "client"}, headers={"X-CSRF-Token": "parent-cookie"}).status_code == 403
        assert customer.post("/api/auth/refresh", headers={"X-CSRF-Token": customer.cookies["hispeed_csrf_token"]}).status_code == 200
        csrf = {"X-CSRF-Token": customer.cookies["hispeed_csrf_token"]}
        result = customer.post(keys, json={"name": "client"}, headers=csrf)
        assert result.status_code == 201
        key = result.json()
        bearer = {"Authorization": "Bearer " + key["secret"]}
        assert customer.get("/api/open/v1/models", headers=bearer).status_code == 200
        assert customer.post(f"{keys}/{key['id']}/revoke", headers=csrf).status_code == 200
        assert customer.get("/api/open/v1/models", headers=bearer).status_code == 401
        assert customer.post("/api/auth/logout", headers=csrf).status_code == 200
        assert customer.cookies["access_token"] == "parent-cookie"
        assert customer.post("/api/auth/login", json=credentials).status_code == 200
        assert customer.get("/api/developers/applications").json()["items"] == [app]
        admin = {"account": "test_admin", "password": os.environ["HISPEED_ADMIN_PASSWORD"]}
        assert customer.post("/api/auth/login", json=admin).status_code == 200
        management.cookies.update(customer.cookies)
        assert management.get("/api/admin/auth/me").status_code == 200
        assert management.get("/api/admin/open-platform/operations").status_code == 200
        admin_check(management, admin_app)
    connection.close()
    print("PASS bootstrap, concurrent email signup, SMS signup, wallet, cookie isolation, Key authentication, revocation and admin boundaries")


def check_admin_retries(management, admin_app):
    from threading import Barrier

    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction, UserPointAccount
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import OperationLog

    csrf = {"X-CSRF-Token": management.cookies["hispeed_csrf_token"]}
    account = "invited_" + "x" * 92
    invite = {"account": account, "temporary_password": secrets.token_urlsafe(24)}

    def concurrent(path, body, headers, count):
        barrier = Barrier(count, timeout=10)

        def send(_):
            with TestClient(admin_app, base_url=ORIGIN) as client:
                client.cookies.update(management.cookies)
                barrier.wait()
                return client.post(path, json=body, headers={**csrf, **headers})

        with ThreadPoolExecutor(max_workers=count) as pool:
            return list(pool.map(send, range(count)))

    invites = concurrent("/api/admin/users/invite", invite, {}, 3)
    assert sorted(response.status_code for response in invites) == [200, 409, 409]
    wallet = UserPointAccount.objects.get(user__account=account)
    assert wallet.balance == 0
    path = "/api/admin/billing/point-transactions/adjust"
    headers = {"Idempotency-Key": "repeated-grant"}
    change = {"account": account, "change_amount": 75, "reason": "测试"}
    receipts = concurrent(path, change, headers, 6)
    assert all(response.status_code == 200 for response in receipts)
    assert len({response.json()["data"]["transaction_no"] for response in receipts}) == 1
    assert sum(bool(response.json()["data"].get("replayed")) for response in receipts) == 5
    assert management.post(path, headers={**csrf, **headers}, json=dict(change, change_amount=1)).status_code == 409
    wallet.refresh_from_db()
    assert wallet.balance == 75 and PointTransaction.objects.filter(user_id=wallet.user_id).count() == 1
    assert OperationLog.objects.filter(action="points.adjust").count() == 1
    print("PASS 3 concurrent invitations, 6 simultaneous adjustments, one wallet, one ledger entry and one audit")


def run(admin_check=check_admin_retries):
    if not __debug__:
        raise RuntimeError("Assertions must be enabled")
    for key in list(os.environ):
        if key.startswith("PG"):
            del os.environ[key]
    with TemporaryDirectory(prefix="hs-signup-", dir="/tmp") as folder:
        root = Path(folder)
        subprocess.run(["initdb", "-D", root / "pg", "-U", "signup_test", "-A", "trust",
                        "--no-locale", "-E", "UTF8"], stdout=subprocess.DEVNULL, check=True)
        ctl = ["pg_ctl", "-D", root / "pg", "-w", "-s"]
        subprocess.run([*ctl, "-l", root / "pg.log", "-o",
                        f"-k {root} -p 55493 -c listen_addresses='' -c unix_socket_permissions=0700",
                        "start"], check=True)
        try:
            sock = str(root / "redis.sock")
            server = subprocess.Popen(["redis-server", "--port", "0", "--unixsocket", sock,
                                       "--save", "", "--appendonly", "no", "--dir", root],
                                      stdout=subprocess.DEVNULL)
            try:
                with Redis(unix_socket_path=sock, decode_responses=True) as client:
                    for _ in range(50):
                        try:
                            if client.ping():
                                break
                        except ConnectionError:
                            sleep(0.05)
                    else:
                        raise RuntimeError("Redis did not start")
                    verify(root, client, admin_check)
            finally:
                server.terminate()
                server.wait(timeout=5)
        finally:
            subprocess.run([*ctl, "-m", "fast", "stop"], check=True)


if __name__ == "__main__":
    run()
