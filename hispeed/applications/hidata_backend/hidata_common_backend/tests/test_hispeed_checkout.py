"""Exercise the independent entrypoint as used by the two browser clients."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from applications.hidata_backend.hidata_common_backend.src.config.payment_client import (
    validate_standalone_payment_urls,
)


@pytest.fixture
def checkout_config():
    origin = "https://console.example.test"
    return SimpleNamespace(
        APP_ENV="production",
        AUTH_PUBLIC_BASE_URL=origin,
        PAYMENT_PUBLIC_BASE_URL=f"{origin}/",
        ALIPAY_ENABLED=True,
        WECHAT_PAY_ENABLED=True,
        ALIPAY_NOTIFY_URL=f"{origin}/api/orders/payments/notify/alipay",
        ALIPAY_RETURN_URL=f"{origin}/payment/result",
        WECHAT_PAY_NOTIFY_URL=f"{origin}/api/orders/payments/notify/wechat_pay",
    )


@pytest.mark.parametrize(
    "setting",
    ["PAYMENT_PUBLIC_BASE_URL", "ALIPAY_NOTIFY_URL", "ALIPAY_RETURN_URL", "WECHAT_PAY_NOTIFY_URL"],
)
def test_payment_and_customer_callbacks_cannot_silently_use_a_different_wallet(checkout_config, setting):
    validate_standalone_payment_urls(checkout_config)
    value = getattr(checkout_config, setting)
    setattr(checkout_config, setting, value.replace("console.example", "legacy.example"))
    with pytest.raises(RuntimeError, match=setting):
        validate_standalone_payment_urls(checkout_config)


def test_only_configured_payment_channels_must_have_urls(checkout_config):
    checkout_config.WECHAT_PAY_ENABLED = False
    checkout_config.WECHAT_PAY_NOTIFY_URL = ""
    validate_standalone_payment_urls(checkout_config)


def test_independent_checkout_api_is_mounted_and_private_routes_require_login():
    from backend import app

    # Avoid starting the Redis lifespan in an offline regression.
    client = TestClient(app)
    assert client.get("/api/orders/payments/channels").json() == {"items": []}
    config = client.get("/api/orders/payments/config/status").json()
    assert config["environment"] == "development"
    assert not config["mock_enabled"] and not config["sandbox_enabled"]
    for channel in ("alipay", "wechat_pay"):
        path = f"/api/orders/payments/notify/{channel}"
        assert client.get(f"{path}/probe").json()["callback_path"] == path
        assert client.post(path, content=b"").status_code == 400
    for path in (
        "/api/orders",
        "/api/orders/payments/test/status",
        "/api/billing/points/overview",
        "/api/referral/personal/coupons",
    ):
        assert client.get(path).status_code == 401
    response = client.post(
        "/api/orders",
        json={"order_type": "point_recharge", "recharge_amount": "1.00"},
        headers={"Idempotency-Key": "checkout-test"},
    )
    assert response.status_code == 401
