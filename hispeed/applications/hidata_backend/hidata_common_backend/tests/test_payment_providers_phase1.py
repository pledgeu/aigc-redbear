import asyncio
import base64
import json
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi.testclient import TestClient
from pydantic import ValidationError

from applications.hidata_backend.hidata_common_backend.src.config.payment_client import (
    get_alipay_preflight_status,
    get_payment_config_status,
    get_payment_safety_status,
    get_wechat_pay_preflight_status,
    validate_payment_gateway_settings,
)
from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.main import app
from applications.hidata_backend.hidata_common_backend.src.service.payment_service import (
    PaymentService,
)
from applications.hidata_backend.hidata_common_backend.src.provider.payment.alipay_payment import (
    AlipayNotificationError,
    AlipayPaymentProvider,
)
from applications.hidata_backend.hidata_common_backend.src.provider.payment.mock_payment import (
    MockPaymentProvider,
)
from applications.hidata_backend.hidata_common_backend.src.provider.payment.payment_errors import (
    PaymentClientError,
)
from applications.hidata_backend.hidata_common_backend.src.provider.payment.wechat_payment import (
    WechatPayNotificationError,
    WechatPayProvider,
)
from applications.hidata_backend.hidata_common_backend.src.schema.orders_schema import (
    OrderCreateSchema,
)
from applications.hidata_backend.hidata_common_backend.src.schema.payment_schema import (
    PaymentProviderRequestSchema,
)
from applications.hidata_backend.hidata_common_backend.src.utils.payment_audit import (
    redact_payment_payload,
)


def build_provider_request(channel: str) -> PaymentProviderRequestSchema:
    return PaymentProviderRequestSchema(
        channel=channel,
        payment_no="PYTEST001",
        order_no="ODTEST001",
        subject="Test plan",
        amount=Decimal("19.90"),
        currency="CNY",
        expired_at=datetime.now(UTC) + timedelta(minutes=15),
        notify_url="https://example.test/api/orders/payments/notify/alipay",
    )


def test_mock_alipay_payload_uses_real_channel_name(monkeypatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "PAYMENT_MOCK_ENABLED", True)

    provider = MockPaymentProvider("alipay")
    response = provider.create_payment(build_provider_request("alipay"))

    assert response.channel == "alipay"
    assert response.status == "pending"
    assert response.client_payload["type"] == "mock_payment"
    assert response.client_payload["channel"] == "alipay"
    assert response.client_payload["amount"] == "19.90"
    assert response.client_payload["mock_pay_url"].startswith(
        "hidata://mock-payment/alipay"
    )


def test_mock_payment_is_rejected_in_production(monkeypatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "PAYMENT_MOCK_ENABLED", True)

    with pytest.raises(RuntimeError, match="not allowed"):
        MockPaymentProvider("wechat_pay")


def test_alipay_provider_fails_closed_when_credentials_are_missing(monkeypatch) -> None:
    monkeypatch.setattr(settings, "ALIPAY_APP_ID", "")
    monkeypatch.setattr(settings, "ALIPAY_PRIVATE_KEY", "")
    monkeypatch.setattr(
        settings, "ALIPAY_GATEWAY_URL", "https://openapi.alipay.com/gateway.do"
    )
    monkeypatch.setattr(settings, "ALIPAY_NOTIFY_URL", "")

    with pytest.raises(PaymentClientError) as exc_info:
        AlipayPaymentProvider()

    assert exc_info.value.error_code == "ALIPAY_CONFIG_INCOMPLETE"


def build_rsa_key_pair() -> tuple[str, str]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    public_pem = (
        private_key.public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("utf-8")
    )
    return private_pem, public_pem


def configure_alipay(monkeypatch) -> AlipayPaymentProvider:
    private_pem, public_pem = build_rsa_key_pair()
    monkeypatch.setattr(settings, "ALIPAY_APP_ID", "2021000000000001")
    monkeypatch.setattr(settings, "ALIPAY_PRIVATE_KEY", private_pem)
    monkeypatch.setattr(settings, "ALIPAY_PUBLIC_KEY", public_pem)
    monkeypatch.setattr(
        settings, "ALIPAY_GATEWAY_URL", "https://openapi.alipay.com/gateway.do"
    )
    monkeypatch.setattr(
        settings,
        "ALIPAY_NOTIFY_URL",
        "https://api.example.com/api/orders/payments/notify/alipay",
    )
    monkeypatch.setattr(settings, "ALIPAY_RETURN_URL", "https://www.example.com/pay")
    monkeypatch.setattr(settings, "ALIPAY_METHOD", "alipay.trade.page.pay")
    monkeypatch.setattr(settings, "ALIPAY_PRODUCT_CODE", "FAST_INSTANT_TRADE_PAY")
    return AlipayPaymentProvider()


