"""Standalone checkout with a disposable PostgreSQL cluster, Redis and synthetic RSA keys.

Run from hispeed with .venv/bin/python applications/hidata_backend/hidata_common_backend/tests/verify_hispeed_checkout.py.
No real payment provider, catalog or merchant account is used.
"""
import base64
from datetime import timedelta
import json
import os
from pathlib import Path
import runpy
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi.testclient import TestClient
import httpx
from redis import Redis
from redis.exceptions import ConnectionError as RedisConnectionError


ROOT = Path(__file__).resolve().parents[4]
ORIGIN = "https://hispeed.example.test"
NOTIFY = "/api/orders/payments/notify/"
ADMIN = "checkout_admin"
ACCOUNT = "checkout_customer"


def check(scratch, port):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    public = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode()
    os.environ.update(
        APP_ENV="production", COOKIE_SECURE="true", HISPEED_COOKIE_PREFIX="hispeed_",
        AUTH_SESSIONS_ENABLED="true", JWT_LEGACY_CLAIMS_ALLOWED="false",
        HISPEED_ADMIN_ACCOUNT=ADMIN, ADMIN_ALLOWED_ACCOUNTS=ADMIN, HISPEED_CONSOLE_ACCOUNTS="*",
        HISPEED_ADMIN_PASSWORD=secrets.token_urlsafe(24), HISPEED_INITIAL_POINTS="0",
        DATABASE_USER="checkout", DATABASE_NAME="postgres", DATABASE_HOST=str(scratch), DATABASE_PORT="55442",
        REDIS_HOST="127.0.0.1", REDIS_PORT=str(port), REDIS_PASSWORD="", REDIS_USERNAME="",
        PAYMENT_PUBLIC_BASE_URL=ORIGIN, AUTH_PUBLIC_BASE_URL=ORIGIN, CORS_ALLOWED_ORIGINS=ORIGIN,
        ALIPAY_ENABLED="true", ALIPAY_APP_ID="fixture", ALIPAY_PRIVATE_KEY=private, ALIPAY_PUBLIC_KEY=public,
        ALIPAY_NOTIFY_URL=ORIGIN+NOTIFY+"alipay", ALIPAY_RETURN_URL=ORIGIN+"/payment/result",
        WECHAT_PAY_ENABLED="true", WECHAT_PAY_APP_ID="app", WECHAT_PAY_MCH_ID="merchant",
        WECHAT_PAY_MCH_SERIAL_NO="serial", WECHAT_PAY_MCH_PRIVATE_KEY=private,
        WECHAT_PAY_PLATFORM_PUBLIC_KEY=public, WECHAT_PAY_PLATFORM_PUBLIC_KEY_ID="platform",
        WECHAT_PAY_API_V3_KEY=secrets.token_hex(16), WECHAT_PAY_NOTIFY_URL=ORIGIN+NOTIFY+"wechat_pay",
        ALIPAY_GATEWAY_URL="https://alipay.example.test/", WECHAT_PAY_GATEWAY_URL="https://wechat.example.test/",
        SMS_AUTH_ENABLED="false", ADMIN_MOCK_ENABLED="false", PAYMENT_MOCK_ENABLED="false",
        PAYMENT_SANDBOX_ENABLED="false", INTERNAL_MEDIA_MOCK_ENABLED="false", INTEGRATION_MOCK_ENABLED="false",
    )
    from scripts import bootstrap
    # Only expose the model definitions to bootstrap, even in a private source checkout.
    (scratch / "applications").symlink_to(ROOT / "applications", target_is_directory=True)
    with patch.object(bootstrap, "__file__", str(scratch / "scripts/bootstrap.py")):
        bootstrap.initialize()
        bootstrap.initialize()

    from backend import app
    from applications.hidata_backend.hidata_manage_backend.src.main import app as admin_app
    from applications.hidata_backend.hidata_common_backend.src.provider.payment.alipay_payment import AlipayPaymentProvider
    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
        Order, Payment, PointTransaction, ReferralCoupon,
    )
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
    from applications.hidata_backend.hidata_common_backend.src.schema.payment_schema import PaymentProviderQueryResponseSchema
    from applications.hidata_backend.hidata_common_backend.src.service.payment_service import PaymentService
    from django.utils import timezone

    def sign(text):
        return base64.b64encode(key.sign(text.encode(), padding.PKCS1v15(), hashes.SHA256())).decode()

    def wechat_headers(body):
        stamp = str(int(time.time()))
        nonce = secrets.token_hex(6)
        return {
            "Wechatpay-Timestamp": stamp, "Wechatpay-Nonce": nonce, "Wechatpay-Serial": "platform",
            "Wechatpay-Signature": sign(f"{stamp}\n{nonce}\n{body}\n"),
        }

    def fake_gateway(url, **kwargs):
        assert url == "https://wechat.example.test/v3/pay/transactions/native"
        body = json.loads(kwargs["content"])
        assert body["notify_url"] == ORIGIN + NOTIFY + "wechat_pay"
        assert body["amount"] == {"total": 100, "currency": "CNY"}
        reply = json.dumps({"code_url": "weixin://test"})
        return httpx.Response(200, text=reply, headers=wechat_headers(reply))

    def client(api):
        return TestClient(api, base_url=ORIGIN, client=("127.0.0.1", 50000))

    def post(browser, path, data, **headers):
        headers["X-CSRF-Token"] = browser.cookies.get("hispeed_csrf_token", "")
        response = browser.post(path, json=data, headers=headers)
        assert response.status_code in {200, 201}, (path, response.status_code, response.text[:120])
        return response.json()

    with client(app) as customer, client(admin_app) as admin, patch("httpx.post", side_effect=fake_gateway):
        staff = client(app)
        provider = client(app)
        post(staff, "/api/auth/login", {"account": ADMIN, "password": os.environ["HISPEED_ADMIN_PASSWORD"]})
        post(customer, "/api/auth/register", {"account": ACCOUNT, "password": secrets.token_urlsafe(18)})
        assert customer.cookies.get("hispeed_access_token") and customer.cookies.get("hispeed_csrf_token")
        admin.cookies.update(customer.cookies)
        assert admin.get("/api/admin/auth/me").status_code == 403
        admin.cookies.update(staff.cookies)
        assert admin.get("/api/admin/auth/me").json()["data"]["account"] == ADMIN
        for path in ("billing/orders", "billing/point-transactions", "billing/plans", "open-platform/operations",
                     "open-platform/models", "open-platform/eligible-models", "open-platform/connections",
                     "open-platform/media-connections", "pricing", "dashboard/summary", "users",
                     "users/consumption?start_date=2026-01-01&end_date=2026-01-02"):
            result = admin.get("/api/admin/" + path)
            assert result.status_code == 200, (path, result.status_code, result.text[:120])
        assert customer.get("/api/billing/points/overview").json()["balance"] == 0
        assert customer.get("/api/orders").json()["total"] == 0
        assert customer.get("/api/referral/personal/coupons").json()["data"]["items"] == []
        assert customer.get("/api/orders/payments/channels").json()["items"] == ["alipay", "wechat_pay"]
        print("PASS secure customer session, admin role isolation, empty wallet and checkout routes")
        balance = 0
        for channel, package, points in [("alipay", "standard", 100), ("wechat_pay", "bonus", 120)]:
            payload = {"order_type": "point_recharge", "recharge_amount": "1.00", "recharge_package": package}
            headers = {"Idempotency-Key": f"standalone-{channel}"}
            order = post(customer, "/api/orders", payload, **headers)
            assert customer.get("/api/orders?status=pending").json()["total"] == 1
            detail = customer.get(f"/api/orders/{order['order_no']}")
            assert detail.status_code == 200 and detail.json()["order_no"] == order["order_no"]
            assert order["grant_points"] == points
            assert order["order_no"].startswith("ODHS") and len(order["order_no"]) == 34
            assert post(customer, "/api/orders", payload, **headers)["order_no"] == order["order_no"]
            path = f"/api/orders/{order['order_no']}"
            payment = post(customer, path + "/payments", {"channel": channel})
            assert post(customer, path + "/payments", {"channel": channel}) == payment
            other = "wechat_pay" if channel == "alipay" else "alipay"
            csrf = {"X-CSRF-Token": customer.cookies["hispeed_csrf_token"]}
            switched = customer.post(path + "/payments", json={"channel": other}, headers=csrf)
            cancelled = customer.post(path + "/cancel", headers=csrf)
            assert (switched.status_code, cancelled.status_code) == (409, 409), (
                switched.status_code, cancelled.status_code
            )
            assert len(customer.get(path).json()["payments"]) == 1
            number = payment["payment"]["payment_no"]
            assert number.startswith("PYHS") and len(number) == 32
            status = f"/api/orders/payments/{number}/status"
            assert customer.get(status).json()["settlement_status"] == "awaiting_payment"
            assert staff.get(status).status_code == 404
            notify = NOTIFY + channel
            if channel == "alipay":
                params = payment["client_payload"]["params"]
                assert params["notify_url"] == ORIGIN + notify and params["return_url"] == ORIGIN + "/payment/result"
                data = {"app_id": "fixture", "out_trade_no": number, "trade_no": "offline-alipay",
                        "total_amount": "1.00", "trade_status": "TRADE_SUCCESS", "sign_type": "RSA2"}
                data["sign"] = sign(AlipayPaymentProvider._canonicalize(data))
                request = {"data": data}
            else:
                assert payment["client_payload"]["code_url"] == "weixin://test"
                resource = {"appid": "app", "mchid": "merchant", "out_trade_no": number,
                            "transaction_id": "offline-wechat", "trade_state": "SUCCESS", "amount": {"total": 100}}
                nonce = secrets.token_hex(6)
                encrypted = AESGCM(os.environ["WECHAT_PAY_API_V3_KEY"].encode()).encrypt(
                    nonce.encode(), json.dumps(resource).encode(), b"transaction"
                )
                body = json.dumps({"resource": {"algorithm": "AEAD_AES_256_GCM", "nonce": nonce,
                                   "associated_data": "transaction", "ciphertext": base64.b64encode(encrypted).decode()}})
                request = {"content": body, "headers": wechat_headers(body)}
            assert provider.post(notify, content=b"").status_code == 400
            assert customer.get(status).json()["balance"] == balance
            for _ in range(2):
                assert provider.post(notify, **request).status_code == 200
            balance += points
            settled = customer.get(status).json()
            assert settled["balance"] == balance and settled["credited_points"] == points
            assert settled["settlement_status"] == "credited"
            print("PASS", channel, "idempotent order, signed notification, replay and wallet")
        history = admin.get("/api/admin/billing/orders").json()["data"]["items"]
        assert len(history) == 2 and all(o["settlement_status"] == "credited" for o in history)
        for row in history:
            payment = row["payments"][0]
            for keyword in (ACCOUNT, row["order_no"], payment["payment_no"], payment["third_party_trade_no"]):
                page = admin.get("/api/admin/billing/orders", params={
                    "keyword": keyword, "channel": payment["channel"]
                }).json()["data"]
                assert page["total"] == 1 and page["items"][0]["order_no"] == row["order_no"]
        post(admin, "/api/admin/billing/point-transactions/adjust",
             {"account": ACCOUNT, "change_amount": 5, "reason": "offline verification"})
        assert customer.get("/api/billing/points/overview").json()["balance"] == 225
        assert customer.get("/api/billing/point-transactions").json()["total"] == 3
        print("PASS admin history, adjustment and customer ledger agree")

        user = User.objects.get(account=ACCOUNT)
        batches = customer.get("/api/billing/points/batches").json()
        assert batches["totals"]["other"] == 220 and batches["totals"]["membership"] == 0
        assert [row["label"] for row in batches["items"]] == ["充值积分", "充值积分"]
        print("PASS both recharge packages labeled separately from membership credits")

        coupon = ReferralCoupon.objects.create(
            owner=user, signup=user, discount=5, minimum=50, expires_at=timezone.now() + timedelta(days=1)
        )
        discounted = {"order_type": "point_recharge", "recharge_amount": "50.00", "coupon_id": coupon.pk}

        def checkout_order(key):
            row = post(customer, "/api/orders", discounted, **{"Idempotency-Key": key})
            assert row["amount"] == "45.00" and row["grant_points"] == 5000
            return Order.objects.get(order_no=row["order_no"])

        def check_coupon(state):
            url = "/api/referral/personal/coupons"
            available = customer.get(url).json()["data"]["items"]
            rows = customer.get(url + "?status=all").json()["data"]["items"]
            assert [row["id"] for row in available] == ([coupon.pk] if state == "available" else [])
            assert [(row["id"], row["status"]) for row in rows] == [(coupon.pk, state)], rows

        check_coupon("available")
        held = checkout_order("coupon-unpaid")
        check_coupon("used")
        past = timezone.now() - timedelta(seconds=1)
        Order.objects.filter(pk=held.pk).update(expired_at=past)
        check_coupon("available")
        held = checkout_order("coupon-checkout")
        path = f"/api/orders/{held.order_no}"
        attempt = post(customer, path + "/payments", {"channel": "alipay"})
        number = attempt["payment"]["payment_no"]
        Order.objects.filter(pk=held.pk).update(expired_at=past)
        assert customer.get(f"/api/orders/payments/{number}/status").json()["order_status"] == "expired"
        held.refresh_from_db()
        assert held.status == "pending"  # Status polling must remain read-only.
        assert customer.get(path).json()["status"] == "expired"
        check_coupon("used")
        PaymentService._record_gateway_query_result(number, PaymentProviderQueryResponseSchema(
            channel="alipay", payment_no=number, status="closed"
        ))
        check_coupon("available")
        # A request issued before closure can complete after the newer query.
        PaymentService._record_gateway_query_result(number, PaymentProviderQueryResponseSchema(
            channel="alipay", payment_no=number, status="pending"
        ))
        check_coupon("available")
        held = checkout_order("coupon-release")
        path = f"/api/orders/{held.order_no}"
        assert post(customer, path + "/cancel", {})["status"] == "cancelled"
        check_coupon("available")
        Order.objects.filter(pk=held.pk).update(status="refunded")
        ReferralCoupon.objects.filter(pk=coupon.pk).update(expires_at=past)
        check_coupon("expired")
        print("PASS expiry, gateway holds, coupon reuse, cancellation and refunded coupon expiry")

        # A future renewal records a scheduled zero grant at payment time.
        # The first installment is a distinct ledger row once its period begins.
        renewal = Order.objects.create(
            user=user, order_no="ODRENEWAL001", status="paid", order_type="plan_purchase",
            amount="1.00", subject="renewal", grant_points=100,
            metadata={"benefit_schedule": {
                "starts_at": past.isoformat(), "months": 1, "monthly_points": 100, "issued": [], "total_points": 100,
            }},
        )
        payment = Payment.objects.create(
            user=user, order=renewal, payment_no="PYRENEWAL001", channel="alipay", amount="1.00",
            status="success", third_party_trade_no="offline-renewal", paid_at=past - timedelta(days=1),
        )
        PointTransaction.objects.create(
            user=user, transaction_no="PTRENEWAL001", transaction_type="order_grant", related_type="order",
            related_id=renewal.pk, change_amount=0, balance_after=225,
            metadata={"payment_no": payment.payment_no, "scheduled": True},
        )
        status = f"/api/orders/payments/{payment.payment_no}/status"
        for _ in range(2):
            result = customer.get(status).json()
            assert result["settlement_status"] == "credited" and result["credited_points"] == 100
            assert result["balance"] == 325
        batches = customer.get("/api/billing/points/batches").json()
        assert batches["totals"]["other"] == 220 and batches["totals"]["membership"] == 100
        first = PointTransaction.objects.get(user=user, related_id=renewal.pk, transaction_type="membership_01")
        first.metadata = {**first.metadata, "payment_no": "PYOTHER"}
        first.save(update_fields=["metadata"])
        assert customer.get(status).json()["settlement_status"] == "pending_credit"
        print("PASS scheduled first installment credited once, excluding evidence from another payment")


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    offline = runpy.run_path(str(ROOT / "scripts/test.py"))["env"]
    bindir = Path(subprocess.check_output(["pg_config", "--bindir"], text=True).strip())
    with tempfile.TemporaryDirectory(prefix="hs-checkout-", dir="/tmp") as directory:
        scratch = Path(directory)
        data = scratch / "data"
        ctl = [bindir / "pg_ctl", "-D", data, "-w"]
        subprocess.run([bindir / "initdb", "-D", data, "-U", "checkout", "-A", "trust", "--no-locale", "-E", "UTF8"],
                       check=True, stdout=subprocess.DEVNULL)
        with socket.socket() as available:
            available.bind(("127.0.0.1", 0))
            port = available.getsockname()[1]
        redis = subprocess.Popen(["redis-server", "--bind", "127.0.0.1", "--port", str(port),
                                  "--dir", directory, "--save", ""], stdout=subprocess.DEVNULL)
        try:
            for _ in range(100):
                if redis.poll() is not None:
                    raise RuntimeError("Could not start private Redis")
                try:
                    if Redis(host="127.0.0.1", port=port).ping():
                        break
                except RedisConnectionError:
                    time.sleep(.05)
            subprocess.run([*ctl, "-o", f"-h '' -k {directory} -p 55442 -F", "-l", scratch / "pg.log", "start"],
                           check=True, stdout=subprocess.DEVNULL)
            try:
                with patch.dict(os.environ, offline, clear=True):
                    check(scratch, port)
            finally:
                subprocess.run([*ctl, "-m", "fast", "stop"], check=True, stdout=subprocess.DEVNULL)
        finally:
            redis.terminate()
            redis.wait(timeout=10)
