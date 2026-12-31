"""Cookie login, signed gateway responses, callback races and actual wallet writes (offline)."""
from time import time_ns
from urllib.parse import urlencode

import httpx
import pytest
from django.db import connection
from django.utils import timezone
from fastapi import FastAPI
from fastapi.testclient import TestClient

from applications.hidata_backend.hidata_common_backend.tests.test_app_password_auth import (
    browser, SIGNUP, CREDENTIALS,
)
from applications.hidata_backend.hidata_common_backend.tests.test_jeepay_provider import (
    CONFIG, PC_CONFIG, signed_response, SECRET,
)
from applications.hidata_backend.hidata_common_backend.src.controller.jeepay_controller import jeepay_router
from applications.hidata_backend.hidata_common_backend.src.controller.orders_controller import orders_router
from applications.hidata_backend.hidata_common_backend.src.main import app
from applications.hidata_backend.hidata_common_backend.src.middleware.security import SecurityMiddleware
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    Order, Payment, PointTransaction, UserPointAccount,
)
from applications.hidata_backend.hidata_common_backend.src.provider.payment.jeepay import JeepayConfig, sign_fields
from applications.hidata_backend.hidata_common_backend.src.utils.redis_util import redis_util

BASE = "/api/orders"
NOTIFY = BASE + "/payments/notify/jeepay"
TOPUP = {"order_type": "point_recharge", "recharge_amount": "1.27", "recharge_package": "standard"}
FORM = {"content-type": "application/x-www-form-urlencoded"}
PC_URL = "https://openapi.alipay.com/gateway.do?test=" + "a" * 2600


@pytest.fixture
def checkout(browser, monkeypatch):
    with connection.schema_editor() as editor:
        for model in (Order, Payment, PointTransaction):
            monkeypatch.setattr(model._meta, "db_table", model._meta.db_table.split(".")[-1].strip('"'))
            editor.create_model(model)
    monkeypatch.setattr(JeepayConfig, "load", lambda: CONFIG)
    monkeypatch.setattr(redis_util, "acquire_lock", lambda **kw: "local")
    monkeypatch.setattr(redis_util, "release_lock", lambda **kw: None)
    assert browser.post(SIGNUP, json=CREDENTIALS).status_code == 200
    api = FastAPI(exception_handlers=app.exception_handlers)
    api.add_middleware(SecurityMiddleware)
    api.include_router(jeepay_router)
    api.include_router(orders_router)
    with TestClient(api, base_url="https://offline.test") as client:
        client.cookies.update(browser.cookies)
        client.headers["X-CSRF-Token"] = browser.cookies["csrf_token"]
        client.headers["Idempotency-Key"] = "jeepay-offline-001"
        yield client


def signed_form(number, **changes):
    now = time_ns() // 1_000_000
    fields = dict(mchOrderNo=number, payOrderId="P111", mchNo=CONFIG.mch_no, appId=CONFIG.app_id,
                  wayCode="ALI_QR", amount=127, state=2, currency="cny", successTime=now,
                  reqTime=now, extParam="测试 扩展", ifCode="alipay")
    fields.update(changes)
    return {**fields, "sign": sign_fields(fields, SECRET)}


def create(client):
    order = client.post(BASE, json=TOPUP)
    assert order.status_code == 201, order.text
    data = order.json()
    assert data["grant_points"] == 127
    assert client.post(BASE, json=TOPUP).json()["order_no"] == data["order_no"]
    assert client.post(BASE, json={**TOPUP, "recharge_amount": "1.28"}).status_code == 409
    assert client.get(BASE).json()["total"] == 1
    assert client.get(BASE + "/" + data["order_no"]).json()["status"] == "pending"
    return BASE + "/" + data["order_no"] + "/payments"