def test_alipay_provider_fails_closed_when_return_url_is_missing(monkeypatch) -> None:
    private_pem, public_pem = build_rsa_key_pair()
    monkeypatch.setattr(settings, "ALIPAY_APP_ID", "2021000000000001")
    monkeypatch.setattr(settings, "ALIPAY_PRIVATE_KEY", private_pem)
    monkeypatch.setattr(settings, "ALIPAY_PUBLIC_KEY", public_pem)
    monkeypatch.setattr(
        settings, "ALIPAY_GATEWAY_URL", "https://openapi.alipay.com/gateway.do"
    )
    monkeypatch.setattr(
        settings,
        "ALIPAY_NOTIFY_URL",
        "https://api.example.com/api/orders/payments/notify/alipay",
    )
    monkeypatch.setattr(settings, "ALIPAY_RETURN_URL", "")
    monkeypatch.setattr(settings, "ALIPAY_METHOD", "alipay.trade.page.pay")
    monkeypatch.setattr(settings, "ALIPAY_PRODUCT_CODE", "FAST_INSTANT_TRADE_PAY")

    with pytest.raises(PaymentClientError) as exc_info:
        AlipayPaymentProvider()

    assert exc_info.value.error_code == "ALIPAY_CONFIG_INCOMPLETE"
    assert "ALIPAY_RETURN_URL" in exc_info.value.message


def test_alipay_page_pay_builds_signed_checkout_form(monkeypatch) -> None:
    provider = configure_alipay(monkeypatch)

    request = build_provider_request("alipay")
    request.expired_at = datetime(2099, 1, 1, 17, 3, 4, 567890, tzinfo=UTC)
    response = provider.create_payment(request)
    params = response.client_payload["params"]
    biz_content = json.loads(params["biz_content"])

    assert response.client_payload["type"] == "alipay_form"
    assert response.client_payload["method"] == "POST"
    assert (
        response.client_payload["gateway_url"]
        == "https://openapi.alipay.com/gateway.do?charset=utf-8"
    )
    assert params["method"] == "alipay.trade.page.pay"
    assert params["sign_type"] == "RSA2"
    assert "charset" not in params
    assert params["notify_url"] == (
        "https://example.test/api/orders/payments/notify/alipay"
    )
    assert params["return_url"] == "https://www.example.com/pay"
    assert params["sign"]
    public_key = serialization.load_pem_public_key(provider.public_key.encode("utf-8"))
    public_key.verify(
        base64.b64decode(params["sign"]),
        provider._canonicalize(
            {**params, "charset": "utf-8"}, excluded_keys=frozenset({"sign"})
        ).encode("utf-8"),
        padding.PKCS1v15(),
        hashes.SHA256(),
    )
    assert biz_content["out_trade_no"] == "PYTEST001"
    assert biz_content["product_code"] == "FAST_INSTANT_TRADE_PAY"
    assert biz_content["total_amount"] == "19.90"
    assert biz_content["time_expire"] == "2099-01-02 01:03:04"
    assert response.provider_metadata["method"] == "alipay.trade.page.pay"


def test_alipay_provider_rejects_offline_precreate_configuration(monkeypatch) -> None:
    configure_alipay(monkeypatch)
    monkeypatch.setattr(settings, "ALIPAY_METHOD", "alipay.trade.precreate")
    monkeypatch.setattr(settings, "ALIPAY_PRODUCT_CODE", "FACE_TO_FACE_PAYMENT")

    with pytest.raises(PaymentClientError) as exc_info:
        AlipayPaymentProvider()

    assert exc_info.value.error_code == "ALIPAY_PAGE_PAY_CONFIG_INVALID"


class FakeAlipayHttpResponse:
    def __init__(self, body: str):
        self.text = body

    def raise_for_status(self) -> None:
        return None

    def json(self):
        return json.loads(self.text)


def build_signed_alipay_gateway_body(
    provider: AlipayPaymentProvider, response_key: str, result: dict
) -> str:
    result_json = json.dumps(result, ensure_ascii=False, separators=(",", ":"))
    signature = provider._sign(result_json)
    return (
        '{"'
        + response_key
        + '":'
        + result_json
        + ',"sign":'
        + json.dumps(signature)
        + "}"
    )


def test_alipay_query_payment_verifies_response_and_returns_success(
    monkeypatch,
) -> None:
    provider = configure_alipay(monkeypatch)
    captured_request = {}
    result = {
        "code": "10000",
        "msg": "Success",
        "out_trade_no": "PYTEST001",
        "trade_no": "2026090422000000000001",
        "trade_status": "TRADE_SUCCESS",
        "total_amount": "19.90",
        "send_pay_date": "2026-09-04 12:30:01",
    }
    body = build_signed_alipay_gateway_body(
        provider, provider.QUERY_RESPONSE_KEY, result
    )

    def fake_post(url, data, headers, timeout):
        captured_request.update(
            {"url": url, "data": data, "headers": headers, "timeout": timeout}
        )
        return FakeAlipayHttpResponse(body)

    monkeypatch.setattr(
        "applications.hidata_backend.hidata_common_backend.src.provider.payment.alipay_payment.httpx.post",
        fake_post,
    )

    response = provider.query_payment("PYTEST001")

    assert captured_request["url"] == "https://openapi.alipay.com/gateway.do"
    assert captured_request["data"]["method"] == "alipay.trade.query"
    assert captured_request["data"]["charset"] == "utf-8"
    assert json.loads(captured_request["data"]["biz_content"]) == {
        "out_trade_no": "PYTEST001"
    }
    assert response.status == "success"
    assert response.payment_no == "PYTEST001"
    assert response.third_party_trade_no == "2026090422000000000001"
    assert response.amount == Decimal("19.90")
    assert response.provider_metadata["trade_status"] == "TRADE_SUCCESS"


