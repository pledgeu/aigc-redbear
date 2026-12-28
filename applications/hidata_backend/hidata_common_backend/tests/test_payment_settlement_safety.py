# ruff: noqa: E402
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()

from applications.hidata_backend.hidata_common_backend.src.schema.payment_schema import (
    PaymentProviderQueryResponseSchema,
    PaymentSuccessNotificationSchema,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    payment_service as payment_service_module,
)
from applications.hidata_backend.hidata_common_backend.src.service.payment_service import (
    PaymentService,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


@dataclass
class FakeOrder:
    metadata: dict = field(default_factory=dict)
    id: int = 101
    order_no: str = "ODSAFE001"
    user_id: int = 7
    order_type: str = "point_recharge"
    plan_id: int | None = None
    plan: object | None = None
    subject: str = "积分充值 1 credits"
    grant_points: int = 1
    amount: Decimal = Decimal("0.01")
    currency: str = "CNY"
    status: str = "pending"
    expired_at: datetime = field(
        default_factory=lambda: datetime.now(UTC) + timedelta(minutes=15)
    )
    paid_at: datetime | None = None


@dataclass
class FakePayment:
    id: int = 501
    payment_no: str = "PYSAFE001"
    order: FakeOrder = field(default_factory=FakeOrder)
    user_id: int = 7
    channel: str = "alipay"
    amount: Decimal = Decimal("0.01")
    currency: str = "CNY"
    status: str = "pending"
    third_party_trade_no: str | None = None
    failure_code: str | None = None
    failure_message: str | None = None
    paid_at: datetime | None = None
    notified_at: datetime | None = None
    closed_at: datetime | None = None
    refunded_at: datetime | None = None
    metadata: dict = field(default_factory=dict)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def order_id(self) -> int:
        return self.order.id


class FakePointTransaction:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


@dataclass
class SettlementState:
    order: FakeOrder = field(default_factory=FakeOrder)
    payment: FakePayment = field(init=False)
    point_account: SimpleNamespace = field(init=False)
    point_transactions: list[FakePointTransaction] = field(default_factory=list)
    updated_payments: list[FakePayment] = field(default_factory=list)
    updated_orders: list[FakeOrder] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.payment = FakePayment(order=self.order)
        self.point_account = SimpleNamespace(user_id=self.order.user_id, balance=0)


def build_notification(
    *,
    channel: str = "alipay",
    payment_no: str = "PYSAFE001",
    third_party_trade_no: str = "ALIPAY-TRADE-001",
    amount: Decimal = Decimal("0.01"),
    currency: str = "CNY",
    paid_at: datetime | None = None,
) -> PaymentSuccessNotificationSchema:
    return PaymentSuccessNotificationSchema(
        channel=channel,
        payment_no=payment_no,
        third_party_trade_no=third_party_trade_no,
        amount=amount,
        currency=currency,
        paid_at=paid_at or datetime.now(UTC),
        provider_request_id="notify-safe-001",
        provider_metadata={"trade_status": "TRADE_SUCCESS"},
    )


@pytest.fixture
def settlement_state(monkeypatch) -> SettlementState:
    state = SettlementState()

    monkeypatch.setattr(payment_service_module.transaction, "atomic", nullcontext)
    monkeypatch.setattr(
        payment_service_module, "PointTransaction", FakePointTransaction
    )
    monkeypatch.setattr(
        PaymentService,
        "_generate_point_transaction_no",
        staticmethod(lambda: "PTSAFE001"),
    )

    monkeypatch.setattr(
        payment_service_module.OrdersMapper,
        "get_payment_by_payment_no",
        staticmethod(
            lambda payment_no: state.payment if payment_no == "PYSAFE001" else None
        ),
    )
    monkeypatch.setattr(
        payment_service_module.OrdersMapper,
        "get_order_for_update",
        staticmethod(
            lambda order_id: state.order if order_id == state.order.id else None
        ),
    )
    monkeypatch.setattr(
        payment_service_module.OrdersMapper,
        "get_payment_for_update_by_payment_no",
        staticmethod(
            lambda payment_no: state.payment if payment_no == "PYSAFE001" else None
        ),
    )
    monkeypatch.setattr(
        payment_service_module.OrdersMapper,
        "get_payment_by_channel_trade_no",
        staticmethod(
            lambda channel, third_party_trade_no: (
                state.payment
                if (
                    state.payment.channel == channel
                    and state.payment.third_party_trade_no == third_party_trade_no
                )
                else None
            )
        ),
    )
    monkeypatch.setattr(
        payment_service_module.OrdersMapper,
        "update_payment",
        staticmethod(
            lambda payment, update_fields: (
                state.updated_payments.append(payment) or payment
            )
        ),
    )
    monkeypatch.setattr(
        payment_service_module.OrdersMapper,
        "update_order",
        staticmethod(
            lambda order, update_fields: state.updated_orders.append(order) or order
        ),
    )
    monkeypatch.setattr(
        payment_service_module.BillingMapper,
        "get_point_account_for_update",
        staticmethod(
            lambda user_id: (
                state.point_account if user_id == state.order.user_id else None
            )
        ),
    )
    monkeypatch.setattr(
        payment_service_module.BillingMapper,
        "get_related_point_transaction",
        staticmethod(
            lambda user_id, transaction_type, related_type, related_id: (
                state.point_transactions[0] if state.point_transactions else None
            )
        ),
    )
    monkeypatch.setattr(
        payment_service_module.BillingMapper,
        "update_point_account",
        staticmethod(lambda point_account: point_account),
    )
    monkeypatch.setattr(
        payment_service_module.BillingMapper,
        "create_point_transaction",
        staticmethod(
            lambda point_transaction: (
                state.point_transactions.append(point_transaction) or point_transaction
            )
        ),
    )

    return state


def test_settlement_marks_payment_and_grants_points_once(settlement_state) -> None:
    response = PaymentService.settle_payment_success(build_notification())

    assert response.payment_no == "PYSAFE001"
    assert response.status == "success"
    assert settlement_state.payment.third_party_trade_no == "ALIPAY-TRADE-001"
    assert settlement_state.payment.status == "success"
    assert settlement_state.order.status == "paid"
    assert settlement_state.point_account.balance == 1
    assert len(settlement_state.point_transactions) == 1


def test_duplicate_success_notification_is_idempotent(settlement_state) -> None:
    PaymentService.settle_payment_success(build_notification())
    first_balance = settlement_state.point_account.balance
    first_transaction_count = len(settlement_state.point_transactions)

    response = PaymentService.settle_payment_success(build_notification())

    assert response.status == "success"
    assert settlement_state.point_account.balance == first_balance
    assert len(settlement_state.point_transactions) == first_transaction_count


@pytest.mark.parametrize("validity,expected", [
    ("three_months", "2027-02-28T10:00:00+00:00"),
    ("two_years", "2028-11-30T10:00:00+00:00"),
])
def test_recharge_expiry_and_duplicate_callback(settlement_state, monkeypatch, validity, expected):
    now = datetime(2026, 11, 30, 10, tzinfo=UTC)
    settlement_state.order.expired_at = now + timedelta(minutes=15)
    monkeypatch.setattr(payment_service_module.timezone, "now", lambda: now)
    settlement_state.order.metadata = {"points_validity": validity}
    settlement_state.order.grant_points = 12000 if validity == "three_months" else 10000
    PaymentService.settle_payment_success(build_notification(paid_at=now))
    PaymentService.settle_payment_success(build_notification(paid_at=now))
    assert len(settlement_state.point_transactions) == 1
    lot = settlement_state.point_transactions[0]
    assert lot.metadata["lot_expires_at"] == expected
    assert lot.metadata["lot_remaining"] == settlement_state.order.grant_points


def test_sync_alipay_payment_queries_gateway_and_settles(
    settlement_state, monkeypatch
) -> None:
    monkeypatch.setattr(
        PaymentService,
        "_validate_active_user",
        staticmethod(lambda user_id: SimpleNamespace(id=user_id)),
    )
    monkeypatch.setattr(
        payment_service_module.OrdersMapper,
        "get_user_payment_by_payment_no",
        staticmethod(
            lambda user_id, payment_no: (
                settlement_state.payment
                if user_id == settlement_state.payment.user_id
                and payment_no == settlement_state.payment.payment_no
                else None
            )
        ),
    )
    monkeypatch.setattr(
        payment_service_module.payment_client,
        "query_payment",
        lambda channel, payment_no: PaymentProviderQueryResponseSchema(
            channel=channel,
            payment_no=payment_no,
            status="success",
            third_party_trade_no="ALIPAY-TRADE-001",
            amount=Decimal("0.01"),
            currency="CNY",
            paid_at=datetime.now(UTC),
            provider_request_id=payment_no,
            provider_metadata={"trade_status": "TRADE_SUCCESS"},
        ),
    )

    response = PaymentService.sync_alipay_payment(
        user_id=settlement_state.payment.user_id,
        payment_no=settlement_state.payment.payment_no,
    )

    assert response.status == "success"
    assert settlement_state.payment.status == "success"
    assert settlement_state.order.status == "paid"
    assert settlement_state.point_account.balance == 1
    assert len(settlement_state.point_transactions) == 1


def test_sync_wechat_pay_payment_queries_gateway_and_settles(
    settlement_state, monkeypatch
) -> None:
    settlement_state.payment.channel = "wechat_pay"
    monkeypatch.setattr(
        PaymentService,
        "_validate_active_user",
        staticmethod(lambda user_id: SimpleNamespace(id=user_id)),
    )
    monkeypatch.setattr(
        payment_service_module.OrdersMapper,
        "get_user_payment_by_payment_no",
        staticmethod(
            lambda user_id, payment_no: (
                settlement_state.payment
                if user_id == settlement_state.payment.user_id
                and payment_no == settlement_state.payment.payment_no
                else None
            )
        ),
    )
    monkeypatch.setattr(
        payment_service_module.payment_client,
        "query_payment",
        lambda channel, payment_no: PaymentProviderQueryResponseSchema(
            channel=channel,
            payment_no=payment_no,
            status="success",
            third_party_trade_no="WECHAT-TRANSACTION-001",
            amount=Decimal("0.01"),
            currency="CNY",
            paid_at=datetime.now(UTC),
            provider_request_id=payment_no,
            provider_metadata={"trade_state": "SUCCESS"},
        ),
    )

    response = PaymentService.sync_wechat_pay_payment(
        user_id=settlement_state.payment.user_id,
        payment_no=settlement_state.payment.payment_no,
    )

    assert response.status == "success"
    assert settlement_state.payment.status == "success"
    assert settlement_state.order.status == "paid"
    assert settlement_state.point_account.balance == 1
    assert len(settlement_state.point_transactions) == 1


@pytest.mark.parametrize(
    ("notification", "expected_status"),
    [
        (build_notification(amount=Decimal("0.02")), 409),
        (build_notification(currency="USD"), 409),
        (build_notification(channel="wechat_pay"), 409),
        (
            build_notification(
                paid_at=datetime.now(UTC) + timedelta(days=1),
            ),
            409,
        ),
    ],
)
def test_settlement_rejects_mismatched_success_notification(
    settlement_state, notification, expected_status
) -> None:
    settlement_state.order.expired_at = datetime.now(UTC) + timedelta(minutes=1)

    with pytest.raises(BusinessException) as exc_info:
        PaymentService.settle_payment_success(notification)

    assert exc_info.value.status_code == expected_status
    assert settlement_state.payment.status == "pending"
    assert settlement_state.order.status == "pending"
    assert settlement_state.point_account.balance == 0
    assert settlement_state.point_transactions == []


def test_settlement_rejects_conflicting_third_party_trade_no(
    settlement_state, monkeypatch
) -> None:
    conflicting_payment = FakePayment(
        id=999,
        payment_no="PYOTHER001",
        order=FakeOrder(id=202, order_no="ODOTHER001"),
        third_party_trade_no="ALIPAY-TRADE-001",
    )

    monkeypatch.setattr(
        payment_service_module.OrdersMapper,
        "get_payment_by_channel_trade_no",
        staticmethod(lambda channel, third_party_trade_no: conflicting_payment),
    )

    with pytest.raises(BusinessException) as exc_info:
        PaymentService.settle_payment_success(build_notification())

    assert exc_info.value.status_code == 409
    assert settlement_state.payment.status == "pending"
    assert settlement_state.point_account.balance == 0


def test_generate_payment_no_fits_wechat_pay_out_trade_no_limit() -> None:
    payment_no = PaymentService._generate_payment_no()

    assert payment_no.startswith("PY")
    assert len(payment_no) <= 32


def test_provider_notify_url_prefers_channel_specific_setting(monkeypatch) -> None:
    monkeypatch.setattr(
        payment_service_module.settings,
        "PAYMENT_PUBLIC_BASE_URL",
        "http://127.0.0.1:8001",
    )
    monkeypatch.setattr(
        payment_service_module.settings,
        "ALIPAY_NOTIFY_URL",
        "https://api.example.com/api/orders/payments/notify/alipay",
    )

    notify_url = PaymentService._build_provider_notify_url("alipay")

    assert notify_url == "https://api.example.com/api/orders/payments/notify/alipay"
