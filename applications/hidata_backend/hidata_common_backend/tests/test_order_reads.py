"""Order reads must not write to a read-only billing snapshot or block late callbacks."""
from datetime import timedelta

import pytest
from django.db import connection
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.tests.test_app_password_auth import browser
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    Order, Payment, PointTransaction, UserPointAccount,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.schema.payment_schema import PaymentSuccessNotificationSchema
from applications.hidata_backend.hidata_common_backend.src.service.orders_service import OrdersService
from applications.hidata_backend.hidata_common_backend.src.service.payment_service import PaymentService
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


@pytest.mark.parametrize("initial_status", ["pending", "expired"])
def test_expiry_is_read_only_and_timely_payment_can_arrive_late(browser, monkeypatch, initial_status):
    # The browser fixture confines all ORM calls to one disposable SQLite file.
    with connection.schema_editor() as editor:
        for model in (Order, Payment, PointTransaction):
            monkeypatch.setattr(model._meta, "db_table", model._meta.db_table.split(".")[-1].strip('"'))
            editor.create_model(model)
    owner = User.objects.create(account="owner", password_hash="!")
    wallet = UserPointAccount.objects.create(user=owner)
    now = timezone.now()
    deadline = now - timedelta(minutes=1)

    def create(number, expiry, status="pending"):
        return Order.objects.create(
            order_no=number, user=owner, order_type="point_recharge", subject="积分充值",
            grant_points=100, amount="1.00", expired_at=expiry, status=status,
        )

    overdue = create("due", deadline, status=initial_status)
    create("open", now + timedelta(minutes=1))
    create("undated", None)
    create("previous", deadline, status="expired")
    create("complete", deadline, status="paid")
    payment = Payment.objects.create(
        payment_no="TX1", order=overdue, user=owner, amount="1.00", channel="alipay",
        status="processing", metadata={"gateway": "jeepay"},
    )
    Order.objects.filter(pk=overdue.pk).update(created_at=deadline - timedelta(minutes=5))
    Payment.objects.filter(pk=payment.pk).update(created_at=deadline - timedelta(minutes=4))

    with connection.cursor() as cursor:
        cursor.execute("PRAGMA query_only = ON")
        try:
            pending = OrdersService.list_user_orders(owner.pk, status="pending")
            assert pending.total == 2 and {o.order_no for o in pending.items} == {"open", "undated"}
            expired = OrdersService.list_user_orders(owner.pk, status="expired")
            assert expired.total == 2 and {o.order_no for o in expired.items} == {"due", "previous"}
            assert all(o.status == "expired" for o in expired.items)
            assert OrdersService.list_user_orders(owner.pk, status="expired", limit=1).total == 2
            assert OrdersService.get_user_order(owner.pk, "due").status == "expired"
            assert OrdersService.get_user_order(owner.pk, "complete").status == "paid"
        finally:
            cursor.execute("PRAGMA query_only = OFF")

    overdue.refresh_from_db()
    assert overdue.status == initial_status
    notification = PaymentSuccessNotificationSchema(
        payment_no=payment.payment_no, channel=payment.channel, amount="1.00", currency="CNY",
        third_party_trade_no="P1", paid_at=deadline - timedelta(seconds=10),
    )
    with pytest.raises(BusinessException, match="过期"):
        PaymentService.settle_payment_success(notification.model_copy(update={"paid_at": now}))
    assert not PointTransaction.objects.exists()
    for _ in range(2):
        assert PaymentService.settle_payment_success(notification).status == "success"
    assert OrdersService.get_user_order(owner.pk, "due").status == "paid"
    wallet.refresh_from_db()
    assert wallet.balance == 100 and PointTransaction.objects.get().metadata["payment_no"] == payment.payment_no