def test_alipay_query_payment_rejects_invalid_response_signature(
    monkeypatch,
) -> None:
    provider = configure_alipay(monkeypatch)
    body = json.dumps(
        {
            provider.QUERY_RESPONSE_KEY: {
                "code": "10000",
                "out_trade_no": "PYTEST001",
                "trade_no": "2026090422000000000001",
                "trade_status": "TRADE_SUCCESS",
                "total_amount": "19.90",
            },
            "sign": "not-a-valid-signature",
        },
        separators=(",", ":"),
    )

    monkeypatch.setattr(
        "applications.hidata_backend.hidata_common_backend.src.provider.payment.alipay_payment.httpx.post",
        lambda url, data, headers, timeout: FakeAlipayHttpResponse(body),
    )

    with pytest.raises(PaymentClientError) as exc_info:
        provider.query_payment("PYTEST001")

    assert exc_info.value.error_code == "ALIPAY_TRADE_QUERY_SIGNATURE_INVALID"


def test_alipay_notification_verifies_and_builds_success_notification(
    monkeypatch,
) -> None:
    provider = configure_alipay(monkeypatch)
    params = {
        "app_id": "2021000000000001",
        "notify_id": "notify-1",
        "out_trade_no": "PYTEST001",
        "trade_no": "2026090422000000000001",
        "trade_status": "TRADE_SUCCESS",
        "total_amount": "19.90",
        "gmt_payment": "2026-09-04 12:30:01",
        "sign_type": "RSA2",
    }
    params["sign"] = provider._sign(provider._canonicalize(params))

    notification = provider.parse_success_notification(params)

    assert notification.channel == "alipay"
    assert notification.payment_no == "PYTEST001"
    assert notification.third_party_trade_no == "2026090422000000000001"
    assert notification.amount == Decimal("19.90")
    assert notification.provider_request_id == "notify-1"
    assert notification.provider_metadata["trade_status"] == "TRADE_SUCCESS"


def test_alipay_notification_rejects_tampered_amount(monkeypatch) -> None:
    provider = configure_alipay(monkeypatch)
    params = {
        "app_id": "2021000000000001",
        "notify_id": "notify-1",
        "out_trade_no": "PYTEST001",
        "trade_no": "2026090422000000000001",
        "trade_status": "TRADE_SUCCESS",
        "total_amount": "19.90",
        "sign_type": "RSA2",
    }
    params["sign"] = provider._sign(provider._canonicalize(params))
    params["total_amount"] = "0.01"

    with pytest.raises(AlipayNotificationError, match="signature"):
        provider.parse_success_notification(params)


@pytest.mark.parametrize("channel", ["alipay", "wechat_pay"])
def test_payment_callback_offloads_django_and_closes_worker_connection(monkeypatch, channel):
    from threading import get_ident
    from applications.hidata_backend.hidata_common_backend.src.config import django_config

    calls = []

    def verify(*args, **kwargs):
        with pytest.raises(RuntimeError, match="no running event loop"):
            asyncio.get_running_loop()
        calls.append(("verify", get_ident()))
        if channel == "alipay":
            assert args[0]["out_trade_no"] == "PY001"
        else:
            assert kwargs["body"] == '{"resource":"signed"}'

    monkeypatch.setattr(
        PaymentService, f"handle_{channel}_notification", staticmethod(verify)
    )
    monkeypatch.setattr(
        django_config.connections, "close_all", lambda: calls.append(("close", get_ident()))
    )
    request = {"data": {"out_trade_no": "PY001"}} if channel == "alipay" else {
        "content": b'{"resource":"signed"}'
    }
    response = TestClient(app).post(f"/api/orders/payments/notify/{channel}", **request)
    assert response.status_code == 200
    if channel == "alipay":
        assert response.text == "success"
    else:
        assert response.json()["code"] == "SUCCESS"
    assert calls[0][0] == "verify" and calls[1] == ("close", calls[0][1])


def configure_wechat_pay(monkeypatch) -> tuple[WechatPayProvider, str]:
    merchant_private_pem, _ = build_rsa_key_pair()
    platform_private_pem, platform_public_pem = build_rsa_key_pair()

    monkeypatch.setattr(settings, "WECHAT_PAY_APP_ID", "wx1234567890abcdef")
    monkeypatch.setattr(settings, "WECHAT_PAY_MCH_ID", "1900000001")
    monkeypatch.setattr(settings, "WECHAT_PAY_MCH_SERIAL_NO", "MERCHANTSERIAL001")
    monkeypatch.setattr(settings, "WECHAT_PAY_MCH_PRIVATE_KEY", merchant_private_pem)
    monkeypatch.setattr(settings, "WECHAT_PAY_PLATFORM_PUBLIC_KEY", platform_public_pem)
    monkeypatch.setattr(settings, "WECHAT_PAY_PLATFORM_PUBLIC_KEY_ID", "PUB_KEY_ID_001")
    monkeypatch.setattr(
        settings, "WECHAT_PAY_API_V3_KEY", "0123456789abcdef0123456789abcdef"
    )
    monkeypatch.setattr(
        settings,
        "WECHAT_PAY_NOTIFY_URL",
        "https://api.example.com/api/orders/payments/notify/wechat_pay",
    )
    monkeypatch.setattr(
        settings, "WECHAT_PAY_GATEWAY_URL", "https://api.mch.weixin.qq.com"
    )
    monkeypatch.setattr(settings, "WECHAT_PAY_TRADE_TYPE", "NATIVE")

    return WechatPayProvider(), platform_private_pem


