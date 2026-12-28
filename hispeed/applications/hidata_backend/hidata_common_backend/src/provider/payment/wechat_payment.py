import base64
import json
import secrets
import time
from binascii import Error as BinasciiError
from datetime import datetime
from decimal import Decimal
from typing import Any
from urllib.parse import quote, urlencode, urljoin
from zoneinfo import ZoneInfo

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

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


class WechatPayNotificationError(ValueError):
    pass


class WechatPayProvider:
    CHANNEL = "wechat_pay"
    SUCCESS_TRADE_STATE = "SUCCESS"
    TRADE_STATE_MAP = {
        "SUCCESS": "success",
        "NOTPAY": "pending",
        "USERPAYING": "pending",
        "ACCEPT": "processing",
        "CLOSED": "closed",
        "REVOKED": "closed",
        "PAYERROR": "failed",
        "REFUND": "processing",
    }

    def __init__(self):
        self.app_id = (settings.WECHAT_PAY_APP_ID or "").strip()
        self.mch_id = (settings.WECHAT_PAY_MCH_ID or "").strip()
        self.serial_no = (settings.WECHAT_PAY_MCH_SERIAL_NO or "").strip()
        self.private_key = (settings.WECHAT_PAY_MCH_PRIVATE_KEY or "").strip()
        self.platform_public_key = (
            getattr(settings, "WECHAT_PAY_PLATFORM_PUBLIC_KEY", "") or ""
        ).strip()
        self.platform_public_key_id = (
            getattr(settings, "WECHAT_PAY_PLATFORM_PUBLIC_KEY_ID", "") or ""
        ).strip()
        self.api_v3_key = (settings.WECHAT_PAY_API_V3_KEY or "").strip()
        self.notify_url = (settings.WECHAT_PAY_NOTIFY_URL or "").strip()
        self.gateway_url = (settings.WECHAT_PAY_GATEWAY_URL or "").strip().rstrip("/")
        self.trade_type = (settings.WECHAT_PAY_TRADE_TYPE or "").strip().upper()

        missing = [
            name
            for name, value in {
                "WECHAT_PAY_APP_ID": self.app_id,
                "WECHAT_PAY_MCH_ID": self.mch_id,
                "WECHAT_PAY_MCH_SERIAL_NO": self.serial_no,
                "WECHAT_PAY_MCH_PRIVATE_KEY": self.private_key,
                "WECHAT_PAY_PLATFORM_PUBLIC_KEY": self.platform_public_key,
                "WECHAT_PAY_PLATFORM_PUBLIC_KEY_ID": self.platform_public_key_id,
                "WECHAT_PAY_API_V3_KEY": self.api_v3_key,
                "WECHAT_PAY_NOTIFY_URL": self.notify_url,
                "WECHAT_PAY_GATEWAY_URL": self.gateway_url,
                "WECHAT_PAY_TRADE_TYPE": self.trade_type,
            }.items()
            if not value
        ]
        if missing:
            raise PaymentClientError(
                message=f"WeChat Pay configuration is incomplete: {', '.join(missing)}",
                error_code="WECHAT_PAY_CONFIG_INCOMPLETE",
                status_code=500,
            )
        if self.trade_type != "NATIVE":
            raise PaymentClientError(
                message="Only WeChat Pay NATIVE trade is enabled in phase 1",
                error_code="WECHAT_PAY_TRADE_TYPE_UNSUPPORTED",
                status_code=500,
            )

    @property
    def channel(self) -> str:
        return self.CHANNEL

    @staticmethod
    def _amount_to_fen(amount: Decimal) -> int:
        return int((amount * Decimal("100")).quantize(Decimal("1")))

    @staticmethod
    def _fen_to_amount(total: int) -> Decimal:
        return (Decimal(total) / Decimal("100")).quantize(Decimal("0.01"))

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

    def _sign(self, message: str) -> str:
        private_key = serialization.load_pem_private_key(
            self._normalize_private_key(self.private_key).encode("utf-8"),
            password=None,
        )
        signature = private_key.sign(
            message.encode("utf-8"),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
        return base64.b64encode(signature).decode("utf-8")

    def _authorization(self, method: str, path: str, body: str) -> str:
        timestamp = str(int(time.time()))
        nonce_str = secrets.token_hex(16)
        message = f"{method}\n{path}\n{timestamp}\n{nonce_str}\n{body}\n"
        signature = self._sign(message)
        return (
            "WECHATPAY2-SHA256-RSA2048 "
            f'mchid="{self.mch_id}",'
            f'nonce_str="{nonce_str}",'
            f'signature="{signature}",'
            f'timestamp="{timestamp}",'
            f'serial_no="{self.serial_no}"'
        )

    def verify_notification_signature(
        self,
        *,
        timestamp: str,
        nonce: str,
        signature: str,
        serial_no: str,
        body: str,
    ) -> bool:
        if not timestamp or not nonce or not signature or not serial_no:
            return False
        if serial_no != self.platform_public_key_id:
            return False

        public_key = serialization.load_pem_public_key(
            self._normalize_public_key(self.platform_public_key).encode("utf-8")
        )
        message = f"{timestamp}\n{nonce}\n{body}\n"

        try:
            public_key.verify(
                base64.b64decode(signature),
                message.encode("utf-8"),
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
        except (BinasciiError, InvalidSignature, ValueError):
            return False

        return True

    def verify_platform_response_signature(
        self,
        *,
        timestamp: str,
        nonce: str,
        signature: str,
        serial_no: str,
        body: str,
    ) -> bool:
        try:
            if abs(time.time() - int(timestamp)) > 300:
                return False
        except (TypeError, ValueError, OverflowError):
            return False
        return self.verify_notification_signature(
            timestamp=timestamp,
            nonce=nonce,
            signature=signature,
            serial_no=serial_no,
            body=body,
        )

    def _decrypt_resource(self, resource: dict[str, Any]) -> dict[str, Any]:
        algorithm = str(resource.get("algorithm") or "").upper()
        if algorithm != "AEAD_AES_256_GCM":
            raise WechatPayNotificationError("WeChat Pay resource algorithm invalid")

        associated_data = str(resource.get("associated_data") or "")
        nonce = str(resource.get("nonce") or "")
        ciphertext = str(resource.get("ciphertext") or "")

        if len(self.api_v3_key.encode("utf-8")) != 32:
            raise WechatPayNotificationError("WeChat Pay API v3 key must be 32 bytes")
        if not nonce or not ciphertext:
            raise WechatPayNotificationError("WeChat Pay resource is incomplete")

        try:
            plaintext = AESGCM(self.api_v3_key.encode("utf-8")).decrypt(
                nonce.encode("utf-8"),
                base64.b64decode(ciphertext),
                associated_data.encode("utf-8"),
            )
        except Exception as exc:
            raise WechatPayNotificationError(
                "WeChat Pay resource decrypt failed"
            ) from exc

        return json.loads(plaintext.decode("utf-8"))

    @staticmethod
    def _parse_success_time(value: str | None):
        if not value:
            return None

        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(
            ZoneInfo("UTC")
        )

    def parse_success_notification(
        self,
        *,
        body: str,
        timestamp: str,
        nonce: str,
        signature: str,
        serial_no: str,
    ) -> PaymentSuccessNotificationSchema:
        if not self.verify_notification_signature(
            timestamp=timestamp,
            nonce=nonce,
            signature=signature,
            serial_no=serial_no,
            body=body,
        ):
            raise WechatPayNotificationError(
                "WeChat Pay notification signature invalid"
            )

        payload = json.loads(body)
        resource = payload.get("resource")
        if not isinstance(resource, dict):
            raise WechatPayNotificationError("WeChat Pay notification missing resource")

        transaction = self._decrypt_resource(resource)

        if transaction.get("appid") != self.app_id:
            raise WechatPayNotificationError("WeChat Pay appid mismatch")
        if transaction.get("mchid") != self.mch_id:
            raise WechatPayNotificationError("WeChat Pay mchid mismatch")
        if (
            str(transaction.get("trade_state") or "").upper()
            != self.SUCCESS_TRADE_STATE
        ):
            raise WechatPayNotificationError("WeChat Pay trade is not successful")

        amount = transaction.get("amount")
        if not isinstance(amount, dict):
            raise WechatPayNotificationError("WeChat Pay transaction missing amount")

        order_total = amount.get("total")
        if type(order_total) is not int or order_total <= 0:
            raise WechatPayNotificationError("WeChat Pay amount is invalid")

        out_trade_no = str(transaction.get("out_trade_no") or "").strip()
        transaction_id = str(transaction.get("transaction_id") or "").strip()
        if not out_trade_no or not transaction_id:
            raise WechatPayNotificationError("WeChat Pay transaction is incomplete")

        return PaymentSuccessNotificationSchema(
            channel=self.CHANNEL,
            payment_no=out_trade_no,
            third_party_trade_no=transaction_id,
            amount=self._fen_to_amount(order_total),
            currency=str(amount.get("currency") or "CNY").upper(),
            paid_at=self._parse_success_time(transaction.get("success_time")),
            provider_request_id=str(payload.get("id") or "") or None,
            provider_metadata={
                "event_type": payload.get("event_type"),
                "summary": payload.get("summary"),
                "trade_state": transaction.get("trade_state"),
                "trade_type": transaction.get("trade_type"),
                "openid": (transaction.get("payer") or {}).get("openid"),
                "raw": payload,
                "transaction": transaction,
            },
        )

    def _build_query_result(
        self, payment_no: str, transaction: dict[str, Any]
    ) -> PaymentProviderQueryResponseSchema:
        trade_state = str(transaction.get("trade_state") or "").strip().upper()
        amount_data = transaction.get("amount")
        if not isinstance(amount_data, dict):
            amount_data = {}

        order_total = amount_data.get("total")
        amount = (
            self._fen_to_amount(order_total) if type(order_total) is int and order_total > 0 else None
        )
        status = self.TRADE_STATE_MAP.get(trade_state, "processing")

        return PaymentProviderQueryResponseSchema(
            channel=self.CHANNEL,
            payment_no=str(transaction.get("out_trade_no") or payment_no).strip(),
            status=status,
            third_party_trade_no=str(transaction.get("transaction_id") or "").strip()
            or None,
            amount=amount,
            currency=str(amount_data.get("currency") or "CNY").upper(),
            paid_at=self._parse_success_time(transaction.get("success_time")),
            provider_request_id=payment_no,
            provider_metadata={
                "appid": transaction.get("appid"),
                "mchid": transaction.get("mchid"),
                "trade_state": trade_state,
                "trade_state_desc": transaction.get("trade_state_desc"),
                "trade_type": transaction.get("trade_type"),
                "openid": (transaction.get("payer") or {}).get("openid"),
                "raw": dict(transaction),
            },
        )

    def query_payment(self, payment_no: str) -> PaymentProviderQueryResponseSchema:
        payment_no = (payment_no or "").strip()
        if not payment_no:
            raise PaymentClientError(
                message="WeChat Pay payment number cannot be empty",
                error_code="WECHAT_PAY_QUERY_PAYMENT_NO_EMPTY",
                status_code=400,
            )

        path = f"/v3/pay/transactions/out-trade-no/{quote(payment_no, safe='')}"
        query = urlencode({"mchid": self.mch_id})
        signed_path = f"{path}?{query}"
        url = urljoin(f"{self.gateway_url}/", path.lstrip("/")) + f"?{query}"

        try:
            response = httpx.get(
                url,
                headers={
                    "Authorization": self._authorization("GET", signed_path, ""),
                    "Accept": "application/json",
                    "User-Agent": "HiSpeed/1.0",
                    "Wechatpay-Serial": self.platform_public_key_id,
                },
                timeout=10,
            )
        except httpx.HTTPError as exc:
            raise PaymentClientError(
                message="WeChat Pay query transaction request failed",
                error_code="WECHAT_PAY_QUERY_REQUEST_FAILED",
                status_code=502,
            ) from exc

        if response.status_code == 404:
            return PaymentProviderQueryResponseSchema(
                channel=self.CHANNEL,
                payment_no=payment_no,
                status="pending",
                provider_request_id=payment_no,
                provider_metadata={
                    "http_status": response.status_code,
                    "raw": response.text[:500],
                },
            )

        if response.status_code >= 400:
            error_code = ""
            error_message = ""
            try:
                error_payload = response.json()
                error_code = str(error_payload.get("code") or "").strip()
                error_message = str(error_payload.get("message") or "").strip()
            except ValueError:
                error_message = response.text[:200].strip()

            detail = ": ".join(part for part in (error_code, error_message) if part)
            raise PaymentClientError(
                message=(
                    "WeChat Pay query transaction was rejected"
                    + (f" ({detail})" if detail else "")
                ),
                error_code="WECHAT_PAY_QUERY_REJECTED",
                status_code=502,
            )

        timestamp = response.headers.get("Wechatpay-Timestamp", "")
        nonce = response.headers.get("Wechatpay-Nonce", "")
        signature = response.headers.get("Wechatpay-Signature", "")
        serial_no = response.headers.get("Wechatpay-Serial", "")
        if not self.verify_platform_response_signature(
            timestamp=timestamp,
            nonce=nonce,
            signature=signature,
            serial_no=serial_no,
            body=response.text,
        ):
            raise PaymentClientError(
                message="WeChat Pay query response signature is invalid",
                error_code="WECHAT_PAY_QUERY_SIGNATURE_INVALID",
                status_code=502,
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise PaymentClientError(
                message="WeChat Pay query returned invalid JSON",
                error_code="WECHAT_PAY_QUERY_INVALID_JSON",
                status_code=502,
            ) from exc

        if str(payload.get("appid") or "").strip() != self.app_id:
            raise PaymentClientError(
                message="WeChat Pay query appid mismatch",
                error_code="WECHAT_PAY_QUERY_APPID_MISMATCH",
                status_code=502,
            )
        if str(payload.get("mchid") or "").strip() != self.mch_id:
            raise PaymentClientError(
                message="WeChat Pay query mchid mismatch",
                error_code="WECHAT_PAY_QUERY_MCHID_MISMATCH",
                status_code=502,
            )

        response_payment_no = str(payload.get("out_trade_no") or "").strip()
        if response_payment_no != payment_no:
            raise PaymentClientError(
                message="WeChat Pay query returned a different out_trade_no",
                error_code="WECHAT_PAY_QUERY_PAYMENT_MISMATCH",
                status_code=502,
            )

        return self._build_query_result(payment_no, payload)

    def create_payment(
        self, request: PaymentProviderRequestSchema
    ) -> PaymentProviderResponseSchema:
        if request.channel != self.CHANNEL:
            raise PaymentClientError(
                message="WeChat Pay channel mismatch",
                error_code="WECHAT_PAY_CHANNEL_MISMATCH",
                status_code=500,
            )
        api_v3_key_bytes = len(self.api_v3_key.encode("utf-8"))
        if api_v3_key_bytes != 32:
            raise PaymentClientError(
                message=(
                    "WeChat Pay API v3 key must be exactly 32 bytes "
                    f"(current: {api_v3_key_bytes} bytes)"
                ),
                error_code="WECHAT_PAY_API_V3_KEY_INVALID",
                status_code=500,
            )

        path = "/v3/pay/transactions/native"
        body_payload = {
            "appid": self.app_id,
            "mchid": self.mch_id,
            "description": request.subject[:127],
            "out_trade_no": request.payment_no,
            "time_expire": request.expired_at.isoformat(),
            "notify_url": request.notify_url or self.notify_url,
            "amount": {
                "total": self._amount_to_fen(request.amount),
                "currency": request.currency,
            },
        }
        body = json.dumps(body_payload, ensure_ascii=False, separators=(",", ":"))
        url = urljoin(f"{self.gateway_url}/", path.lstrip("/"))

        try:
            response = httpx.post(
                url,
                content=body.encode("utf-8"),
                headers={
                    "Authorization": self._authorization("POST", path, body),
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": "HiSpeed/1.0",
                    "Wechatpay-Serial": self.platform_public_key_id,
                },
                timeout=10,
            )
        except httpx.HTTPError as exc:
            raise PaymentClientError(
                message="WeChat Pay create transaction request failed",
                error_code="WECHAT_PAY_REQUEST_FAILED",
                status_code=502,
            ) from exc

        if response.status_code >= 400:
            error_code = ""
            error_message = ""
            try:
                error_payload = response.json()
                error_code = str(error_payload.get("code") or "").strip()
                error_message = str(error_payload.get("message") or "").strip()
            except ValueError:
                error_message = response.text[:200].strip()

            detail = ": ".join(part for part in (error_code, error_message) if part)
            raise PaymentClientError(
                message=(
                    "WeChat Pay create transaction was rejected"
                    + (f" ({detail})" if detail else "")
                ),
                error_code="WECHAT_PAY_REQUEST_REJECTED",
                status_code=502,
            )

        if not self.verify_platform_response_signature(
            timestamp=response.headers.get("Wechatpay-Timestamp", ""),
            nonce=response.headers.get("Wechatpay-Nonce", ""),
            signature=response.headers.get("Wechatpay-Signature", ""),
            serial_no=response.headers.get("Wechatpay-Serial", ""),
            body=response.text,
        ):
            raise PaymentClientError(
                message="WeChat Pay create response signature is invalid",
                error_code="WECHAT_PAY_CREATE_SIGNATURE_INVALID",
                status_code=502,
            )
        payload = response.json()
        code_url = payload.get("code_url")
        if not isinstance(code_url, str) or not code_url:
            raise PaymentClientError(
                message="WeChat Pay response missing code_url",
                error_code="WECHAT_PAY_RESPONSE_INVALID",
                status_code=502,
            )

        return PaymentProviderResponseSchema(
            channel=self.CHANNEL,
            status="pending",
            provider_request_id=request.payment_no,
            client_payload={
                "type": "wechat_pay_native",
                "code_url": code_url,
                "payment_no": request.payment_no,
                "order_no": request.order_no,
            },
            provider_metadata={
                "trade_type": self.trade_type,
            },
        )