@pytest.mark.parametrize(("gateway_reply", "failure"), [
    ({"code": 9999, "msg": "验签失败"}, "JEEPAY_SIGNATURE_REJECTED"),
    ({"code": 9999, "msg": "商户应用不支持该支付方式"}, "JEEPAY_WAY_UNAVAILABLE"),
    ({"code": 9999, "msg": "系统异常"}, None),
    ({"code": 9999, "msg": "验签失败", "data": {"payOrderId": "P111"}}, None),
    ({"code": 9999, "msg": "商户应用不支持该支付方式", "data": {"payOrderId": "P111"}}, None),
    ({"code": 0, "data": {"payOrderId": "P111"}, "sign": "invalid"}, None),
])
def test_only_definitive_create_rejection_ends_attempt(checkout, monkeypatch, gateway_reply, failure):
    url = create(checkout)
    calls = []

    def reject(endpoint, **kwargs):
        calls.append(endpoint)
        return httpx.Response(200, request=httpx.Request("POST", endpoint), json=gateway_reply)

    monkeypatch.setattr(httpx, "post", reject)
    for _ in range(2):
        result = checkout.post(url, json={"channel": "alipay"}).json()
        assert result["payment"]["status"] == ("failed" if failure else "processing")
        assert not result["client_payload"]
    payment = Payment.objects.get()
    assert len(calls) == 1 and not payment.third_party_trade_no
    assert payment.failure_code == failure
    assert not PointTransaction.objects.exists() and UserPointAccount.objects.get().balance == 0


@pytest.mark.parametrize(("way", "channel", "link", "payload"), [
    ("ALI_PC", "alipay", PC_URL, {"type": "jeepay_redirect", "pay_url": PC_URL}),
    ("WX_NATIVE", "wechat_pay", "weixin://wxpay/bizpayurl?pr=test",
     {"type": "jeepay_qr", "code_url": "weixin://wxpay/bizpayurl?pr=test"}),
    ("ALI_QR", "alipay", "https://qr.alipay.com/test",
     {"type": "jeepay_qr", "code_url": "https://qr.alipay.com/test"}),
], ids=["alipay-pc", "wechat-qr", "legacy-alipay-qr"])
def test_pc_migration_pins_original_way_and_credits_once(checkout, monkeypatch, way, channel, link, payload):
    config = CONFIG if way == "ALI_QR" else PC_CONFIG
    monkeypatch.setattr(JeepayConfig, "load", lambda: config)
    assert checkout.get(BASE + "/payments/channels").json()["items"] == ["alipay", "wechat_pay"]
    url = create(checkout)
    calls = []

    def gateway(endpoint, *, json, **kwargs):
        calls.append(endpoint)
        number = json["mchOrderNo"]
        if endpoint.endswith("/unifiedOrder"):
            assert json["wayCode"] == way
            data = dict(orderState=1, payOrderId="P111", mchOrderNo=number,
                        payDataType="payurl" if way == "ALI_PC" else "codeUrl", payData=link)
        else:
            assert endpoint.endswith("/query")
            data = signed_form(number, wayCode=way, successTime=paid_at)
            del data["sign"]
        return httpx.Response(200, request=httpx.Request("POST", endpoint), json=signed_response(data))

    monkeypatch.setattr(httpx, "post", gateway)
    result = checkout.post(url, json={"channel": channel}).json()
    number = result["payment"]["payment_no"]
    assert result["client_payload"] == payload
    assert Payment.objects.get().metadata["way_code"] == way
    config = PC_CONFIG
    assert checkout.post(url, json={"channel": channel}).json()["client_payload"] == payload
    assert len(calls) == 1
    wrong = "ALI_PC" if way == "ALI_QR" else "ALI_QR"
    assert checkout.post(NOTIFY, data=signed_form(number, wayCode=wrong)).text == "fail"
    assert not PointTransaction.objects.exists()
    # The payment completed before expiry, but the signed query arrived afterwards.
    paid_at = time_ns() // 1_000_000
    Order.objects.update(expired_at=timezone.now())
    assert checkout.post(url, json={"channel": channel}).status_code == 409
    assert len(calls) == 1
    result = checkout.post(BASE + "/payments/" + number + "/sync")
    assert result.json()["settlement_status"] == "credited"
    assert checkout.post(NOTIFY, data=signed_form(number, wayCode=way, successTime=paid_at)).text == "success"
    assert UserPointAccount.objects.get().balance == PointTransaction.objects.get().change_amount == 127