def sign_wechat_body(
    *, platform_private_pem: str, timestamp: str, nonce: str, body: str
) -> str:
    private_key = serialization.load_pem_private_key(
        platform_private_pem.encode("utf-8"),
        password=None,
    )
    message = f"{timestamp}\n{nonce}\n{body}\n"
    signature = private_key.sign(
        message.encode("utf-8"),
        padding.PKCS1v15(),
        hashes.SHA256(),
    )
    return base64.b64encode(signature).decode("utf-8")


def build_wechat_notification_body(api_v3_key: str, transaction: dict) -> str:
    nonce = "resource-nonce"
    associated_data = "transaction"
    ciphertext = AESGCM(api_v3_key.encode("utf-8")).encrypt(
        nonce.encode("utf-8"),
        json.dumps(transaction, separators=(",", ":")).encode("utf-8"),
        associated_data.encode("utf-8"),
    )
    payload = {
        "id": "notify-id-1",
        "create_time": "2026-09-04T12:30:01+08:00",
        "event_type": "TRANSACTION.SUCCESS",
        "resource_type": "encrypt-resource",
        "summary": "支付成功",
        "resource": {
            "algorithm": "AEAD_AES_256_GCM",
            "ciphertext": base64.b64encode(ciphertext).decode("utf-8"),
            "associated_data": associated_data,
            "nonce": nonce,
        },
    }
    return json.dumps(payload, separators=(",", ":"))


def test_wechat_pay_notification_verifies_decrypts_and_builds_success_notification(
    monkeypatch,
) -> None:
    provider, platform_private_pem = configure_wechat_pay(monkeypatch)
    body = build_wechat_notification_body(
        provider.api_v3_key,
        {
            "appid": "wx1234567890abcdef",
            "mchid": "1900000001",
            "out_trade_no": "PYTEST001",
            "transaction_id": "4200000000202609040000000001",
            "trade_type": "NATIVE",
            "trade_state": "SUCCESS",
            "success_time": "2026-09-04T12:30:01+08:00",
            "amount": {"total": 1990, "payer_total": 1790, "currency": "CNY"},
            "payer": {"openid": "openid-test"},
        },
    )
    timestamp = "1799046601"
    nonce = "callback-nonce"
    signature = sign_wechat_body(
        platform_private_pem=platform_private_pem,
        timestamp=timestamp,
        nonce=nonce,
        body=body,
    )

    notification = provider.parse_success_notification(
        body=body,
        timestamp=timestamp,
        nonce=nonce,
        signature=signature,
        serial_no="PUB_KEY_ID_001",
    )

    assert notification.channel == "wechat_pay"
    assert notification.payment_no == "PYTEST001"
    assert notification.third_party_trade_no == "4200000000202609040000000001"
    assert notification.amount == Decimal("19.90")
    assert notification.provider_request_id == "notify-id-1"


def test_wechat_pay_notification_rejects_tampered_body(monkeypatch) -> None:
    provider, platform_private_pem = configure_wechat_pay(monkeypatch)
    body = build_wechat_notification_body(
        provider.api_v3_key,
        {
            "appid": "wx1234567890abcdef",
            "mchid": "1900000001",
            "out_trade_no": "PYTEST001",
            "transaction_id": "4200000000202609040000000001",
            "trade_state": "SUCCESS",
            "amount": {"total": 1990, "currency": "CNY"},
        },
    )
    timestamp = "1799046601"
    nonce = "callback-nonce"
    signature = sign_wechat_body(
        platform_private_pem=platform_private_pem,
        timestamp=timestamp,
        nonce=nonce,
        body=body,
    )
    tampered_body = body.replace("TRANSACTION.SUCCESS", "TRANSACTION.CLOSED")

    with pytest.raises(WechatPayNotificationError, match="signature"):
        provider.parse_success_notification(
            body=tampered_body,
            timestamp=timestamp,
            nonce=nonce,
            signature=signature,
            serial_no="PUB_KEY_ID_001",
        )


def test_wechat_pay_native_create_payment_posts_v3_transaction(
    monkeypatch,
) -> None:
    provider, platform_key = configure_wechat_pay(monkeypatch)
    captured_request = {}

    def fake_post(url, *, content, headers, timeout):
        captured_request["url"] = url
        captured_request["content"] = content.decode("utf-8")
        captured_request["headers"] = headers
        captured_request["timeout"] = timeout
        return build_signed_wechat_http_response_body(
            provider, platform_key, {"code_url": "weixin://wxpay/bizpayurl?pr=test"}
        )

    monkeypatch.setattr(
        "applications.hidata_backend.hidata_common_backend.src.provider.payment.wechat_payment.httpx.post",
        fake_post,
    )

    response = provider.create_payment(build_provider_request("wechat_pay"))
    body = json.loads(captured_request["content"])

    assert captured_request["url"].endswith("/v3/pay/transactions/native")
    assert captured_request["headers"]["Wechatpay-Serial"] == provider.platform_public_key_id
    assert captured_request["headers"]["Authorization"].startswith(
        "WECHATPAY2-SHA256-RSA2048 "
    )
    assert body["appid"] == "wx1234567890abcdef"
    assert body["mchid"] == "1900000001"
    assert body["out_trade_no"] == "PYTEST001"
    assert body["amount"] == {"total": 1990, "currency": "CNY"}
    assert response.client_payload["type"] == "wechat_pay_native"
    assert response.client_payload["code_url"] == "weixin://wxpay/bizpayurl?pr=test"


