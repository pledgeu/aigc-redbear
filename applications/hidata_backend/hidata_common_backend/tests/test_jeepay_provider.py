"""Offline Jeepay website and QR requests, signed responses and form notifications."""
from dataclasses import replace
import json

import httpx
import pytest

from applications.hidata_backend.hidata_common_backend.src.provider.payment.jeepay import (
    JeepayClient, JeepayConfig, JeepayError, sign_fields,
)


SECRET = "offline-app-secret"
CONFIG = JeepayConfig(
    True, "https://gateway.test", "M0001", "APP01", SECRET,
    ("ALI_QR", "WX_NATIVE"), "https://merchant.test",
)
PC_CONFIG = replace(CONFIG, way_codes=("ALI_PC", "WX_NATIVE"))
CREATE = {
    "mch_order_no": "PY12", "amount": 1299, "subject": "积分充值", "body": "1299 积分",
    "way_code": "ALI_QR",
}
DATA = {
    "mchOrderNo": "PY12", "payOrderId": "P1234", "mchNo": "M0001", "appId": "APP01",
    "wayCode": "ALI_QR", "currency": "cny", "amount": 1299, "state": 2,
    "createdAt": 1734567890123, "successTime": 1734567987654, "ifCode": "alipay",
    "subject": "积分充值", "body": "1299 积分", "extParam": "", "newField": "扩展字段",
}


def signed_response(data):
    return {"code": 0, "data": data, "sign": sign_fields(data, SECRET)}


@pytest.fixture
def gateway(monkeypatch):
    sent = []
    response = {}

    def post(url, **kwargs):
        sent.append((url, kwargs))
        return httpx.Response(200, request=httpx.Request("POST", url), json=response)

    monkeypatch.setattr(httpx, "post", post)
    return JeepayClient(CONFIG), sent, response


def test_configuration_is_opt_in_and_does_not_expose_secret(monkeypatch):
    for key, value in {
        "JEEPAY_ENABLED": "false", "JEEPAY_BASE_URL": "https://gateway.test/",
        "JEEPAY_MCH_NO": "M0001", "JEEPAY_APP_ID": "APP01", "JEEPAY_APP_SECRET": SECRET,
        "JEEPAY_WAY_CODES": "ALI_QR, WX_NATIVE,ALI_QR", "PAYMENT_PUBLIC_BASE_URL": "https://merchant.test/",
    }.items():
        monkeypatch.setenv(key, value)
    assert not JeepayConfig.load().ready
    with pytest.raises(JeepayError):
        JeepayClient()
    monkeypatch.setenv("JEEPAY_ENABLED", "true")
    config = JeepayConfig.load()
    assert config == CONFIG and config.ready and SECRET not in repr(config)
    assert config.notify_url == "https://merchant.test/api/orders/payments/notify/jeepay"
    for broken in (
        {"app_secret": ""}, {"app_id": ""}, {"mch_no": ""}, {"way_codes": ()},
        {"way_codes": ("ALI_URL",)}, {"public_base_url": "http://merchant.test"},
        {"base_url": "https://user@gateway.test"}, {"base_url": "https://gateway.test/api/pay/unifiedOrder"},
        {"base_url": "https://gateway.test?other=1"}, {"base_url": "http://gateway.test"},
    ):
        with pytest.raises(JeepayError):
            JeepayClient(replace(config, **broken))


def test_signing_preserves_zero_utf8_and_unknown_fields_but_omits_sign_and_empty_fields():
    fields = {"currency": "cny", "sign": "ignored", "amount": 0, "body": "",
              "absent": None, "extParam": "来自网页", "wayCode": "WX_NATIVE"}
    # UTF-8 of amount=0&currency=cny&extParam=来自网页&wayCode=WX_NATIVE&key=offline-app-secret
    assert sign_fields(fields, SECRET) == "6CCECBDB4F060C24385151072E295A83"


