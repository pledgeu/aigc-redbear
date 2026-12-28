import hashlib
import hmac
from decimal import Decimal

from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.schema.payment_schema import (
    PaymentProviderRequestSchema,
    PaymentProviderResponseSchema,
    PaymentSuccessNotificationSchema,
)


class SandboxPaymentVerificationError(Exception):
    """
    沙箱支付凭证校验异常
    """

    pass


class SandboxPaymentProvider:
    """
    开发环境沙箱支付适配器。

    不访问真实支付平台，
    只用于验证支付业务链路。
    """

    CHANNEL = "sandbox"

    ALLOWED_ENVIRONMENTS = {
        "local",
        "development",
        "test",
    }

    def __init__(self):
        environment = (settings.APP_ENV or "").strip().lower()

        sandbox_enabled = (settings.PAYMENT_SANDBOX_ENABLED or "").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }

        if environment not in self.ALLOWED_ENVIRONMENTS or not sandbox_enabled:
            raise RuntimeError("当前环境不允许启用沙箱支付")

        self.environment = environment

    @property
    def channel(self) -> str:
        """
        返回支付渠道编码
        """
        return self.CHANNEL

    @staticmethod
    def build_sandbox_token(payment_no: str, order_no: str) -> str:
        """
        根据支付号和订单号生成稳定沙箱Token。

        相同支付请求重复调用时，
        始终得到相同Token。
        """
        raw_value = f"{payment_no}:{order_no}"

        return hashlib.sha256(raw_value.encode("utf-8")).hexdigest()

    @classmethod
    def verify_sandbox_token(
        cls, payment_no: str, order_no: str, sandbox_token: str
    ) -> bool:
        """
        使用常量时间比较校验沙箱Token
        """
        if not isinstance(sandbox_token, str):
            return False

        expected_token = cls.build_sandbox_token(
            payment_no=payment_no, order_no=order_no
        )

        return hmac.compare_digest(expected_token, sandbox_token.strip().lower())

    def create_success_notification(
        self,
        payment_no: str,
        order_no: str,
        amount: Decimal,
        currency: str,
        sandbox_token: str,
    ) -> PaymentSuccessNotificationSchema:
        """
        校验沙箱Token并构造统一支付成功通知
        """
        token_valid = self.verify_sandbox_token(
            payment_no=payment_no, order_no=order_no, sandbox_token=sandbox_token
        )

        if not token_valid:
            raise (SandboxPaymentVerificationError("沙箱支付Token不正确"))

        return PaymentSuccessNotificationSchema(
            channel=self.CHANNEL,
            payment_no=payment_no,
            third_party_trade_no=(f"SBX-{payment_no}"),
            amount=amount,
            currency=currency,
            paid_at=timezone.now(),
            provider_request_id=(f"SBX-NOTIFY-{payment_no}"),
            provider_metadata={
                "sandbox": True,
                "environment": self.environment,
                "order_no": order_no,
            },
        )

    def create_payment(
        self, request: PaymentProviderRequestSchema
    ) -> PaymentProviderResponseSchema:
        """
        创建沙箱支付请求
        """
        if request.channel != self.CHANNEL:
            raise ValueError("沙箱支付渠道不匹配")

        sandbox_token = self.build_sandbox_token(
            payment_no=request.payment_no, order_no=request.order_no
        )

        return PaymentProviderResponseSchema(
            channel=self.CHANNEL,
            status="pending",
            provider_request_id=(f"SBX-{request.payment_no}"),
            third_party_trade_no=None,
            client_payload={
                "type": "sandbox",
                "payment_no": (request.payment_no),
                "order_no": request.order_no,
                "subject": request.subject,
                "amount": str(request.amount),
                "currency": request.currency,
                "expired_at": (request.expired_at.isoformat()),
                "sandbox_token": (sandbox_token),
            },
            provider_metadata={
                "environment": (self.environment),
                "sandbox": True,
            },
        )