class FakeWechatHttpResponse:
    def __init__(
        self,
        *,
        body: str,
        headers: dict[str, str] | None = None,
        status_code: int = 200,
    ):
        self.text = body
        self.headers = headers or {}
        self.status_code = status_code

    def json(self):
        return json.loads(self.text)


def build_signed_wechat_http_response_body(
    provider: WechatPayProvider, platform_private_pem: str, payload: dict, *, offset: int = 0
) -> FakeWechatHttpResponse:
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    timestamp = str(int(time.time()) + offset)
    nonce = "response-nonce"
    signature = sign_wechat_body(
        platform_private_pem=platform_private_pem,
        timestamp=timestamp,
        nonce=nonce,
        body=body,
    )
    return FakeWechatHttpResponse(
        body=body,
        headers={
            "Wechatpay-Timestamp": timestamp,
            "Wechatpay-Nonce": nonce,
            "Wechatpay-Signature": signature,
            "Wechatpay-Serial": provider.platform_public_key_id,
        },
    )


@pytest.mark.parametrize("problem", ["tampered", "stale", "future", "unsigned"])
def test_wechat_native_rejects_untrusted_qr_response(monkeypatch, problem):
    provider, key = configure_wechat_pay(monkeypatch)
    response = build_signed_wechat_http_response_body(
        provider, key, {"code_url": "weixin://wxpay/bizpayurl?pr=test"},
        offset={"stale": -360, "future": 360}.get(problem, 0),
    )
    if problem == "tampered":
        response.text = response.text.replace("pr=test", "pr=other")
    elif problem == "unsigned":
        response.headers.clear()
    monkeypatch.setattr(
        "applications.hidata_backend.hidata_common_backend.src.provider.payment.wechat_payment.httpx.post",
        lambda *args, **kwargs: response,
    )
    with pytest.raises(PaymentClientError) as error:
        provider.create_payment(build_provider_request("wechat_pay"))
    assert error.value.error_code == "WECHAT_PAY_CREATE_SIGNATURE_INVALID"


def test_wechat_pay_query_payment_verifies_response_and_returns_success(
    monkeypatch,
) -> None:
    provider, platform_private_pem = configure_wechat_pay(monkeypatch)
    captured_request = {}
    payload = {
        "appid": "wx1234567890abcdef",
        "mchid": "1900000001",
        "out_trade_no": "PYTEST001",
        "transaction_id": "4200000000202609040000000001",
        "trade_type": "NATIVE",
        "trade_state": "SUCCESS",
        "success_time": "2026-09-04T12:30:01+08:00",
        "amount": {"total": 1990, "payer_total": 1790, "currency": "CNY"},
        "payer": {"openid": "openid-test"},
    }

    def fake_get(url, *, headers, timeout):
        captured_request.update({"url": url, "headers": headers, "timeout": timeout})
        return build_signed_wechat_http_response_body(
            provider, platform_private_pem, payload
        )

    monkeypatch.setattr(
        "applications.hidata_backend.hidata_common_backend.src.provider.payment.wechat_payment.httpx.get",
        fake_get,
    )

    response = provider.query_payment("PYTEST001")

    assert captured_request["url"].endswith(
        "/v3/pay/transactions/out-trade-no/PYTEST001?mchid=1900000001"
    )
    assert captured_request["headers"]["Wechatpay-Serial"] == provider.platform_public_key_id
    assert captured_request["headers"]["Authorization"].startswith(
        "WECHATPAY2-SHA256-RSA2048 "
    )
    assert response.status == "success"
    assert response.payment_no == "PYTEST001"
    assert response.third_party_trade_no == "4200000000202609040000000001"
    assert response.amount == Decimal("19.90")
    assert response.provider_metadata["trade_state"] == "SUCCESS"

    payload["trade_state"] = "REFUND"
    refunded = provider.query_payment("PYTEST001")
    assert refunded.status == "processing"
    assert refunded.provider_metadata["trade_state"] == "REFUND"


def test_wechat_pay_query_payment_rejects_invalid_response_signature(
    monkeypatch,
) -> None:
    provider, _ = configure_wechat_pay(monkeypatch)
    body = json.dumps(
        {
            "appid": "wx1234567890abcdef",
            "mchid": "1900000001",
            "out_trade_no": "PYTEST001",
            "trade_state": "SUCCESS",
            "amount": {"total": 1990, "currency": "CNY"},
        },
        separators=(",", ":"),
    )

    monkeypatch.setattr(
        "applications.hidata_backend.hidata_common_backend.src.provider.payment.wechat_payment.httpx.get",
        lambda *args, **kwargs: FakeWechatHttpResponse(
            body=body,
            headers={
                "Wechatpay-Timestamp": str(int(time.time())),
                "Wechatpay-Nonce": "response-nonce",
                "Wechatpay-Signature": "invalid-signature",
                "Wechatpay-Serial": provider.platform_public_key_id,
            },
        ),
    )

    with pytest.raises(PaymentClientError) as exc_info:
        provider.query_payment("PYTEST001")

    assert exc_info.value.error_code == "WECHAT_PAY_QUERY_SIGNATURE_INVALID"


