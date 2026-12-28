from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from applications.shared.model_gateway import PROVIDER_CODE
from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.dependencies import (
    ADMIN_REQUIRED,
)
from applications.hidata_backend.hidata_manage_backend.src.schema import (
    AiModelSaveSchema,
    AiProviderSaveSchema,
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

provider_router = APIRouter(prefix="/api/admin/aiproviders", tags=["admin-ai"])
model_router = APIRouter(prefix="/api/admin/aimodels", tags=["admin-ai"])


class ProviderBalanceInput(BaseModel):
    # Decimal strings keep administrator-entered currency exact.
    name: str | None = Field(default=None, max_length=100)
    initial_balance: Decimal | None = Field(default=None, ge=0, max_digits=20, decimal_places=6, allow_inf_nan=False)
    balance: Decimal | None = Field(default=None, ge=0, max_digits=20, decimal_places=6, allow_inf_nan=False)
    expected_balance: Decimal | None = Field(default=None, max_digits=20, decimal_places=6, allow_inf_nan=False)
    daily_cost: Decimal | None = Field(default=None, ge=0, allow_inf_nan=False)  # Old clients: accepted, no synthetic debits.
    alert_email: str | None = Field(default=None, max_length=254)
    enabled: bool | None = None
    note: str = Field(default="", max_length=300)


class ProviderRechargeInput(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=20, decimal_places=6, allow_inf_nan=False)
    request_id: UUID
    note: str = Field(default="", max_length=300)


class ProviderCostInput(BaseModel):
    cost_cny: Decimal = Field(ge=0, max_digits=20, decimal_places=6, allow_inf_nan=False)
    note: str = Field(min_length=1, max_length=300)


@provider_router.post(f"/{PROVIDER_CODE}/sync")
@django_db_connection
def sync_gateway_models(_admin: AdminIdentity = ADMIN_REQUIRED):
    from applications.hidata_backend.hidata_common_backend.src.service.hispeed_gateway import refresh_catalog

    return success_response({"count": refresh_catalog()}, "已同步")


@provider_router.get("/usage")
@django_db_connection
def provider_usage(
    start_date: date | None = None,
    end_date: date | None = None,
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    from applications.hidata_backend.hidata_manage_backend.src.service.provider_usage_service import (
        ProviderUsageService,
    )

    return success_response(
        ProviderUsageService.report(start_date, end_date), "查询成功"
    )


@provider_router.get("/balances")
@django_db_connection
def provider_balances(_admin: AdminIdentity = ADMIN_REQUIRED):
    from applications.hidata_backend.hidata_common_backend.src.service.provider_balance_service import ProviderBalanceService

    return success_response(ProviderBalanceService.snapshot(), "查询成功")


@provider_router.put("/{code}/balance")
@django_db_connection
def update_provider_balance(code: str, body: ProviderBalanceInput, _admin: AdminIdentity = ADMIN_REQUIRED):
    from applications.hidata_backend.hidata_common_backend.src.service.provider_balance_service import ProviderBalanceService

    return success_response(ProviderBalanceService.upsert(code, body.model_dump(exclude_none=True), actor=f"{_admin.user_id}:{_admin.account}"), "余额配置已保存")


@provider_router.post("/balances/settle")
@django_db_connection
def settle_provider_balances(_admin: AdminIdentity = ADMIN_REQUIRED):
    from applications.hidata_backend.hidata_common_backend.src.service.provider_balance_service import ProviderBalanceService

    return success_response(ProviderBalanceService.settle(), "余额已结算")


@provider_router.post("/{code}/balance/recharge")
@django_db_connection
def recharge_provider_balance(code: str, body: ProviderRechargeInput, admin: AdminIdentity = ADMIN_REQUIRED):
    from applications.hidata_backend.hidata_common_backend.src.service.provider_balance_service import ProviderBalanceService

    return success_response(ProviderBalanceService.recharge(code, body.amount, str(body.request_id),
                            f"{admin.user_id}:{admin.account}", body.note), "充值已记账")


@provider_router.get("/{code}/balance/details")
@django_db_connection
def provider_balance_details(code: str, kind: str = Query(default="calls", pattern="^(calls|transactions)$"),
                             offset: int = Query(default=0, ge=0), limit: int = Query(default=50, ge=1, le=200),
                             admin: AdminIdentity = ADMIN_REQUIRED):
    from applications.hidata_backend.hidata_common_backend.src.service.provider_balance_service import ProviderBalanceService

    return success_response(ProviderBalanceService.details(code, kind, offset, limit), "查询成功")


@provider_router.put("/{code}/balance/calls/{task_id}")
@django_db_connection
def correct_provider_call_cost(code: str, task_id: str, body: ProviderCostInput, admin: AdminIdentity = ADMIN_REQUIRED):
    from applications.hidata_backend.hidata_common_backend.src.service.provider_balance_service import ProviderBalanceService

    return success_response(ProviderBalanceService.correct_cost(code, task_id, body.cost_cny,
                            f"{admin.user_id}:{admin.account}", body.note), "调用成本已校准")


@provider_router.get("")
@django_db_connection
def admin_providers(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=200),
    keyword: str = Query(default="", max_length=128),
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    return success_response(
        ManageService.list_providers(offset=offset, limit=limit, keyword=keyword),
        "查询成功",
    )


@provider_router.post("")
@django_db_connection
def admin_create_provider(
    body: AiProviderSaveSchema,
    request: Request,
    admin: AdminIdentity = ADMIN_REQUIRED,
):
    provider = ManageService.save_provider(
        body.code,
        name=body.name,
        provider_type=body.provider_type,
        config=body.config,
    )
    record_admin_audit(
        admin,
        action="provider.create",
        resource_type="provider",
        resource_id=body.code,
        description=f"创建服务商 {body.code}",
        request_method="POST",
        request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    log_admin_operation(
        admin=admin,
        request=request,
        action="provider.create",
        resource_type="provider",
        resource_id=body.code,
        details={
            "name": body.name,
            "provider_type": body.provider_type,
            "config": body.config,
            "enabled": provider.get("enabled"),
        },
    )
    return success_response(provider, "创建成功")


@provider_router.put("/{provider_code}")
@django_db_connection
def admin_update_provider(
    provider_code: str,
    body: AiProviderSaveSchema,
    request: Request,
    admin: AdminIdentity = ADMIN_REQUIRED,
):
    provider = ManageService.save_provider(
        provider_code,
        name=body.name,
        provider_type=body.provider_type,
        config=body.config,
    )
    record_admin_audit(
        admin,
        action="provider.update",
        resource_type="provider",
        resource_id=provider_code,
        description=f"编辑服务商 {provider_code}",
        request_method="PUT",
        request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    log_admin_operation(
        admin=admin,
        request=request,
        action="provider.update",
        resource_type="provider",
        resource_id=provider_code,
        details={
            "name": body.name,
            "provider_type": body.provider_type,
            "config": body.config,
            "enabled": provider.get("enabled"),
        },
    )
    return success_response(provider, "保存成功")


@provider_router.patch("/{provider_code}/toggle")
@django_db_connection
def admin_toggle_provider(
    provider_code: str,
    request: Request,
    admin: AdminIdentity = ADMIN_REQUIRED,
):
    provider = ManageService.toggle_provider(provider_code)
    action = "provider.disable" if not provider["enabled"] else "provider.enable"
    record_admin_audit(
        admin,
        action=action,
        resource_type="provider",
        resource_id=provider_code,
        request_method="PATCH",
        request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    log_admin_operation(
        admin=admin,
        request=request,
        action=action,
        resource_type="provider",
        resource_id=provider_code,
        details={"enabled": provider.get("enabled")},
    )
    return success_response(provider, "操作成功")


@provider_router.delete("/{provider_code}")
@django_db_connection
def admin_delete_provider(
    provider_code: str,
    request: Request,
    admin: AdminIdentity = ADMIN_REQUIRED,
):
    ManageService.delete_provider(provider_code)
    record_admin_audit(
        admin,
        action="provider.delete",
        resource_type="provider",
        resource_id=provider_code,
        description=f"删除服务商 {provider_code}",
        request_method="DELETE",
        request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    log_admin_operation(
        admin=admin,
        request=request,
        action="provider.delete",
        resource_type="provider",
        resource_id=provider_code,
    )
    return success_response({}, "删除成功")


@model_router.get("")
@django_db_connection
def admin_models(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=200),
    keyword: str = Query(default="", max_length=128),
    _admin: AdminIdentity = ADMIN_REQUIRED,
):
    return success_response(
        ManageService.list_models(offset=offset, limit=limit, keyword=keyword),
        "查询成功",
    )


@model_router.post("")
@django_db_connection
def admin_create_model(
    body: AiModelSaveSchema,
    request: Request,
    admin: AdminIdentity = ADMIN_REQUIRED,
):
    model = ManageService.save_model(
        body.code,
        provider_code=body.provider_code,
        name=body.name,
        model_type=body.model_type,
        input_types=body.input_types,
        output_types=body.output_types,
        default_params=body.default_params,
        pricing_config=body.pricing_config,
    )
    record_admin_audit(
        admin,
        action="model.create",
        resource_type="model",
        resource_id=body.code,
        description=f"创建模型 {body.code}",
        request_method="POST",
        request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    log_admin_operation(
        admin=admin,
        request=request,
        action="model.create",
        resource_type="model",
        resource_id=body.code,
        details={
            "provider_code": body.provider_code,
            "name": body.name,
            "model_type": body.model_type,
            "enabled": model.get("enabled"),
        },
    )
    return success_response(model, "创建成功")


@model_router.put("/{model_code}")
@django_db_connection
def admin_update_model(
    model_code: str,
    body: AiModelSaveSchema,
    request: Request,
    admin: AdminIdentity = ADMIN_REQUIRED,
):
    model = ManageService.save_model(
        model_code,
        provider_code=body.provider_code,
        name=body.name,
        model_type=body.model_type,
        input_types=body.input_types,
        output_types=body.output_types,
        default_params=body.default_params,
        pricing_config=body.pricing_config,
    )
    record_admin_audit(
        admin,
        action="model.update",
        resource_type="model",
        resource_id=model_code,
        description=f"编辑模型 {model_code}",
        request_method="PUT",
        request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    log_admin_operation(
        admin=admin,
        request=request,
        action="model.update",
        resource_type="model",
        resource_id=model_code,
        details={
            "provider_code": body.provider_code,
            "name": body.name,
            "model_type": body.model_type,
            "enabled": model.get("enabled"),
        },
    )
    return success_response(model, "保存成功")


@model_router.patch("/{model_code}/toggle")
@django_db_connection
def admin_toggle_model(
    model_code: str,
    request: Request,
    admin: AdminIdentity = ADMIN_REQUIRED,
):
    model = ManageService.toggle_model(model_code)
    action = "model.disable" if not model["enabled"] else "model.enable"
    record_admin_audit(
        admin,
        action=action,
        resource_type="model",
        resource_id=model_code,
        request_method="PATCH",
        request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    log_admin_operation(
        admin=admin,
        request=request,
        action=action,
        resource_type="model",
        resource_id=model_code,
        details={"enabled": model.get("enabled")},
    )
    return success_response(model, "操作成功")


@model_router.delete("/{model_code}")
@django_db_connection
def admin_delete_model(
    model_code: str,
    request: Request,
    admin: AdminIdentity = ADMIN_REQUIRED,
):
    ManageService.delete_model(model_code)
    record_admin_audit(
        admin,
        action="model.delete",
        resource_type="model",
        resource_id=model_code,
        description=f"删除模型 {model_code}",
        request_method="DELETE",
        request_path=str(request.url.path),
        ip_address=request.client.host if request.client else "",
        user_agent=request.headers.get("user-agent") or "",
    )
    log_admin_operation(
        admin=admin,
        request=request,
        action="model.delete",
        resource_type="model",
        resource_id=model_code,
    )
    return success_response({}, "删除成功")
