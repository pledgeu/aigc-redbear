"""Admin-only model visibility and provider preference, stored in existing configs."""

from applications.hidata_backend.shared.providers import hispeed
from django.db import transaction
from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel
from applications.hidata_backend.hidata_common_backend.src.model.system_model import (
    SystemConfig,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import (
    ModelAccess,
    ProviderPolicy,
    access_key,
    family_routes,
    provider_policy_report,
    read_access,
    read_provider_policy,
    route_key,
    FAMILY_ROUTES,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.commercial_controller import (
    audit,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.dependencies import (
    ADMIN_REQUIRED,
)
from applications.hidata_backend.hidata_manage_backend.src.schema import (
    success_response,
)
from applications.hidata_backend.hidata_manage_backend.src.service.ai_config_service import (
    AiConfigManageService,
)
from applications.hidata_backend.hidata_manage_backend.src.utils import AdminIdentity

router = APIRouter(prefix="/api/admin")


class Visibility(BaseModel):
    model_config = ConfigDict(extra="forbid")
    is_hidden: bool


class AccessUsers(BaseModel):
    model_config = ConfigDict(extra="forbid")
    allowed_user_ids: list[int]
    hidden_user_ids: list[int] = []


def save_access(code, update, admin):
    with transaction.atomic():
        model = (
            AiConfigManageService.models().select_for_update(of=("self",))
            .select_related("provider")
            .filter(code=code)
            .first()
        )
        if not model:
            raise BusinessException("模型不存在", status_code=404)
        before = read_access(code).model_dump()
        saved = ModelAccess.model_validate({**before, **update}).model_dump()
        ids = set(saved["allowed_user_ids"] + saved["hidden_user_ids"])
        if ids and User.objects.filter(id__in=ids).count() != len(ids):
            raise BusinessException("指定用户不存在", status_code=422)
        SystemConfig.objects.update_or_create(
            config_key=access_key(code),
            defaults={
                "config_value": saved,
                "status": 1,
                "is_public": False,
                "description": f"模型可见性 {code}",
            },
        )
        audit(admin, "model.access.update", code, before, saved)
        return success_response(
            AiConfigManageService.serialize_model(model),
            "已保存，下次查询和新任务立即生效",
        )


@router.patch("/aimodels/{model_code}/visibility")
@django_db_connection
def visibility(
    model_code: str, body: Visibility, admin: AdminIdentity = ADMIN_REQUIRED
):
    return save_access(model_code, body.model_dump(), admin)


@router.patch("/aimodels/{model_code}/access")
@django_db_connection
def access(model_code: str, body: AccessUsers, admin: AdminIdentity = ADMIN_REQUIRED):
    return save_access(model_code, body.model_dump(), admin)


@router.get("/model-provider-routes")
@django_db_connection
def list_policies(_admin: AdminIdentity = ADMIN_REQUIRED):
    if hispeed.uses_hispeed_catalog():
        return success_response([], "查询成功")
    return success_response([provider_policy_report(family) for family in FAMILY_ROUTES], "查询成功")


@router.get("/model-provider-routes/{family}")
@django_db_connection
def get_policy(family: str, _admin: AdminIdentity = ADMIN_REQUIRED):
    return success_response(provider_policy_report(family), "查询成功")


@router.put("/model-provider-routes/{family}")
@django_db_connection
def save_policy(
    family: str, body: ProviderPolicy, admin: AdminIdentity = ADMIN_REQUIRED
):
    routes = family_routes(family)
    if set(body.enabled_provider_codes) - set(routes):
        raise BusinessException("模型家族不支持该服务商", status_code=422)
    with transaction.atomic():
        # Lock a stable existing model so simultaneous first writes are serialized.
        list(
            AiModel.objects.select_for_update()
            .filter(code__in=[code for codes in routes.values() for code in codes])
            .order_by("id")
        )
        before = read_provider_policy(family)
        # Older open admin pages omit the new fields. Preserve the saved strategy.
        body = ProviderPolicy.model_validate({
            **(before.model_dump() if before else {}),
            **body.model_dump(exclude_unset=True),
        })
        report = provider_policy_report(family)
        available = {
            row["provider_code"] for row in report["routes"] if row["available"]
        }
        if not set(body.enabled_provider_codes).intersection(available):
            raise BusinessException("至少允许一条当前可用的服务商渠道", status_code=422)
        SystemConfig.objects.update_or_create(
            config_key=route_key(family),
            defaults={
                "config_value": body.model_dump(),
                "status": 1,
                "is_public": False,
                "description": f"{family} 服务商策略",
            },
        )
        audit(
            admin,
            "model.provider_route.update",
            family,
            before.model_dump() if before else None,
            body.model_dump(),
        )
        from applications.hidata_backend.hidata_common_backend.src.service.ai_service import AiService
        transaction.on_commit(AiService.clear_catalog_cache)
    return success_response(
        provider_policy_report(family), "已保存；已接单任务保持原服务商"
    )


@router.get("/logs/health")
@django_db_connection
def health(_admin: AdminIdentity = ADMIN_REQUIRED):
    from applications.hidata_backend.hidata_manage_backend.src.service.operational_health_service import (
        operational_health,
    )

    return success_response(operational_health(), "查询成功")