def test_wechat_pay_create_payment_rejects_invalid_api_v3_key_before_http(
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "WECHAT_PAY_APP_ID", "wx1234567890abcdef")
    monkeypatch.setattr(settings, "WECHAT_PAY_MCH_ID", "1900000001")
    monkeypatch.setattr(settings, "WECHAT_PAY_MCH_SERIAL_NO", "MERCHANTSERIAL001")
    monkeypatch.setattr(settings, "WECHAT_PAY_MCH_PRIVATE_KEY", "private-key")
    monkeypatch.setattr(settings, "WECHAT_PAY_PLATFORM_PUBLIC_KEY", "platform-key")
    monkeypatch.setattr(settings, "WECHAT_PAY_PLATFORM_PUBLIC_KEY_ID", "PUB_KEY_ID_001")
    monkeypatch.setattr(settings, "WECHAT_PAY_API_V3_KEY", "x" * 33)
    monkeypatch.setattr(
        settings,
        "WECHAT_PAY_NOTIFY_URL",
        "https://api.example.com/api/orders/payments/notify/wechat_pay",
    )
    monkeypatch.setattr(
        settings, "WECHAT_PAY_GATEWAY_URL", "https://api.mch.weixin.qq.com"
    )
    monkeypatch.setattr(settings, "WECHAT_PAY_TRADE_TYPE", "NATIVE")
    provider = WechatPayProvider()

    with pytest.raises(PaymentClientError) as exc_info:
        provider.create_payment(build_provider_request("wechat_pay"))

    assert exc_info.value.error_code == "WECHAT_PAY_API_V3_KEY_INVALID"
    assert "current: 33 bytes" in exc_info.value.message


def test_wechat_pay_create_payment_includes_rejected_response_code(
    monkeypatch,
) -> None:
    provider, _ = configure_wechat_pay(monkeypatch)

    class FakeResponse:
        status_code = 400
        text = ""

        @staticmethod
        def json():
            return {
                "code": "APPID_MCHID_NOT_MATCH",
                "message": "appid and mch_id do not match",
            }

    monkeypatch.setattr(
        "applications.hidata_backend.hidata_common_backend.src.provider.payment.wechat_payment.httpx.post",
        lambda *args, **kwargs: FakeResponse(),
    )

    with pytest.raises(PaymentClientError) as exc_info:
        provider.create_payment(build_provider_request("wechat_pay"))

    assert exc_info.value.error_code == "WECHAT_PAY_REQUEST_REJECTED"
    assert "APPID_MCHID_NOT_MATCH" in exc_info.value.message
    assert "appid and mch_id do not match" in exc_info.value.message


def test_payment_config_status_reports_missing_names_without_secret_values(
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "PAYMENT_MOCK_ENABLED", False)
    monkeypatch.setattr(settings, "PAYMENT_SANDBOX_ENABLED", "false")
    monkeypatch.setattr(settings, "ALIPAY_ENABLED", True)
    monkeypatch.setattr(settings, "ALIPAY_APP_ID", "alipay-app-id")
    monkeypatch.setattr(settings, "ALIPAY_PRIVATE_KEY", "")
    monkeypatch.setattr(settings, "ALIPAY_PUBLIC_KEY", "alipay-public-key")
    monkeypatch.setattr(
        settings, "ALIPAY_GATEWAY_URL", "https://openapi.alipay.com/gateway.do"
    )
    monkeypatch.setattr(
        settings,
        "ALIPAY_NOTIFY_URL",
        "https://api.example.com/api/orders/payments/notify/alipay",
    )
    monkeypatch.setattr(settings, "ALIPAY_RETURN_URL", "https://www.example.com/pay")
    monkeypatch.setattr(settings, "ALIPAY_METHOD", "alipay.trade.page.pay")
    monkeypatch.setattr(settings, "ALIPAY_PRODUCT_CODE", "FAST_INSTANT_TRADE_PAY")

    status = get_payment_config_status()
    alipay = next(item for item in status.channels if item.channel == "alipay")

    assert status.environment == "production"
    assert alipay.enabled is True
    assert alipay.ready is False
    assert alipay.missing == ["ALIPAY_PRIVATE_KEY"]
    assert "alipay-public-key" not in status.model_dump_json()


def test_payment_gateway_validation_fails_fast_for_incomplete_production_channel(
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "ALIPAY_ENABLED", True)
    monkeypatch.setattr(settings, "WECHAT_PAY_ENABLED", False)
    monkeypatch.setattr(settings, "ALIPAY_APP_ID", "alipay-app-id")
    monkeypatch.setattr(settings, "ALIPAY_PRIVATE_KEY", "")
    monkeypatch.setattr(settings, "ALIPAY_PUBLIC_KEY", "alipay-public-key")
    monkeypatch.setattr(
        settings, "ALIPAY_GATEWAY_URL", "https://openapi.alipay.com/gateway.do"
    )
    monkeypatch.setattr(
        settings,
        "ALIPAY_NOTIFY_URL",
        "https://api.example.com/api/orders/payments/notify/alipay",
    )
    monkeypatch.setattr(settings, "ALIPAY_RETURN_URL", "https://www.example.com/pay")
    monkeypatch.setattr(settings, "ALIPAY_METHOD", "alipay.trade.page.pay")
    monkeypatch.setattr(settings, "ALIPAY_PRODUCT_CODE", "FAST_INSTANT_TRADE_PAY")

    with pytest.raises(RuntimeError, match="ALIPAY_PRIVATE_KEY"):
        validate_payment_gateway_settings()


