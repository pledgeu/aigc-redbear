import hashlib
from decimal import Decimal

from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.schema.payment_schema import (
    PaymentProviderRequestSchema,
    PaymentProviderResponseSchema,
)


class MockPaymentProvider:
    """
    Development-only provider that keeps real channel names usable without gateways.
    """

    ALLOWED_ENVIRONMENTS = {"local", "development", "test"}

    def __init__(self, channel: str):
        environment = (settings.APP_ENV or "").strip().lower()

        if (
            environment not in self.ALLOWED_ENVIRONMENTS
            or not settings.PAYMENT_MOCK_ENABLED
        ):
            raise RuntimeError(
                "payment mock provider is not allowed in this environment"
            )

        channel = channel.strip().lower()
        if channel not in {"alipay", "wechat_pay"}:
            raise ValueError("unsupported mock payment channel")

        self._channel = channel
        self.environment = environment

    @property
    def channel(self) -> str:
        return self._channel

    @staticmethod
    def _format_amount(amount: Decimal) -> str:
        return f"{amount.quantize(Decimal('0.01'))}"

    @staticmethod
    def build_mock_pay_url(channel: str, payment_no: str, order_no: str) -> str:
        token = hashlib.sha256(
            f"{channel}:{payment_no}:{order_no}".encode()
        ).hexdigest()
        return (
            f"hidata://mock-payment/{channel}"
            f"?payment_no={payment_no}&order_no={order_no}&token={token}"
        )

    def create_payment(
        self, request: PaymentProviderRequestSchema
    ) -> PaymentProviderResponseSchema:
        if request.channel != self.channel:
            raise ValueError("payment channel mismatch")

        mock_pay_url = self.build_mock_pay_url(
            channel=self.channel,
            payment_no=request.payment_no,
            order_no=request.order_no,
        )

        return PaymentProviderResponseSchema(
            channel=self.channel,
            status="pending",
            provider_request_id=f"MOCK-{self.channel}-{request.payment_no}",
            client_payload={
                "type": "mock_payment",
                "channel": self.channel,
                "payment_no": request.payment_no,
                "order_no": request.order_no,
                "subject": request.subject,
                "amount": self._format_amount(request.amount),
                "currency": request.currency,
                "expired_at": request.expired_at.isoformat(),
                "mock_pay_url": mock_pay_url,
                "next_action": "show_mock_payment",
            },
            provider_metadata={
                "mock": True,
                "environment": self.environment,
            },
        )
