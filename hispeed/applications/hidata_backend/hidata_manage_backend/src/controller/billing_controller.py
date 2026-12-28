from fastapi import APIRouter, Query, Request
from django.db import transaction

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_common_backend.src.service.billing_read_snapshot import (
    consistent_billing_read,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.dependencies import (
    ADMIN_REQUIRED,
)
from applications.hidata_backend.hidata_manage_backend.src.schema import (
    OrderRefundSchema,
    PlanSaveSchema,
    PointAdjustSchema,
    success_response,
)
from applications.hidata_backend.hidata_manage_backend.src.service import (
    record_admin_audit,
)
from applications.hidata_backend.hidata_manage_backend.src.service.manage_service import (
    ManageService,
)
from applications.hidata_backend.hidata_manage_backend.src.utils import (
    AdminIdentity,
    log_admin_operation,
)

router = APIRouter(prefix="/api/admin/billing", tags=["admin-billing"])


@router.get("/plans")
@django_db_connection
@consistent_billing_read
def admin_plans(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=200),
    keyword: str = Query(default="", max_length=128),
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    return success_response(
        ManageService.list_plans(offset=offset, limit=limit, keyword=keyword),
        "查询成功",
    )


@router.post("/plans")
@django_db_connection
def admin_create_plan(
    body: PlanSaveSchema,
    request: Request,
    admin: AdminIdentity = ADMIN_REQUIRED,
):
    plan = ManageService.save_plan(
        body.code,
        name=body.name,
        description=body.description,
        monthly_points=body.monthly_points,
        price_amount=body.price_amount,
        currency=body.currency,
        max_concurrent_tasks=body.max_concurrent_tasks,
        max_tasks_per_day=body.max_tasks_per_day,
        features=body.features,
    )
    record_admin_audit(
        admin,
        action="plan.create",
        resource_type="plan",
        resource_id=body.code,
        description=f"创建套餐 {body.code}",
        request_method="POST",
        request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    log_admin_operation(
        admin=admin,
        request=request,
        action="plan.create",
        resource_type="plan",
        resource_id=body.code,
        details={
            "name": body.name,
            "monthly_points": body.monthly_points,
            "price_amount": body.price_amount,
            "currency": body.currency,
            "enabled": plan.get("enabled"),
        },
    )
    return success_response(plan, "创建成功")


@router.put("/plans/{plan_code}")
@django_db_connection
def admin_update_plan(
    plan_code: str,
    body: PlanSaveSchema,
    request: Request,
    admin: AdminIdentity = ADMIN_REQUIRED,
):
    plan = ManageService.save_plan(
        plan_code,
        name=body.name,
        description=body.description,
        monthly_points=body.monthly_points,
        price_amount=body.price_amount,
        currency=body.currency,
        max_concurrent_tasks=body.max_concurrent_tasks,
        max_tasks_per_day=body.max_tasks_per_day,
        features=body.features,
    )
    record_admin_audit(
        admin,
        action="plan.update",
        resource_type="plan",
        resource_id=plan_code,
        description=f"编辑套餐 {plan_code}",
        request_method="PUT",
        request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    log_admin_operation(
        admin=admin,
        request=request,
        action="plan.update",
        resource_type="plan",
        resource_id=plan_code,
        details={
            "name": body.name,
            "monthly_points": body.monthly_points,
            "price_amount": body.price_amount,
            "currency": body.currency,
            "enabled": plan.get("enabled"),
        },
    )
    return success_response(plan, "保存成功")


@router.delete("/plans/{plan_code}")
@django_db_connection
def admin_delete_plan(
    plan_code: str,
    request: Request,
    admin: AdminIdentity = ADMIN_REQUIRED,
):
    ManageService.delete_plan(plan_code)
    record_admin_audit(
        admin,
        action="plan.delete",
        resource_type="plan",
        resource_id=plan_code,
        description=f"删除套餐 {plan_code}",
        request_method="DELETE",
        request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    log_admin_operation(
        admin=admin,
        request=request,
        action="plan.delete",
        resource_type="plan",
        resource_id=plan_code,
    )
    return success_response({}, "删除成功")


@router.patch("/plans/{plan_code}/toggle")
@django_db_connection
def admin_toggle_plan(
    plan_code: str,
    request: Request,
    admin: AdminIdentity = ADMIN_REQUIRED,
):
    plan = ManageService.toggle_plan(plan_code)
    action = "plan.disable" if not plan["enabled"] else "plan.enable"
    record_admin_audit(
        admin,
        action=action,
        resource_type="plan",
        resource_id=plan_code,
        request_method="PATCH",
        request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    log_admin_operation(
        admin=admin,
        request=request,
        action=action,
        resource_type="plan",
        resource_id=plan_code,
        details={"enabled": plan.get("enabled")},
    )
    return success_response(plan, "操作成功")


@router.get("/point-transactions")
@django_db_connection
@consistent_billing_read
def admin_point_transactions(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=200),
    keyword: str = Query(default="", max_length=128),
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    return success_response(
        ManageService.list_point_transactions(
            offset=offset,
            limit=limit,
            keyword=keyword,
        ),
        "查询成功",
    )


@router.post("/point-transactions/adjust")
@django_db_connection
@transaction.atomic
def admin_adjust_points(
    body: PointAdjustSchema,
    request: Request,
    admin: AdminIdentity = ADMIN_REQUIRED,
):
    txn, replayed = ManageService.adjust_points(
        account=body.account,
        change_amount=body.change_amount,
        reason=body.reason,
        admin=admin,
        idempotency_key=request.headers.get("Idempotency-Key"),
    )
    if replayed:
        return success_response({**txn, "replayed": True}, "该笔积分调整已处理")
    record_admin_audit(
        admin,
        action="points.adjust",
        resource_type="point_transaction",
        resource_id=str(txn["id"]),
        metadata={"operator": txn["operator"], "account": body.account,
                  "transaction_no": txn["transaction_no"], "change_amount": txn["change"],
                  "balance_before": txn["balance_before"], "balance_after": txn["balance"]},
        description=f"为用户 {body.account} 调整 {body.change_amount} 积分：{body.reason}",
        request_method="POST",
        request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    log_admin_operation(
        admin=admin,
        request=request,
        action="points.adjust",
        resource_type="user",
        resource_id=body.account,
        details={
            "account": body.account,
            "change_amount": body.change_amount,
            "reason": body.reason,
            "transaction_id": txn.get("id"),
        },
    )
    return success_response(txn, "调整成功")


@router.get("/orders")
@django_db_connection
@consistent_billing_read
def admin_orders(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=200),
    keyword: str = Query(default="", max_length=128),
    status: str = Query(default="", max_length=20),
    channel: str = Query(default="", max_length=50),
    settlement: str = Query(default="", max_length=50),
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    return success_response(
        ManageService.list_orders(
            offset=offset,
            limit=limit,
            keyword=keyword,
            status=status,
            channel=channel,
            settlement=settlement,
        ),
        "查询成功",
    )


@router.post("/payments/{payment_no}/reconcile")
@django_db_connection
def admin_reconcile_payment(
    payment_no: str,
    request: Request,
    admin: AdminIdentity = ADMIN_REQUIRED,
):
    result = ManageService.reconcile_payment(payment_no)
    record_admin_audit(
        admin,
        action="payment.reconcile",
        resource_type="payment",
        resource_id=payment_no,
        description=f"核验支付流水 {payment_no}",
        request_method="POST",
        request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    log_admin_operation(
        admin=admin,
        request=request,
        action="payment.reconcile",
        resource_type="payment",
        resource_id=payment_no,
        details={
            "order_no": result.get("order_no"),
            "payment_status": result.get("payment_status"),
            "settlement_status": result.get("settlement_status"),
        },
    )
    return success_response(result, "核验完成")


@router.post("/orders/{order_no}/refund")
@django_db_connection
def admin_refund_order(
    order_no: str,
    request: Request,
    admin: AdminIdentity = ADMIN_REQUIRED,
    body: OrderRefundSchema | None = None,
):
    reason = body.reason if body is not None else None
    order = ManageService.refund_order(order_no, reason)
    record_admin_audit(
        admin,
        action="order.refund",
        resource_type="order",
        resource_id=order_no,
        description=f"退款订单 {order_no}",
        request_method="POST",
        request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    log_admin_operation(
        admin=admin,
        request=request,
        action="order.refund",
        resource_type="order",
        resource_id=order_no,
        details={
            "reason": reason,
            "order_status": order.get("status"),
            "settlement_status": order.get("settlement_status"),
        },
    )
    return success_response(order, "退款成功")
