"""Jeepay v1 merchant API for website and QR checkout. Amounts are integer fen."""
from collections.abc import Mapping
from dataclasses import dataclass, field
import hashlib
import hmac
from ipaddress import IPv4Address
import re
import time
from urllib.parse import urlsplit

import httpx

from ...config.settings import _get_config
from .payment_errors import PaymentClientError


class JeepayError(PaymentClientError):
    """A sanitized error. Never include upstream messages, signatures or QR codes."""


class JeepayOrderRejected(JeepayError):
    """The gateway explicitly rejected a request before creating a payment."""


class JeepaySignatureRejected(JeepayOrderRejected):
    """The gateway explicitly refused to authenticate a new order request."""

    def __init__(self):
        super().__init__("支付网关拒绝了下单请求，请联系管理员核对配置", "JEEPAY_SIGNATURE_REJECTED")


def _setting(key: str) -> str:
    return (_get_config(key) or "").strip()


def _https_origin(value: str) -> bool:
    try:
        url = urlsplit(value)
        return bool(url.scheme == "https" and url.hostname and url.username is None
                    and url.port != 0 and not url.path and not url.query and not url.fragment
                    and not re.search(r"[\\\s?#]", value))
    except ValueError:
        return False


def _trusted_pay_url(value: object, gateway: str) -> bool:
    # Only pass a signed checkout URL to the browser, never HTML or arbitrary origins.
    if (not isinstance(value, str) or not value.startswith("https://") or len(value) > 16384
            or re.search(r"[\x00-\x20\x7f\\\s]", value)):
        return False
    try:
        url = urlsplit(value)
        origin = urlsplit(gateway)
        if url.username is not None or not url.hostname or not url.netloc.isascii():
            return False
        if url.hostname == origin.hostname and url.port == origin.port:
            return True
        return url.port in (None, 443) and url.hostname in {
            "openapi.alipay.com", "cashier.alipay.com", "excashier.alipay.com",
        }
    except ValueError:
        return False


@dataclass(frozen=True)
class JeepayConfig:
    enabled: bool
    base_url: str
    mch_no: str
    app_id: str
    app_secret: str = field(repr=False)
    way_codes: tuple[str, ...]
    public_base_url: str

    @classmethod
    def load(cls):
        codes = _setting("JEEPAY_WAY_CODES").split(",")
        return cls(
            enabled=_setting("JEEPAY_ENABLED").lower() in {"1", "true", "yes", "on"},
            base_url=_setting("JEEPAY_BASE_URL").rstrip("/"),
            mch_no=_setting("JEEPAY_MCH_NO"),
            app_id=_setting("JEEPAY_APP_ID"),
            app_secret=_setting("JEEPAY_APP_SECRET"),
            way_codes=tuple(dict.fromkeys(code.strip() for code in codes if code.strip())),
            public_base_url=_setting("PAYMENT_PUBLIC_BASE_URL").rstrip("/"),
        )

    @property
    def notify_url(self) -> str:
        return self.public_base_url + "/api/orders/payments/notify/jeepay"

    def return_url(self, payment_no: str) -> str:
        return self.public_base_url + "/payment/result?payment_no=" + _order_id(payment_no)

    @property
    def ready(self) -> bool:
        return bool(
            self.enabled and self.app_secret and self.way_codes
            and set(self.way_codes) <= {"ALI_PC", "ALI_QR", "WX_NATIVE"}
            and re.fullmatch(r"[A-Za-z0-9_-]{1,30}", self.mch_no)
            and re.fullmatch(r"[A-Za-z0-9_-]{1,24}", self.app_id)
            and _https_origin(self.base_url) and _https_origin(self.public_base_url)
            and len(self.notify_url) <= 128
            and ("ALI_PC" not in self.way_codes or len(self.return_url("0" * 30)) <= 128)
        )