def test_payment_gateway_validation_rejects_http_alipay_urls_in_production(
    monkeypatch,
) -> None:
    private_pem, public_pem = build_rsa_key_pair()
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "ALIPAY_ENABLED", True)
    monkeypatch.setattr(settings, "WECHAT_PAY_ENABLED", False)
    monkeypatch.setattr(settings, "ALIPAY_APP_ID", "alipay-app-id")
    monkeypatch.setattr(settings, "ALIPAY_PRIVATE_KEY", private_pem)
    monkeypatch.setattr(settings, "ALIPAY_PUBLIC_KEY", public_pem)
    monkeypatch.setattr(
        settings, "ALIPAY_GATEWAY_URL", "https://openapi.alipay.com/gateway.do"
    )
    monkeypatch.setattr(
        settings,
        "ALIPAY_NOTIFY_URL",
        "http://api.example.com/api/orders/payments/notify/alipay",
    )
    monkeypatch.setattr(settings, "ALIPAY_RETURN_URL", "https://www.example.com/pay")
    monkeypatch.setattr(settings, "ALIPAY_METHOD", "alipay.trade.page.pay")
    monkeypatch.setattr(settings, "ALIPAY_PRODUCT_CODE", "FAST_INSTANT_TRADE_PAY")

    with pytest.raises(RuntimeError, match="ALIPAY_NOTIFY_URL"):
        validate_payment_gateway_settings()


def test_payment_gateway_validation_requires_real_channel_in_production(
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "ALIPAY_ENABLED", False)
    monkeypatch.setattr(settings, "WECHAT_PAY_ENABLED", False)

    with pytest.raises(RuntimeError, match="At least one real payment channel"):
        validate_payment_gateway_settings()


def test_payment_audit_payload_redacts_sensitive_values() -> None:
    payload = {
        "out_trade_no": "PYTEST001",
        "total_amount": Decimal("0.01"),
        "sign": "real-signature-value",
        "resource": {
            "ciphertext": "encrypted-payment-resource",
            "algorithm": "AEAD_AES_256_GCM",
        },
        "public_key_id": "PUB_KEY_ID_001",
        "description": "x" * 120,
    }

    redacted = redact_payment_payload(payload)

    assert redacted["out_trade_no"] == "PYTEST001"
    assert redacted["total_amount"] == "0.01"
    assert redacted["sign"] == "<redacted>"
    assert redacted["resource"]["ciphertext"] == "<redacted>"
    assert redacted["resource"]["algorithm"] == "AEAD_AES_256_GCM"
    assert redacted["public_key_id"] == "<redacted>"
    assert "real-signature-value" not in json.dumps(redacted)
    assert "encrypted-payment-resource" not in json.dumps(redacted)
    assert str(redacted["description"]).endswith("<redacted:120>")


def test_payment_safety_status_reports_public_controls(monkeypatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "production")

    status = get_payment_safety_status()
    capability_names = {item.name for item in status.capabilities}

    assert status.environment == "production"
    assert status.production_strict is True
    assert "provider_signature_verification" in capability_names
    assert "settlement_idempotency" in capability_names
    assert "redacted_audit_logging" in capability_names
    assert "private" not in status.model_dump_json().lower()
    assert "api_v3_key" not in status.model_dump_json().lower()


def test_alipay_preflight_status_is_public_safe(monkeypatch) -> None:
    private_pem, public_pem = build_rsa_key_pair()
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setattr(settings, "PAYMENT_MOCK_ENABLED", False)
    monkeypatch.setattr(settings, "ALIPAY_ENABLED", True)
    monkeypatch.setattr(settings, "ALIPAY_APP_ID", "2021000000000001")
    monkeypatch.setattr(settings, "ALIPAY_PRIVATE_KEY", private_pem)
    monkeypatch.setattr(settings, "ALIPAY_PUBLIC_KEY", public_pem)
    monkeypatch.setattr(
        settings, "ALIPAY_GATEWAY_URL", "https://openapi.alipay.com/gateway.do"
    )
    monkeypatch.setattr(
        settings,
        "ALIPAY_NOTIFY_URL",
        "https://api.example.com/api/orders/payments/notify/alipay",
    )
    monkeypatch.setattr(
        settings, "ALIPAY_RETURN_URL", "https://www.example.com/payment/result"
    )
    monkeypatch.setattr(settings, "ALIPAY_METHOD", "alipay.trade.page.pay")
    monkeypatch.setattr(settings, "ALIPAY_PRODUCT_CODE", "FAST_INSTANT_TRADE_PAY")

    status = get_alipay_preflight_status()
    serialized = status.model_dump_json()

    assert status.ready is True
    assert status.request_method == "POST"
    assert status.supports_one_cent_test is True
    assert "biz_content" in status.request_parameter_names
    assert "total_amount" in status.biz_content_fields
    assert "time_expire" in status.biz_content_fields
    assert (
        "Alipay app must be online in Alipay Open Platform before calling the production gateway"
        in status.warnings
    )
    assert "PRIVATE KEY" not in serialized
    assert "PUBLIC KEY" not in serialized
    assert "sign=" not in serialized