@pytest.mark.parametrize("variant", ["notify", "lost-response", "query", "query-wrong-amount", "early-notify"])
def test_end_to_end_checkout(checkout, monkeypatch, variant):
    client = checkout
    assert client.get(BASE + "/payments/channels").json() == {"items": ["alipay", "wechat_pay"]}
    assert client.get(BASE + "/payments/config/status").json()["recharge_only"]
    url = create(client)
    calls = []
    with TestClient(client.app, base_url="https://offline.test") as gateway:
        def post(endpoint, *, json, **kwargs):
            calls.append(endpoint)
            assert sign_fields(json, SECRET) == json["sign"]
            number = json["mchOrderNo"]
            assert len(number) <= 30 and number.startswith("PY")
            if endpoint.endswith("/unifiedOrder"):
                assert json["amount"] == 127 and json["wayCode"] == "ALI_QR"
                assert json["notifyUrl"] == CONFIG.notify_url
                if variant == "lost-response":
                    raise httpx.ReadTimeout("offline")
                if variant == "early-notify":
                    assert gateway.post(NOTIFY, data=signed_form(number)).text == "success"
                result = dict(orderState=1, payOrderId="P111", mchOrderNo=number,
                              payDataType="codeUrl", payData="https://qr.alipay.com/abc")
            else:
                assert endpoint.endswith("/query")
                result = signed_form(number, amount=999 if variant == "query-wrong-amount" else 127)
                del result["sign"]
            return httpx.Response(200, request=httpx.Request("POST", endpoint), json=signed_response(result))

        monkeypatch.setattr(httpx, "post", post)
        charge = {"channel": "alipay"}
        response = client.post(url, json=charge)
        assert response.status_code == 200, response.text
        content = response.json()
        num = content["payment"]["payment_no"]
        if variant in {"lost-response", "early-notify"}:
            assert not content["client_payload"]
        else:
            assert content["client_payload"] == {"type": "jeepay_qr", "code_url": "https://qr.alipay.com/abc"}
        assert client.post(url, json=charge).json()["payment"]["payment_no"] == num
        assert client.post(url, json={"channel": "wechat_pay"}).status_code == 409
        assert len(calls) == Payment.objects.count() == 1
        path = BASE + "/payments/" + num
        assert gateway.post(path + "/sync").status_code == 401
        if variant in {"lost-response", "query", "query-wrong-amount"}:
            result = client.post(path + "/sync")
            if variant == "query-wrong-amount":
                assert result.status_code == 409
                assert not PointTransaction.objects.exists()
            else:
                assert result.json()["settlement_status"] == "credited"
            assert len(calls) == 2
        for _ in range(2):
            ack = gateway.post(NOTIFY, data=signed_form(num))
            assert ack.status_code == 200 and ack.content == b"success"
        assert client.get(path + "/status").json()["credited_points"] == 127
        assert client.post(path + "/sync").json()["balance"] == 127
        assert client.get(BASE).json()["items"][0]["status"] == "paid"
        assert UserPointAccount.objects.get().balance == PointTransaction.objects.get().change_amount == 127
        assert Payment.objects.get().third_party_trade_no == "P111"


def test_reject_mismatched_transactions_and_nonstandard_recharge(checkout, monkeypatch):
    client = checkout
    for invalid in ({"recharge_package": "bonus"}, {"coupon_id": 1}, {"recharge_amount": "21474836.48"}):
        assert client.post(BASE, json={**TOPUP, **invalid}).status_code == 422
    assert client.post(BASE, json={"order_type": "plan_purchase", "plan_code": "paid"}).status_code == 422
    assert not Order.objects.exists()
    url = create(client)
    assert client.post(url, json={"channel": "mock"}).status_code == 422

    def create_qr(endpoint, *, json, **kwargs):
        data = dict(orderState=1, payOrderId="P111", mchOrderNo=json["mchOrderNo"],
                    payDataType="codeUrl", payData="https://qr.alipay.com/abc")
        return httpx.Response(200, request=httpx.Request("POST", endpoint), json=signed_response(data))

    monkeypatch.setattr(httpx, "post", create_qr)
    number = client.post(url, json={"channel": "alipay"}).json()["payment"]["payment_no"]
    for changes in ({"amount": 1}, {"mchNo": "wrong"}, {"appId": "wrong"}, {"wayCode": "WX_NATIVE"},
                    {"state": 1}, {"payOrderId": "P222"}, {"currency": "usd"}, {"successTime": "junk"}):
        assert client.post(NOTIFY, data=signed_form(number, **changes)).content == b"fail"
    good = signed_form(number)
    assert client.post(NOTIFY, data={**good, "amount": 99}).status_code == 400
    assert client.post(NOTIFY, json=good).status_code == 400
    assert client.post(NOTIFY, content=urlencode(good)+"&amount=127", headers=FORM).status_code == 400
    assert client.post(NOTIFY, content=b"a=" + 17000*b"b", headers=FORM).status_code == 400
    assert not PointTransaction.objects.exists() and UserPointAccount.objects.get().balance == 0
    assert Payment.objects.get().status == "processing" and Order.objects.get().status == "pending"
