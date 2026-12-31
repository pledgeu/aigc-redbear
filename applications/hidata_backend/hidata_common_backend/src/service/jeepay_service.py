"""One gateway attempt per recharge. Only a verified query or notification grants points."""
from datetime import UTC, datetime, timedelta
import secrets

from django.db import IntegrityError, transaction
from django.utils import timezone

from ..model.billing_model import Order, Payment
from ..provider.payment.jeepay import JeepayClient, JeepayConfig, JeepayError, JeepayOrderRejected
from ..schema.orders_schema import PaymentInitiateResponseSchema
from ..schema.payment_schema import PaymentSuccessNotificationSchema
from ..utils.exception import BusinessException
from .orders_service import OrdersService
from .payment_service import PaymentService
from .points_center_service import PointsCenterService

WAYS = {"alipay": ("ALI_PC", "ALI_QR"), "wechat_pay": ("WX_NATIVE",)}


def channels(config: JeepayConfig) -> list[str]:
    if not config.ready:
        return []
    return [name for name, ways in WAYS.items() if any(way in config.way_codes for way in ways)]


def _check_order(order: Order) -> None:
    meta, product = order.metadata or {}, order.product_snapshot or {}
    if (order.order_type != "point_recharge" or meta.get("gateway") != "jeepay"
            or product.get("recharge_package") != "standard" or product.get("coupon_id")
            or any(k in meta for k in ("benefit_schedule", "personal_referral", "referral"))
            or order.amount <= 0 or order.currency != "CNY" or order.grant_points != order.amount * 100):
        raise BusinessException("该订单不适用标准充值", 409)


def _check_payment(payment: Payment, order: Order, config: JeepayConfig) -> None:
    _check_order(order)
    meta = payment.metadata or {}
    if (payment.order_id != order.pk or payment.user_id != order.user_id
            or payment.amount != order.amount or payment.currency != order.currency
            or meta.get("gateway") != "jeepay" or meta.get("mch_no") != config.mch_no
            or meta.get("app_id") != config.app_id or payment.channel not in channels(config)
            or meta.get("way_code") not in WAYS[payment.channel]):
        raise BusinessException("支付记录与订单或商户不匹配", 409)


def _response(payment):
    return PaymentInitiateResponseSchema(
        payment=PaymentService._build_payment_response(payment),
        client_payload=PaymentService._get_client_payload(payment) if payment.status == "processing" else {},
    )


def initiate(config, user_id, order_no, channel, client_ip):
    if channel not in channels(config):
        raise BusinessException("该支付方式暂未开放", 422)
    # Pick one method for a new order. A retry always reuses its original payment.
    way = next(code for code in WAYS[channel] if code in config.way_codes)
    OrdersService._validate_active_user(user_id)
    # Commit the local number before making a billable request. A callback can arrive first.
    with transaction.atomic():
        order = Order.objects.select_for_update().filter(user_id=user_id, order_no=order_no).first()
        if not order:
            raise BusinessException("订单不存在", 404)
        _check_order(order)
        existing = Payment.objects.select_for_update().filter(order=order).first()
        if existing:
            _check_payment(existing, order, config)
            if existing.channel != channel:
                raise BusinessException("该订单已有其他支付方式，请先核实原支付结果", 409)
            if existing.status != "processing":
                return _response(existing)
        remaining = int((order.expired_at - timezone.now()).total_seconds()) if order.expired_at else 0
        if order.status != "pending" or remaining < 1:
            raise BusinessException("订单已过期或不可支付", 409)
        if existing:
            return _response(existing)
        payment = Payment.objects.create(
            payment_no="PY" + secrets.token_hex(14).upper(), order=order, user_id=user_id,
            channel=channel, amount=order.amount, currency=order.currency, status="processing",
            metadata={"gateway": "jeepay", "way_code": way, "mch_no": config.mch_no,
                      "app_id": config.app_id},
        )
    client = JeepayClient(config)
    try:
        result = client.create_order(
            mch_order_no=payment.payment_no, way_code=way, amount=int(order.amount * 100),
            subject="AIGC 积分充值", body=order.subject, expired_time=remaining, client_ip=client_ip,
        )
    except JeepayOrderRejected as exc:
        PaymentService._mark_payment_failed(payment.payment_no, exc.error_code, exc.message)
        payment.refresh_from_db()
        return _response(payment)
    except JeepayError:
        # The gateway may have accepted the request. Preserve the only reference for reconciliation.
        payment.refresh_from_db()
        return _response(payment)
    try:
        with transaction.atomic():
            current = Payment.objects.select_for_update().get(pk=payment.pk)
            if current.third_party_trade_no and current.third_party_trade_no != result["payOrderId"]:
                raise BusinessException("支付流水不匹配", 409)
            if current.status != "processing":
                return _response(current)
            current.third_party_trade_no = result["payOrderId"]
            state = result["orderState"]
            if state in (0, 1):
                current.metadata["client_payload"] = (
                    {"type": "jeepay_redirect", "pay_url": result["payData"]} if way == "ALI_PC"
                    else {"type": "jeepay_qr", "code_url": result["payData"]}
                )
            elif state != 2:
                current.status = "failed" if state == 3 else "closed"
            current.save(update_fields=["metadata", "third_party_trade_no", "status", "updated_at"])
    except IntegrityError:
        raise BusinessException("网关流水已关联其他支付", 409) from None
    if state == 2:
        # Creation alone does not establish the paid amount.
        sync(config, user_id, current.payment_no)
        current.refresh_from_db()
    return _response(current)