def sign_fields(fields: Mapping[str, object], app_secret: str) -> str:
    """Jeepay api_rule signs the decoded field values, including unknown fields."""
    items = []
    for name in sorted(fields):
        value = fields[name]
        if name == "sign" or value is None or value == "":
            continue
        if type(value) not in (int, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
            raise JeepayError("支付字段格式无效")
        items.append(f"{name}={value}")
    canonical = "&".join(items) + "&key=" + app_secret
    return hashlib.md5(canonical.encode("utf-8")).hexdigest().upper()


def _verify(fields, signature, secret):
    if (not isinstance(signature, str) or not re.fullmatch("[0-9A-F]{32}", signature)
            or not hmac.compare_digest(signature, sign_fields(fields, secret))):
        raise JeepayError("支付签名校验失败")


def _unique_fields(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise JeepayError("支付字段重复")
        result[name] = value
    return result


def _order_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,30}", value):
        raise JeepayError("支付订单号无效")
    return value


def _integer(value, minimum, maximum):
    if isinstance(value, str) and re.fullmatch(r"0|[1-9][0-9]{0,12}", value):
        value = int(value)
    if type(value) is not int or not minimum <= value <= maximum:
        raise JeepayError("支付数值无效")
    return value


class JeepayClient:
    def __init__(self, config: JeepayConfig | None = None):
        self.config = config or JeepayConfig.load()
        if not self.config.ready:
            raise JeepayError("支付渠道暂未开放", status_code=503)

    def _post(self, operation: str, mch_order_no: str, **extra) -> dict:
        request = {
            "mchNo": self.config.mch_no, "appId": self.config.app_id,
            "mchOrderNo": _order_id(mch_order_no), "reqTime": time.time_ns() // 1_000_000,
            "version": "1.0", "signType": "MD5", **extra,
        }
        request["sign"] = sign_fields(request, self.config.app_secret)
        # Never repeat an ambiguous create. Reconcile by the same merchant order ID.
        try:
            response = httpx.post(
                f"{self.config.base_url}/api/pay/{operation}", json=request,
                timeout=httpx.Timeout(10, connect=3), follow_redirects=False, trust_env=False,
            )
            response.raise_for_status()
            result = response.json(object_pairs_hook=_unique_fields)
        except (httpx.HTTPError, ValueError, RecursionError):
            raise JeepayError("支付网关暂未返回有效结果，请查询订单状态") from None
        # 9999 also covers indeterminate server errors. Only an explicit pre-order
        # rejection without order data is terminal. A bad response signature is not.
        if (operation == "unifiedOrder" and isinstance(result, dict)
                and type(result.get("code")) is int and result["code"] == 9999
                and result.get("data") is None):
            if result.get("msg") == "验签失败":
                raise JeepaySignatureRejected()
            if result.get("msg") == "商户应用不支持该支付方式":
                raise JeepayOrderRejected("当前支付方式不可用，请选择其他方式", "JEEPAY_WAY_UNAVAILABLE")
        if (not isinstance(result, dict) or type(result.get("code")) is not int
                or result["code"] != 0 or not isinstance(result.get("data"), dict)):
            raise JeepayError("支付网关未确认请求")
        data = result["data"]
        _verify(data, result.get("sign"), self.config.app_secret)
        if data.get("mchOrderNo") != mch_order_no:
            raise JeepayError("支付订单号不匹配")
        _order_id(data.get("payOrderId"))
        return data

    def create_order(
        self, *, mch_order_no: str, way_code: str, amount: int, subject: str, body: str,
        expired_time: int = 900, client_ip: str | None = None,
    ) -> dict:
        if (way_code not in self.config.way_codes or type(amount) is not int
                or not 1 <= amount <= 2_147_483_647 or type(expired_time) is not int
                or expired_time < 1 or not 1 <= len(subject) <= 64 or not 1 <= len(body) <= 256):
            raise JeepayError("支付请求参数无效")
        optional = {}
        website = way_code == "ALI_PC"
        if website:
            optional["returnUrl"] = self.config.return_url(mch_order_no)
        if client_ip:
            try:
                optional["clientIp"] = str(IPv4Address(client_ip))
            except ValueError:
                pass  # The optional clientIp accepts only IPv4.
        data = self._post(
            "unifiedOrder", mch_order_no, wayCode=way_code, amount=amount, currency="cny",
            subject=subject, body=body, expiredTime=expired_time, notifyUrl=self.config.notify_url,
            channelExtra='{"payDataType":"payUrl"}' if website else '{"payDataType":"codeUrl"}',
            **optional,
        )
        # Unified order normally returns only the two IDs, orderState and payment data.
        for key, expected in (("mchNo", self.config.mch_no), ("appId", self.config.app_id),
                              ("wayCode", way_code), ("amount", amount)):
            if key in data and str(data[key]) != str(expected):
                raise JeepayError("支付网关返回的订单信息不匹配")
        if "currency" in data and str(data["currency"]).lower() != "cny":
            raise JeepayError("支付币种不匹配")
        state = _integer(data.get("orderState"), 0, 6)
        if state in (0, 1):
            payload = data.get("payData")
            if website:
                # The live gateway signs "payurl" while the API guide spells it "payUrl".
                if (data.get("payDataType") not in ("payUrl", "payurl")
                        or not _trusted_pay_url(payload, self.config.base_url)):
                    raise JeepayError("支付宝收银台地址无效")
            elif (data.get("payDataType") != "codeUrl" or not isinstance(payload, str)
                    or not re.fullmatch(r"(?:https://|weixin://)[^\s\\]{1,2048}", payload)):
                raise JeepayError("支付二维码无效")
        # Even state 2 here requires a signed query or notification before crediting.
        return {**data, "orderState": state}

    def _order_status(self, data: Mapping[str, object]) -> dict:
        # Existing QR orders can still settle after moving to PC. The service also
        # compares the exact way against the immutable local payment before crediting.
        old_qr = data.get("wayCode") == "ALI_QR" and "ALI_PC" in self.config.way_codes
        if (data.get("mchNo") != self.config.mch_no or data.get("appId") != self.config.app_id
                or (data.get("wayCode") not in self.config.way_codes and not old_qr)
                or str(data.get("currency")).lower() != "cny"):
            raise JeepayError("支付商户、渠道或币种不匹配")
        _order_id(data.get("mchOrderNo"))
        _order_id(data.get("payOrderId"))
        return {
            **data, "currency": "cny", "amount": _integer(data.get("amount"), 1, 2_147_483_647),
            "state": _integer(data.get("state"), 0, 6),
        }

    def query_order(self, mch_order_no: str) -> dict:
        return self._order_status(self._post("query", mch_order_no))

    def verify_notification(self, payload: Mapping[str, object]) -> dict:
        data = dict(payload)
        signature = data.pop("sign", None)
        _verify(data, signature, self.config.app_secret)
        if "reqTime" in data:
            _integer(data["reqTime"], 1_000_000_000_000, 9_999_999_999_999)
        status = self._order_status(data)
        if status["state"] != 2:
            raise JeepayError("支付尚未成功")
        return status