@pytest.mark.parametrize(("way", "qr"), [
    ("ALI_QR", "https://qr.alipay.com/offline"),
    ("WX_NATIVE", "weixin://wxpay/bizpayurl?pr=offline"),
])
def test_qr_order_is_signed_in_fen_and_uses_notify_url(gateway, way, qr):
    client, sent, response = gateway
    response.update(signed_response({
        "orderState": 1, "payOrderId": "P1234", "mchOrderNo": "PY12",
        "payDataType": "codeUrl", "payData": qr,
    }))
    result = client.create_order(**{**CREATE, "way_code": way}, client_ip="192.0.2.3")
    assert result == response["data"]
    (url, request), = sent
    assert url == "https://gateway.test/api/pay/unifiedOrder"
    assert not request["follow_redirects"] and not request["trust_env"]
    fields = request["json"]
    assert len(str(fields["reqTime"])) == 13
    assert fields["amount"] == 1299 and fields["currency"] == "cny"
    assert fields["clientIp"] == "192.0.2.3" and fields["expiredTime"] == 900
    assert fields["mchOrderNo"] == "PY12" and fields["wayCode"] == way
    assert fields["subject"] == "积分充值" and fields["body"] == "1299 积分"
    assert fields["mchNo"] == "M0001" and fields["appId"] == "APP01"
    assert fields["notifyUrl"] == CONFIG.notify_url and fields["version"] == "1.0"
    assert json.loads(fields["channelExtra"]) == {"payDataType": "codeUrl"}
    assert "returnUrl" not in fields
    assert fields["signType"] == "MD5" and fields["sign"] == sign_fields(fields, SECRET)
    assert SECRET not in json.dumps(fields)


@pytest.mark.parametrize("pay_type", ["payUrl", "payurl"])
@pytest.mark.parametrize("pay_url", [
    "https://openapi.alipay.com/gateway.do?sign=abc%3D&body=" + "x" * 2400,
    "https://cashier.alipay.com/pay?order=demo",
    "https://excashier.alipay.com/pay?order=demo",
    "https://gateway.test/pay/redirect/123",
])
def test_website_order_signs_payment_return_and_notify_urls(gateway, pay_url, pay_type):
    _, sent, response = gateway
    response.update(signed_response({
        "orderState": 1, "payOrderId": "P1234", "mchOrderNo": "PY12",
        "payDataType": pay_type, "payData": pay_url,
    }))
    result = JeepayClient(PC_CONFIG).create_order(**{**CREATE, "way_code": "ALI_PC"})
    assert result["payData"] == pay_url
    assert result["payDataType"] == pay_type
    (_, request), = sent
    fields = request["json"]
    assert fields["wayCode"] == "ALI_PC" and fields["amount"] == 1299
    assert fields["returnUrl"] == "https://merchant.test/payment/result?payment_no=PY12"
    assert fields["notifyUrl"] == PC_CONFIG.notify_url
    assert json.loads(fields["channelExtra"]) == {"payDataType": "payUrl"}
    assert fields["sign"] == sign_fields(fields, SECRET)


@pytest.mark.parametrize("changed", [
    {"payDataType": "form"}, {"payDataType": "codeUrl"}, {"payDataType": "PAYURL"},
    {"payData": "<form action='https://openapi.alipay.com'></form>"},
    {"payData": "https://openapi.alipay.com.invalid/gateway.do"},
    {"payData": "https://x@gateway.test/pay"}, {"payData": "https://gateway.test:8080/pay"},
    {"payData": "https://openapi.alipay.com:444/pay"}, {"payData": "https://openapi.alipay.com:bad/pay"},
    {"payData": "https://evil.test\\@openapi.alipay.com/gateway.do"},
    {"payData": "https://gateway.test/pay\n"}, {"payData": "https://gateway.test/pay\x00"},
    {"payData": "https://gateway.test/pay x"}, {"payData": "http://openapi.alipay.com/"},
    {"payData": "//openapi.alipay.com"}, {"payData": "javascript:alert(1)"},
    {"payData": "https://gateway.test/" + "x" * 16384}, {"payData": None},
])
def test_invalid_pc_redirect_never_reaches_the_browser_even_when_signed(gateway, changed):
    _, _, response = gateway
    response.update(signed_response({
        "orderState": 1, "payOrderId": "P1234", "mchOrderNo": "PY12",
        "payDataType": "payUrl", "payData": "https://openapi.alipay.com/gateway.do", **changed,
    }))
    with pytest.raises(JeepayError, match="支付宝收银台地址无效"):
        JeepayClient(PC_CONFIG).create_order(**{**CREATE, "way_code": "ALI_PC"})


