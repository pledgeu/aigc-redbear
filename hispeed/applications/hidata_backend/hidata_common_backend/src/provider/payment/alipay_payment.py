import base64
import json
from binascii import Error as BinasciiError
from datetime import datetime
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.provider.payment.payment_errors import (
    PaymentClientError,
)
from applications.hidata_backend.hidata_common_backend.src.schema.payment_schema import (
    PaymentProviderQueryResponseSchema,
    PaymentProviderRequestSchema,
    PaymentProviderResponseSchema,
    PaymentSuccessNotificationSchema,
)


class AlipayNotificationError(ValueError):
    pass


class AlipayPaymentProvider:
    CHANNEL = "alipay"
    TIME_ZONE = ZoneInfo("Asia/Shanghai")
    SUCCESS_TRADE_STATUSES = {"TRADE_SUCCESS", "TRADE_FINISHED"}
    PAGE_PAY_METHOD = "alipay.trade.page.pay"
    PAGE_PAY_PRODUCT_CODE = "FAST_INSTANT_TRADE_PAY"
    QUERY_METHOD = "alipay.trade.query"
    QUERY_RESPONSE_KEY = "alipay_trade_query_response"

    def __init__(self):
        self.app_id = (settings.ALIPAY_APP_ID or "").strip()
        self.private_key = (settings.ALIPAY_PRIVATE_KEY or "").strip()
        self.public_key = (settings.ALIPAY_PUBLIC_KEY or "").strip()
        self.gateway_url = (settings.ALIPAY_GATEWAY_URL or "").strip()
        self.notify_url = (settings.ALIPAY_NOTIFY_URL or "").strip()
        self.return_url = (settings.ALIPAY_RETURN_URL or "").strip()
        self.method = (settings.ALIPAY_METHOD or "").strip()
        self.product_code = (settings.ALIPAY_PRODUCT_CODE or "").strip()

        missing = [
            name
            for name, value in {
                "ALIPAY_APP_ID": self.app_id,
                "ALIPAY_PRIVATE_KEY": self.private_key,
                "ALIPAY_PUBLIC_KEY": self.public_key,
                "ALIPAY_GATEWAY_URL": self.gateway_url,
                "ALIPAY_NOTIFY_URL": self.notify_url,
                "ALIPAY_RETURN_URL": self.return_url,
                "ALIPAY_METHOD": self.method,
                "ALIPAY_PRODUCT_CODE": self.product_code,
            }.items()
            if not value
        ]
        if missing:
            raise PaymentClientError(
                message=f"Alipay configuration is incomplete: {', '.join(missing)}",
                error_code="ALIPAY_CONFIG_INCOMPLETE",
                status_code=500,
            )

        if (
            self.method != self.PAGE_PAY_METHOD
            or self.product_code != self.PAGE_PAY_PRODUCT_CODE
        ):
            raise PaymentClientError(
                message=(
                    "Alipay website checkout requires ALIPAY_METHOD="
                    f"{self.PAGE_PAY_METHOD} and ALIPAY_PRODUCT_CODE="
                    f"{self.PAGE_PAY_PRODUCT_CODE}"
                ),
                error_code="ALIPAY_PAGE_PAY_CONFIG_INVALID",
                status_code=500,
            )

    @property
    def channel(self) -> str:
        return self.CHANNEL

    @staticmethod
    def _format_amount(amount: Decimal) -> str:
        return f"{amount.quantize(Decimal('0.01'))}"

    @staticmethod
    def _normalize_private_key(value: str) -> str:
        value = value.strip().replace("\\n", "\n")
        if "BEGIN" in value:
            return value

        return f"-----BEGIN PRIVATE KEY-----\n{value}\n-----END PRIVATE KEY-----"

    @staticmethod
    def _normalize_public_key(value: str) -> str:
        value = value.strip().replace("\\n", "\n")
        if "BEGIN" in value:
            return value

        return f"-----BEGIN PUBLIC KEY-----\n{value}\n-----END PUBLIC KEY-----"

    def _sign(self, canonical_content: str) -> str:
        private_key = serialization.load_pem_private_key(
            self._normalize_private_key(self.private_key).encode("utf-8"),
            password=None,
        )
        signature = private_key.sign(
            canonical_content.encode("utf-8"),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
        return base64.b64encode(signature).decode("utf-8")

    @staticmethod
    def _canonicalize(
        params: dict[str, Any],
        excluded_keys: frozenset[str] = frozenset({"sign", "sign_type"}),
    ) -> str:
        return "&".join(
            f"{key}={value}"
            for key, value in sorted(params.items())
            if value not in {"", None} and key not in excluded_keys
        )

    def _gateway_url_with_charset(self, charset: str) -> str:
        parsed = urlsplit(self.gateway_url)
        query = dict(parse_qsl(parsed.query, keep_blank_values=True))
        query["charset"] = charset
        return urlunsplit(
            (
                parsed.scheme,
                parsed.netloc,
                parsed.path,
                urlencode(query),
                parsed.fragment,
            )
        )

    def _build_signed_request_params(
        self,
        *,
        method: str,
        biz_content: dict[str, Any],
        notify_url: str | None = None,
        return_url: str | None = None,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {
            "app_id": self.app_id,
            "method": method,
            "format": "JSON",
            "charset": "utf-8",
            "sign_type": "RSA2",
            "timestamp": datetime.now(self.TIME_ZONE).strftime("%Y-%m-%d %H:%M:%S"),
            "version": "1.0",
            "notify_url": notify_url,
            "biz_content": json.dumps(
                biz_content, ensure_ascii=False, separators=(",", ":")
            ),
        }
        if notify_url:
            params["notify_url"] = notify_url
        if return_url:
            params["return_url"] = return_url

        params["sign"] = self._sign(
            self._canonicalize(params, excluded_keys=frozenset({"sign"}))
        )
        return params

    def verify_notification(self, params: dict[str, Any]) -> bool:
        signature = params.get("sign")
        sign_type = str(params.get("sign_type") or "").upper()

        if not isinstance(signature, str) or not signature:
            return False
        if sign_type and sign_type != "RSA2":
            return False

        public_key = serialization.load_pem_public_key(
            self._normalize_public_key(self.public_key).encode("utf-8")
        )
        canonical_content = self._canonicalize(params)

        try:
            public_key.verify(
                base64.b64decode(signature),
                canonical_content.encode("utf-8"),
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
        except (BinasciiError, InvalidSignature, ValueError):
            return False

        return True

    @staticmethod
    def _parse_alipay_datetime(value: str) -> datetime | None:
        value = (value or "").strip()
        if not value:
            return None
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=AlipayPaymentProvider.TIME_ZONE
        )

    @staticmethod
    def _extract_response_sign_content(raw_body: str, response_key: str) -> str:
        marker = f'"{response_key}"'
        marker_index = raw_body.find(marker)
        if marker_index < 0:
            return ""

        colon_index = raw_body.find(":", marker_index + len(marker))
        if colon_index < 0:
            return ""

        value_index = colon_index + 1
        while value_index < len(raw_body) and raw_body[value_index].isspace():
            value_index += 1

        try:
            _, end_offset = json.JSONDecoder().raw_decode(raw_body[value_index:])
        except ValueError:
            return ""

        return raw_body[value_index : value_index + end_offset]

    def verify_gateway_response(
        self, raw_body: str, response_key: str, signature: str
    ) -> bool:
        if not raw_body or not signature:
            return False

        sign_content = self._extract_response_sign_content(raw_body, response_key)
        if not sign_content:
            return False

        public_key = serialization.load_pem_public_key(
            self._normalize_public_key(self.public_key).encode("utf-8")
        )

        try:
            public_key.verify(
                base64.b64decode(signature),
                sign_content.encode("utf-8"),
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
        except (BinasciiError, InvalidSignature, ValueError):
            return False

        return True

    def parse_success_notification(
        self, params: dict[str, Any]
    ) -> PaymentSuccessNotificationSchema:
        if not self.verify_notification(params):
            raise AlipayNotificationError("Alipay notification signature is invalid")

        app_id = str(params.get("app_id") or "").strip()
        if app_id != self.app_id:
            raise AlipayNotificationError("Alipay app_id mismatch")

        trade_status = str(params.get("trade_status") or "").strip().upper()
        if trade_status not in self.SUCCESS_TRADE_STATUSES:
            raise AlipayNotificationError("Alipay trade is not successful")

        payment_no = str(params.get("out_trade_no") or "").strip()
        trade_no = str(params.get("trade_no") or "").strip()
        total_amount = str(params.get("total_amount") or "").strip()

        if not payment_no or not trade_no or not total_amount:
            raise AlipayNotificationError("Alipay notification is incomplete")

        paid_at = None
        gmt_payment = str(params.get("gmt_payment") or "").strip()
        if gmt_payment:
            paid_at = self._parse_alipay_datetime(gmt_payment)

        return PaymentSuccessNotificationSchema(
            channel=self.CHANNEL,
            payment_no=payment_no,
            third_party_trade_no=trade_no,
            amount=Decimal(total_amount),
            currency="CNY",
            paid_at=paid_at,
            provider_request_id=str(params.get("notify_id") or "") or None,
            provider_metadata={
                "app_id": app_id,
                "notify_id": params.get("notify_id"),
                "trade_status": trade_status,
                "buyer_id": params.get("buyer_id"),
                "seller_id": params.get("seller_id"),
                "raw": dict(params),
            },
        )

    def query_payment(self, payment_no: str) -> PaymentProviderQueryResponseSchema:
        payment_no = (payment_no or "").strip()
        if not payment_no:
            raise PaymentClientError(
                message="Alipay payment number cannot be empty",
                error_code="ALIPAY_QUERY_PAYMENT_NO_EMPTY",
                status_code=400,
            )

        signed_params = self._build_signed_request_params(
            method=self.QUERY_METHOD,
            biz_content={"out_trade_no": payment_no},
        )

        try:
            response = httpx.post(
                self.gateway_url,
                data=signed_params,
                headers={
                    "Content-Type": "application/x-www-form-urlencoded;charset=utf-8"
                },
                timeout=10,
            )
            response.raise_for_status()
            payload = response.json()

        except httpx.HTTPError as exc:
            raise PaymentClientError(
                message="Alipay trade query request failed",
                error_code="ALIPAY_TRADE_QUERY_HTTP_FAILED",
                status_code=502,
            ) from exc

        except ValueError as exc:
            raise PaymentClientError(
                message="Alipay trade query returned invalid JSON",
                error_code="ALIPAY_TRADE_QUERY_INVALID_JSON",
                status_code=502,
            ) from exc

        result = payload.get(self.QUERY_RESPONSE_KEY)
        signature = str(payload.get("sign") or "").strip()

        if not isinstance(result, dict):
            raise PaymentClientError(
                message="Alipay trade query response is incomplete",
                error_code="ALIPAY_TRADE_QUERY_RESPONSE_INCOMPLETE",
                status_code=502,
            )

        if not self.verify_gateway_response(
            raw_body=response.text,
            response_key=self.QUERY_RESPONSE_KEY,
            signature=signature,
        ):
            raise PaymentClientError(
                message="Alipay trade query signature is invalid",
                error_code="ALIPAY_TRADE_QUERY_SIGNATURE_INVALID",
                status_code=502,
            )

        code = str(result.get("code") or "").strip()
        trade_status = str(result.get("trade_status") or "").strip().upper()
        provider_metadata = {
            "code": code,
            "msg": result.get("msg"),
            "sub_code": result.get("sub_code"),
            "sub_msg": result.get("sub_msg"),
            "trade_status": trade_status,
            "buyer_logon_id": result.get("buyer_logon_id"),
            "buyer_user_id": result.get("buyer_user_id"),
            "raw": dict(result),
        }

        if code != "10000":
            if str(result.get("sub_code") or "").strip() == "ACQ.TRADE_NOT_EXIST":
                return PaymentProviderQueryResponseSchema(
                    channel=self.CHANNEL,
                    payment_no=payment_no,
                    status="pending",
                    provider_request_id=payment_no,
                    provider_metadata=provider_metadata,
                )

            raise PaymentClientError(
                message=str(result.get("sub_msg") or result.get("msg") or "").strip()
                or "Alipay trade query failed",
                error_code="ALIPAY_TRADE_QUERY_FAILED",
                status_code=502,
            )

        out_trade_no = str(result.get("out_trade_no") or "").strip()
        if out_trade_no != payment_no:
            raise PaymentClientError(
                message="Alipay trade query returned a different out_trade_no",
                error_code="ALIPAY_TRADE_QUERY_PAYMENT_MISMATCH",
                status_code=502,
            )

        status = {
            "WAIT_BUYER_PAY": "pending",
            "TRADE_CLOSED": "closed",
            "TRADE_SUCCESS": "success",
            "TRADE_FINISHED": "success",
        }.get(trade_status, "processing")

        total_amount = str(result.get("total_amount") or "").strip()
        amount = Decimal(total_amount) if total_amount else None
        paid_at = self._parse_alipay_datetime(
            str(
                result.get("send_pay_date")
                or result.get("gmt_payment")
                or result.get("receipt_amount_time")
                or ""
            )
        )

        return PaymentProviderQueryResponseSchema(
            channel=self.CHANNEL,
            payment_no=payment_no,
            status=status,
            third_party_trade_no=str(result.get("trade_no") or "").strip() or None,
            amount=amount,
            currency="CNY",
            paid_at=paid_at,
            provider_request_id=payment_no,
            provider_metadata=provider_metadata,
        )

    def create_payment(
        self, request: PaymentProviderRequestSchema
    ) -> PaymentProviderResponseSchema:
        if request.channel != self.CHANNEL:
            raise PaymentClientError(
                message="Alipay channel mismatch",
                error_code="ALIPAY_CHANNEL_MISMATCH",
                status_code=500,
            )

        biz_content = {
            "out_trade_no": request.payment_no,
            "product_code": self.product_code,
            "total_amount": self._format_amount(request.amount),
            "subject": request.subject[:256],
            "time_expire": request.expired_at.astimezone(self.TIME_ZONE).strftime("%Y-%m-%d %H:%M:%S"),
        }
        notify_url = request.notify_url or self.notify_url
        return_url = request.return_url or self.return_url
        signed_params = self._build_signed_request_params(
            method=self.method,
            biz_content=biz_content,
            notify_url=notify_url,
            return_url=return_url,
        )
        form_params = {
            key: value for key, value in signed_params.items() if key != "charset"
        }

        return PaymentProviderResponseSchema(
            channel=self.CHANNEL,
            status="pending",
            provider_request_id=request.payment_no,
            client_payload={
                "type": "alipay_form",
                "gateway_url": self._gateway_url_with_charset("utf-8"),
                "method": "POST",
                "params": form_params,
                "payment_no": request.payment_no,
                "order_no": request.order_no,
            },
            provider_metadata={
                "method": self.method,
                "product_code": self.product_code,
                "request_charset": "utf-8",
                "gateway_url": self._gateway_url_with_charset("utf-8"),
            },
        )