def test_wechat_pay_preflight_reports_api_v3_key_length_error(monkeypatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "PAYMENT_MOCK_ENABLED", False)
    monkeypatch.setattr(settings, "WECHAT_PAY_ENABLED", True)
    monkeypatch.setattr(settings, "WECHAT_PAY_APP_ID", "wx1234567890abcdef")
    monkeypatch.setattr(settings, "WECHAT_PAY_MCH_ID", "1900000001")
    monkeypatch.setattr(settings, "WECHAT_PAY_MCH_SERIAL_NO", "MERCHANTSERIAL001")
    monkeypatch.setattr(settings, "WECHAT_PAY_MCH_PRIVATE_KEY", "private-key")
    monkeypatch.setattr(settings, "WECHAT_PAY_PLATFORM_PUBLIC_KEY", "platform-key")
    monkeypatch.setattr(settings, "WECHAT_PAY_PLATFORM_PUBLIC_KEY_ID", "PUB_KEY_ID_001")
    monkeypatch.setattr(settings, "WECHAT_PAY_API_V3_KEY", "x" * 33)
    monkeypatch.setattr(
        settings,
        "WECHAT_PAY_NOTIFY_URL",
        "https://api.example.com/api/orders/payments/notify/wechat_pay",
    )
    monkeypatch.setattr(
        settings, "WECHAT_PAY_GATEWAY_URL", "https://api.mch.weixin.qq.com"
    )
    monkeypatch.setattr(settings, "WECHAT_PAY_TRADE_TYPE", "NATIVE")

    status = get_wechat_pay_preflight_status()
    serialized = status.model_dump_json()

    assert status.ready is False
    assert status.callback_url_publicly_reachable is True
    assert status.api_v3_key_expected_bytes == 32
    assert status.api_v3_key_actual_bytes == 33
    assert (
        "WECHAT_PAY_API_V3_KEY must be exactly 32 bytes (current: 33 bytes)"
        in status.errors
    )
    assert "x" * 33 not in serialized
    assert "private-key" not in serialized
    assert "platform-key" not in serialized


def test_payment_config_status_marks_wechat_not_ready_for_value_errors(
    monkeypatch,
) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(settings, "PAYMENT_MOCK_ENABLED", False)
    monkeypatch.setattr(settings, "WECHAT_PAY_ENABLED", True)
    monkeypatch.setattr(settings, "WECHAT_PAY_APP_ID", "wx1234567890abcdef")
    monkeypatch.setattr(settings, "WECHAT_PAY_MCH_ID", "1900000001")
    monkeypatch.setattr(settings, "WECHAT_PAY_MCH_SERIAL_NO", "MERCHANTSERIAL001")
    monkeypatch.setattr(settings, "WECHAT_PAY_MCH_PRIVATE_KEY", "private-key")
    monkeypatch.setattr(settings, "WECHAT_PAY_PLATFORM_PUBLIC_KEY", "platform-key")
    monkeypatch.setattr(settings, "WECHAT_PAY_PLATFORM_PUBLIC_KEY_ID", "PUB_KEY_ID_001")
    monkeypatch.setattr(settings, "WECHAT_PAY_API_V3_KEY", "x" * 33)
    monkeypatch.setattr(
        settings,
        "WECHAT_PAY_NOTIFY_URL",
        "https://api.example.com/api/orders/payments/notify/wechat_pay",
    )
    monkeypatch.setattr(
        settings, "WECHAT_PAY_GATEWAY_URL", "https://api.mch.weixin.qq.com"
    )
    monkeypatch.setattr(settings, "WECHAT_PAY_TRADE_TYPE", "NATIVE")

    status = get_payment_config_status()
    wechat_pay = next(item for item in status.channels if item.channel == "wechat_pay")

    assert wechat_pay.ready is False


def test_payment_callback_probe_reports_public_safe_route(monkeypatch) -> None:
    monkeypatch.setattr(settings, "APP_ENV", "development")
    monkeypatch.setattr(
        settings,
        "WECHAT_PAY_NOTIFY_URL",
        "https://api.example.com/api/orders/payments/notify/wechat_pay",
    )

    client = TestClient(app)
    response = client.get("/api/orders/payments/notify/wechat_pay/probe")

    assert response.status_code == 200
    payload = response.json()
    assert payload["channel"] == "wechat_pay"
    assert payload["environment"] == "development"
    assert payload["reachable"] is True
    assert payload["expected_callback_method"] == "POST"
    assert payload["callback_path"] == "/api/orders/payments/notify/wechat_pay"
    assert payload["configured_notify_url"] == (
        "https://api.example.com/api/orders/payments/notify/wechat_pay"
    )
    serialized = response.text
    assert "PRIVATE KEY" not in serialized
    assert "API_V3_KEY" not in serialized
    assert "access_token" not in serialized


def test_payment_callback_probe_rejects_unknown_channel() -> None:
    client = TestClient(app)
    response = client.get("/api/orders/payments/notify/unknown/probe")

    assert response.status_code == 404


def test_order_create_schema_keeps_legacy_plan_purchase_payload() -> None:
    request = OrderCreateSchema(plan_code="starter_monthly")

    assert request.order_type == "plan_purchase"
    assert request.plan_code == "starter_monthly"


def test_order_create_schema_accepts_one_cent_point_recharge() -> None:
    request = OrderCreateSchema(order_type="point_recharge", recharge_amount="0.01")

    assert request.order_type == "point_recharge"
    assert request.recharge_amount == Decimal("0.01")


def test_order_create_schema_rejects_mixed_plan_and_point_recharge() -> None:
    with pytest.raises(ValidationError):
        OrderCreateSchema(
            order_type="point_recharge",
            plan_code="starter_monthly",
            recharge_amount="0.01",
        )