@pytest.mark.parametrize("overrides", [
    {"amount": 12.99}, {"amount": True}, {"amount": 0}, {"amount": "123"},
    {"way_code": "ALI_BAR"}, {"mch_order_no": "A" * 31}, {"mch_order_no": "PY12&foo"},
])
def test_invalid_order_never_sent(gateway, overrides):
    client, sent, _ = gateway
    with pytest.raises(JeepayError):
        client.create_order(**{**CREATE, **overrides})
    assert sent == []


@pytest.mark.parametrize("changed", [
    {"mchOrderNo": "PY13"}, {"wayCode": "WX_NATIVE"}, {"appId": "APP02"},
    {"amount": 9}, {"payDataType": "form"}, {"payData": "javascript:bad()"},
    {"payOrderId": ""}, {"orderState": 7},
])
def test_invalid_create_response_rejected_even_if_signed(gateway, changed):
    client, _, response = gateway
    response.update(signed_response({
        "orderState": 1, "mchOrderNo": "PY12", "payOrderId": "P1234",
        "payDataType": "codeUrl", "payData": "https://qr.alipay.com/offline", **changed,
    }))
    with pytest.raises(JeepayError):
        client.create_order(**CREATE)


@pytest.mark.parametrize("state", range(7))
def test_query_envelope_validates_data_and_preserves_all_documented_states(gateway, state):
    client, sent, response = gateway
    response.update(signed_response({**DATA, "state": state}))
    assert client.query_order("PY12") == response["data"]
    (url, kwargs), = sent
    assert url == "https://gateway.test/api/pay/query"
    fields = kwargs["json"]
    assert fields["mchOrderNo"] == "PY12" and fields["sign"] == sign_fields(fields, SECRET)
    assert "payOrderId" not in fields and "amount" not in fields


@pytest.mark.parametrize("changed", [
    {"mchOrderNo": "PY13"}, {"appId": "APP02"}, {"mchNo": "M0002"}, {"amount": 0},
    {"state": False}, {"state": "2.0"}, {"wayCode": "ALI_PC"}, {"currency": "USD"},
])
def test_query_rejects_mismatched_signed_data(gateway, changed):
    client, _, response = gateway
    with pytest.raises(JeepayError):
        response.update(signed_response({**DATA, **changed}))
        client.query_order("PY12")


def test_query_rejects_missing_signatures_tamper_and_business_failures(gateway):
    client, _, response = gateway
    response.update(signed_response(DATA.copy()))
    response["data"]["newField"] = "altered"
    with pytest.raises(JeepayError):
        client.query_order("PY12")
    response.pop("sign")
    with pytest.raises(JeepayError):
        client.query_order("PY12")
    response.update(code=500, msg="private info")
    with pytest.raises(JeepayError) as error:
        client.query_order("PY12")
    assert "private info" not in str(error.value)


def test_timeout_is_not_retried_and_does_not_disclose_details(monkeypatch):
    attempts = []

    def post(*args, **kwargs):
        attempts.append(1)
        raise httpx.TimeoutException(SECRET)

    monkeypatch.setattr(httpx, "post", post)
    with pytest.raises(JeepayError) as error:
        JeepayClient(CONFIG).create_order(**CREATE)
    assert len(attempts) == 1 and SECRET not in str(error.value)


def test_notification_signed_form_fields_are_normalized_after_verification():
    fields = {k: str(v) for k, v in DATA.items()}
    fields["reqTime"] = "1734567987700"
    fields["sign"] = sign_fields(fields, SECRET)
    status = JeepayClient(CONFIG).verify_notification(fields)
    assert status["amount"] == 1299 and status["state"] == 2
    assert "sign" not in status and status["payOrderId"] == "P1234"
    for change in ({"newField": "changed"}, {"amount": "1"}, {"sign": ""}, {"sign": "字" * 32}):
        with pytest.raises(JeepayError):
            JeepayClient(CONFIG).verify_notification({**fields, **change})


@pytest.mark.parametrize("changed", [
    {"amount": "12.99"}, {"amount": "01299"}, {"state": 1}, {"state": 5}, {"wayCode": "ALI_PC"},
    {"appId": "other"}, {"mchNo": "different"}, {"currency": "USD"}, {"payOrderId": ""},
    {"reqTime": "123"},
])
def test_rejects_inconsistent_or_unpaid_notifications_even_if_signed(changed):
    payload = {**DATA, **changed}
    with pytest.raises(JeepayError):
        JeepayClient(CONFIG).verify_notification({**payload, "sign": sign_fields(payload, SECRET)})