def _paid_at(data, payment):
    if data.get("successTime") in (None, ""):
        return timezone.now()
    stamp = str(data["successTime"])
    if len(stamp) != 13 or not stamp.isascii() or not stamp.isdigit():
        raise BusinessException("支付成功时间格式错误", 400)
    paid = datetime.fromtimestamp(int(stamp) / 1000, UTC)
    if paid > timezone.now() + timedelta(minutes=5) or paid < payment.created_at - timedelta(minutes=5):
        raise BusinessException("支付成功时间不符", 409)
    return paid


def _apply(config, data):
    payment = Payment.objects.select_related("order").filter(payment_no=data["mchOrderNo"]).first()
    if not payment:
        raise BusinessException("支付记录不存在", 404)
    _check_payment(payment, payment.order, config)
    if (data["amount"] != payment.amount * 100 or data["wayCode"] != payment.metadata["way_code"]
            or data["currency"] != "cny" or data["mchNo"] != config.mch_no or data["appId"] != config.app_id
            or (payment.third_party_trade_no and payment.third_party_trade_no != data["payOrderId"])):
        raise BusinessException("网关订单核对失败", 409)
    if data["state"] == 2:
        # The shared settlement service locks order, payment and wallet, then records exactly one grant.
        PaymentService.settle_payment_success(PaymentSuccessNotificationSchema(
            payment_no=payment.payment_no, channel=payment.channel, amount=payment.amount,
            currency="CNY", third_party_trade_no=data["payOrderId"], paid_at=_paid_at(data, payment),
            provider_metadata={"gateway": "jeepay", "way_code": data["wayCode"], "state": 2},
        ))
    elif data["state"] in (3, 4, 6):
        Payment.objects.filter(pk=payment.pk, status="processing").update(
            status="failed" if data["state"] == 3 else "closed", updated_at=timezone.now(),
        )
    elif data["state"] == 5:
        raise BusinessException("网关显示已退款，请联系管理员核对", 409)


def notify(config, params):
    _apply(config, JeepayClient(config).verify_notification(params))


def sync(config, user_id, payment_no):
    OrdersService._validate_active_user(user_id)
    with transaction.atomic():
        payment = Payment.objects.select_for_update(of=("self",)).select_related("order").filter(
            user_id=user_id, payment_no=payment_no,
        ).first()
        if not payment:
            raise BusinessException("支付记录不存在", 404)
        _check_payment(payment, payment.order, config)
        now = int(timezone.now().timestamp())
        query = (payment.status == "processing" and now - payment.metadata.get("last_sync", 0) >= 5)
        if query:
            payment.metadata["last_sync"] = now
            payment.save(update_fields=["metadata", "updated_at"])
    if query:
        try:
            result = JeepayClient(config).query_order(payment_no)
        except JeepayError:
            raise BusinessException("暂未确认支付结果，请稍后再次核实", 502) from None
        _apply(config, result)
    return PointsCenterService.payment_status(user_id, payment_no)
