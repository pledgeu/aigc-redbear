"""Administrator-only image connections and immutable public model releases."""
import hashlib
from typing import Literal
from decimal import Decimal
from uuid import UUID, uuid4

from django.db import IntegrityError, transaction
from fastapi import APIRouter, Query, Depends
from django.db.models import Q
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from applications.hidata_backend.hidata_common_backend.src.config.django_config import django_db_connection
from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenModelPublication, OpenModelPublicationVersion
from applications.hidata_backend.hidata_common_backend.src.schema.open_platform_schema import TaskType, validate_publication_parameters
from applications.hidata_backend.hidata_common_backend.src.service import open_image_connection_service as connections
from applications.hidata_backend.hidata_common_backend.src.service import open_media_connection_service as media
from applications.hidata_backend.hidata_common_backend.src.service import open_publication_version_service as versions
from applications.hidata_backend.hidata_common_backend.src.service import open_platform_pricing as retail
from applications.hidata_backend.hidata_common_backend.src.service.open_publication_contract import (
    validate_input_schema, provider_pricing_config,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.providers.open_image_protocol import IMAGE_SIZES, IMAGE_QUALITIES, image_parameters
from applications.hidata_backend.hidata_manage_backend.src.controller.dependencies import ADMIN_REQUIRED
from applications.hidata_backend.hidata_manage_backend.src.schema import success_response
from applications.hidata_backend.hidata_manage_backend.src.service import open_platform_catalog as catalog
from applications.hidata_backend.hidata_manage_backend.src.service import record_admin_audit
from applications.hidata_backend.hidata_manage_backend.src.utils import AdminIdentity

@django_db_connection
def require_console_admin(admin: AdminIdentity = ADMIN_REQUIRED):
    from applications.hidata_backend.hidata_common_backend.src.service.open_console_access import require_console_access
    require_console_access(admin.user_id)


router = APIRouter(prefix="/api/admin/open-platform", tags=["admin-open-platform"], dependencies=[Depends(require_console_admin)])


class ConnectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=100)
    base_url: str = Field(min_length=1, max_length=2048)
    upstream_model: str = Field(min_length=1, max_length=200)
    api_key: str | None = Field(default=None, min_length=1, max_length=2048, repr=False)
    secret_ref: str | None = Field(default=None, max_length=100)


class PublicationDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)
    connection_id: UUID | None = None
    media_connection_id: UUID | None = None
    model_code: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9._-]{0,99}$")
    task_type: TaskType = "text_to_image"
    provider_cost_cny: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=6, allow_inf_nan=False)
    defaults: dict = Field(default_factory=dict)
    parameters: dict = Field(default_factory=dict)
    input_schema: dict = Field(default_factory=dict)
    provider_pricing_rule: dict | None = None
    retail_multiplier: Decimal | None = Field(default=None, ge=Decimal('0.01'), le=Decimal('100'),
        allow_inf_nan=False, max_digits=8, decimal_places=4)

    @model_validator(mode="after")
    def validate_source(self):
        if sum(bool(item) for item in (self.model_code, self.connection_id, self.media_connection_id)) != 1:
            raise ValueError("请选择唯一的公开模型来源")
        connected = self.connection_id or self.media_connection_id
        if self.connection_id and self.task_type != "text_to_image":
            raise ValueError("图片连接仅支持文生图")
        if connected and (self.provider_cost_cny is None) == (self.provider_pricing_rule is None):
            raise ValueError("连接模型须配置唯一的固定成本或计价规则")
        if self.model_code and (self.provider_cost_cny is not None or self.provider_pricing_rule is not None):
            raise ValueError("已注册模型沿用当前定价")
        validate_input_schema(self.input_schema, self.parameters, self.defaults, self.task_type)
        if self.provider_pricing_rule is not None:
            provider_pricing_config(self.provider_pricing_rule, self.task_type, self.parameters,
                                    self.defaults, input_schema=self.input_schema)
        return self


class PublicationCreate(PublicationDefinition):
    public_id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{1,99}$")


class PublicationVersionCreate(PublicationDefinition):
    expected_version: int = Field(strict=True, ge=1)
    activate: bool = True


class PublicationVersionActivate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(strict=True, ge=1)


class MediaConnectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str = Field(min_length=1, max_length=100)
    protocol: Literal["wavespeed_v3", "token6688_v1"] = "wavespeed_v3"
    task_type: Literal["text_to_audio", "text_to_video", "image_to_video"]
    base_url: str = Field(max_length=1024)
    upstream_model: str = Field(min_length=1, max_length=180)
    lane_id: str = Field(default="", max_length=160)
    prompt_field: str = "prompt"
    image_field: str = "image"
    parameter_map: dict[str, str] = Field(default_factory=dict, max_length=40)
    api_key: str | None = Field(default=None, min_length=1, max_length=4096, repr=False)
    secret_ref: str | None = Field(default=None, max_length=128)


class PublicationStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


class SupplierCatalogImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_url: str = Field(max_length=1024)
    api_key: str = Field(min_length=1, max_length=4096, repr=False)
    label: str = Field(default="Token6688", min_length=1, max_length=50)
    prefix: str = Field(default="", max_length=30, pattern=r"^[a-z0-9._-]*$")
    sync_removed: bool = Field(default=True, strict=True)


@router.post("/suppliers/token6688/import")
@django_db_connection
def import_supplier_catalog(body: SupplierCatalogImport, admin: AdminIdentity = ADMIN_REQUIRED):
    from applications.hidata_backend.hidata_common_backend.src.service.open_runtime_service import import_catalog
    result = import_catalog(**body.model_dump())
    audit(admin, "open_platform.supplier.import", body.label)
    return success_response(result)


class SupplierRotationPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_connection_id: UUID
    base_url: str = Field(max_length=1024)
    api_key: SecretStr = Field(repr=False)
    public_ids: list[str] | None = Field(default=None, max_length=500)


class SupplierRotationApply(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_token: str = Field(min_length=1, max_length=200000, repr=False)
    api_key: SecretStr = Field(repr=False)
    confirmed: bool = Field(strict=True)


@router.get("/suppliers/token6688/sources")
@django_db_connection
def supplier_sources(_admin: AdminIdentity = ADMIN_REQUIRED):
    from applications.hidata_backend.hidata_common_backend.src.service import open_supplier_rotation as rotation
    return success_response(rotation.sources())


@router.post("/suppliers/token6688/rotation/preview")
@django_db_connection
def preview_supplier_rotation(body: SupplierRotationPreview, _admin: AdminIdentity = ADMIN_REQUIRED):
    from applications.hidata_backend.hidata_common_backend.src.service import open_supplier_rotation as rotation
    return success_response(rotation.preview(source_connection_id=body.source_connection_id, base_url=body.base_url,
        api_key=body.api_key.get_secret_value(), public_ids=body.public_ids))


@router.post("/suppliers/token6688/rotation/apply")
@django_db_connection
def apply_supplier_rotation(body: SupplierRotationApply, admin: AdminIdentity = ADMIN_REQUIRED):
    from applications.hidata_backend.hidata_common_backend.src.service import open_supplier_rotation as rotation
    result = rotation.apply(preview_token=body.preview_token, api_key=body.api_key.get_secret_value(), confirmed=body.confirmed)
    audit(admin, "open_platform.supplier.rotate", result["operation_id"])
    return success_response(result)


def publication_view(row, *, hidden=None, snapshot=None):
    price = retail.public_price(versions.active_snapshot(row) if snapshot is None else snapshot)
    return {
        "public_id": row.public_id, "display_name": row.display_name,
        "description": row.description, "model_code": row.model.code,
        "task_type": getattr(row, "task_type", "text_to_image"),
        "hidden": row.public_id in (operations.hidden_models() if hidden is None else hidden),
        "retail_multiplier": price["multiplier"], "retail_price_source": price["source"],
        "default_retail_multiplier": price["default_multiplier"],
        "enabled": row.enabled, "defaults": row.defaults, "parameters": row.parameters,
        "input_schema": getattr(row, "input_schema", {}), "active_version": getattr(row, "active_version", 1),
        "media_connection_id": str(getattr(row, "open_media_connection_id", None)) if getattr(row, "open_media_connection_id", None) else None,
        "connection_id": str(row.open_image_connection_id) if row.open_image_connection_id else None,
        "created_at": row.created_at.isoformat(),
    }


def audit(admin, action, resource):
    record_admin_audit(
        admin, action=action, resource_type="open_platform", resource_id=str(resource)[:100],
        description=action,
    )


@router.get("/connections")
@django_db_connection
def list_connections(_admin: AdminIdentity = ADMIN_REQUIRED):
    return success_response({"items": [connections.connection_view(row) for row in connections.list_connections()]})


@router.post("/connections", status_code=201)
@django_db_connection
def create_connection(body: ConnectionCreate, admin: AdminIdentity = ADMIN_REQUIRED):
    connection = connections.create_connection(**body.model_dump())
    audit(admin, "open_platform.connection.create", connection.id)
    return success_response(connections.connection_view(connection))


@router.post("/connections/{connection_id}/test")
@django_db_connection
def test_connection(connection_id: UUID, _admin: AdminIdentity = ADMIN_REQUIRED):
    return success_response(connections.probe_connection(connections.get_connection(connection_id)))


@router.patch("/connections/{connection_id}")
@django_db_connection
def set_image_connection(connection_id: UUID, body: PublicationStatus, admin: AdminIdentity = ADMIN_REQUIRED):
    row = connections.get_connection(connection_id)
    row.enabled = body.enabled
    if body.enabled:
        connections.probe_connection(row)
    row.save(update_fields=["enabled"])
    audit(admin, "open_platform.connection.status", row.id)
    return success_response(connections.connection_view(row))


@router.get("/media-connections")
@django_db_connection
def list_media_connections(_admin: AdminIdentity = ADMIN_REQUIRED):
    return success_response({"items": [media.view(row) for row in media.OpenMediaConnection.objects.order_by("-created_at")]})


@router.post("/media-connections", status_code=201)
@django_db_connection
def create_media_connection(body: MediaConnectionCreate, admin: AdminIdentity = ADMIN_REQUIRED):
    row = media.create(**body.model_dump())
    audit(admin, "open_platform.media_connection.create", row.id)
    return success_response(media.view(row))


@router.post("/media-connections/{connection_id}/test")
@django_db_connection
def test_media_connection(connection_id: UUID, _admin: AdminIdentity = ADMIN_REQUIRED):
    return success_response(media.probe(media.get(connection_id)))


@router.patch("/media-connections/{connection_id}")
@django_db_connection
def set_media_connection(connection_id: UUID, body: PublicationStatus, admin: AdminIdentity = ADMIN_REQUIRED):
    row = media.get(connection_id)
    row.enabled = body.enabled
    if body.enabled:
        media.probe(row)
    row.save(update_fields=["enabled"])
    audit(admin, "open_platform.media_connection.status", row.id)
    return success_response(media.view(row))


@router.get("/models")
@django_db_connection
def list_publications(_admin: AdminIdentity = ADMIN_REQUIRED, q: str = Query(default="", max_length=100),
                      offset: int = Query(default=0, ge=0), limit: int = Query(default=50, ge=1, le=200)):
    query = OpenModelPublication.objects.select_related("model").order_by("-created_at", "-id")
    if q:
        query = query.filter(Q(public_id__icontains=q) | Q(display_name__icontains=q))
    rows = list(query[offset:offset + limit])
    snapshots = {(v.publication_id, v.version): v.snapshot for v in OpenModelPublicationVersion.objects.filter(
        publication_id__in=[row.pk for row in rows], version__in={row.active_version for row in rows})}
    hidden = operations.hidden_models()
    return success_response({"items": [publication_view(row, hidden=hidden,
        snapshot=snapshots.get((row.pk, row.active_version), {})) for row in rows], "total": query.count()})


@router.get("/eligible-models")
@django_db_connection
def list_eligible_models(_admin: AdminIdentity = ADMIN_REQUIRED):
    return success_response({"items": catalog.eligible_operations(catalog.registered_models())})


def _connected_image_model(body):
    connection = connections.get_connection(body.connection_id)
    parameters = body.parameters or body.input_schema.get("properties", {})
    if set(parameters) - {"size", "quality"}:
        raise BusinessException("此协议只支持公开尺寸与质量参数", 422)
    for name, allowed in (("size", IMAGE_SIZES), ("quality", IMAGE_QUALITIES)):
        rule = parameters.get(name)
        if rule is not None and (not isinstance(rule, dict) or rule.get("type") != "string" or not rule.get("enum") or not set(rule["enum"]).issubset(allowed)):
            raise BusinessException("请按图片协议配置参数枚举", 422)
    try:
        image_parameters(body.defaults)
    except ValueError:
        raise BusinessException("默认尺寸或质量不受支持", 422) from None
    connections.probe_connection(connection)
    provider, _ = AiProvider.objects.get_or_create(
        code="openai_images_v1", defaults={"name": "开放平台图片连接", "provider_type": "image"},
    )
    if provider.status != 1:
        raise BusinessException("图片协议服务商已停用", 409)
    pricing = _pricing_config(body)
    model = AiModel.objects.create(
        code=f"openimg-{uuid4().hex}", name=body.display_name, provider=provider,
        model_type="image", input_types=["text"], output_types=["image"],
        default_params={"n": 1},
        pricing_config=pricing,
    )
    return model, connection.id


def _connected_media_model(body):
    connection = media.get(body.media_connection_id)
    media.validate_publication(connection, body.task_type, body.parameters, body.defaults, input_schema=body.input_schema)
    checked = media.probe(connection)
    media.validate_upstream_contract(connection, body.parameters, body.defaults, checked, input_schema=body.input_schema)
    kind = "audio" if body.task_type == "text_to_audio" else "video"
    provider, _ = AiProvider.objects.get_or_create(code="open_media_v1", defaults={"name": "开放平台音视频连接", "provider_type": "mixed"})
    if provider.status != 1:
        raise BusinessException("音视频连接服务商已停用", 409)
    return AiModel.objects.create(code=f"openmedia-{uuid4().hex}", name=body.display_name, provider=provider,
        model_type=kind, input_types=["text", "image"] if body.task_type == "image_to_video" else ["text"],
        output_types=[kind], default_params=body.defaults,
        pricing_config=_pricing_config(body))


def _pricing_config(body):
    rule = body.provider_pricing_rule or {"strategy": "fixed", "price": str(body.provider_cost_cny)}
    return provider_pricing_config(rule, body.task_type, body.parameters, body.defaults, input_schema=body.input_schema)


def _publication_values(body):
    if body.model_code == "dreamkey-seedance-2-5":
        if body.retail_multiplier not in {None, Decimal("1.6")}:
            raise BusinessException("Seedance 2.5 按成本×1.6定价", 422)
        body.retail_multiplier = Decimal("1.6")
    requested_parameters = body.parameters or body.input_schema.get("properties", {})
    if body.media_connection_id:
        model = _connected_media_model(body)
        connection_id = None
        parameters, defaults = requested_parameters, body.defaults
    elif body.model_code:
        model = catalog.registered_models().filter(code=body.model_code).first()
        if model is None:
            raise BusinessException("注册模型未启用或不允许作为此来源", 422)
        checked_parameters = requested_parameters
        if body.input_schema:
            if any(not isinstance(spec, dict) for spec in requested_parameters.values()):
                raise BusinessException("已注册模型只支持其公布的标量参数定义", 422)
            # Keep descriptive Schema metadata in the publication while checking
            # the registered adapter's scalar capabilities through its existing rules.
            checked_parameters = {name: {key: value for key, value in spec.items()
                                        if key in {"type", "enum", "minimum", "maximum", "default"}}
                                  for name, spec in requested_parameters.items()}
        parameters, defaults = catalog.registered_contract(model, body.task_type, checked_parameters, body.defaults)
        if body.input_schema:
            parameters = requested_parameters
        connection_id = None
    else:
        model, connection_id = _connected_image_model(body)
        parameters, defaults = requested_parameters, body.defaults
    schema = validate_input_schema(body.input_schema, parameters, defaults, body.task_type)
    return dict(model=model, display_name=body.display_name, description=body.description, defaults=defaults,
                parameters=parameters, input_schema=schema, task_type=body.task_type, enabled=True,
                open_image_connection_id=connection_id, open_media_connection_id=body.media_connection_id)


@router.post("/models", status_code=201)
@django_db_connection
def create_publication(body: PublicationCreate, admin: AdminIdentity = ADMIN_REQUIRED):
    # The unique public name and internal task model remain stable for old clients.
    try:
        with transaction.atomic():
            if OpenModelPublication.objects.filter(public_id=body.public_id).exists():
                raise BusinessException("公开模型名已存在，请使用新的版本名称", 409)
            row = OpenModelPublication.objects.create(public_id=body.public_id, **_publication_values(body))
            versions.record_initial(row, retail_multiplier=body.retail_multiplier)
            audit(admin, "open_platform.model.publish", row.public_id)
    except IntegrityError:
        if OpenModelPublication.objects.filter(public_id=body.public_id).exists():
            raise BusinessException("公开模型名已存在，请使用新的版本名称", 409) from None
        raise
    return success_response(publication_view(row))


def _locked_publication(public_id):
    row = OpenModelPublication.objects.select_for_update().select_related("model__provider").filter(public_id=public_id).first()
    if row is None:
        raise BusinessException("公开模型不存在", 404)
    return row


@router.get("/models/{public_id}/versions")
@django_db_connection
def list_publication_versions(public_id: str, _admin: AdminIdentity = ADMIN_REQUIRED):
    with transaction.atomic():
        row = _locked_publication(public_id)
        versions.record_initial(row)
        items = [versions.view(version) for version in OpenModelPublicationVersion.objects.filter(publication=row).order_by("-version")]
    return success_response({"active_version": row.active_version, "items": items})


@router.post("/models/{public_id}/versions", status_code=201)
@django_db_connection
def create_publication_version(public_id: str, body: PublicationVersionCreate, admin: AdminIdentity = ADMIN_REQUIRED):
    with transaction.atomic():
        row = _locked_publication(public_id)
        versions.check_expected(row, body.expected_version)
        if body.task_type != row.task_type:
            raise BusinessException("同一公开模型的版本须保持任务类型一致", 422)
        values = _publication_values(body)
        candidate = OpenModelPublication(public_id=row.public_id, **values)
        snapshot = versions.preserve_retail_price(versions.snapshot(candidate), versions.active_snapshot(row))
        if 'retail_multiplier' in body.model_fields_set:
            if body.retail_multiplier is None:
                snapshot.pop('retail_multiplier', None)
            else:
                snapshot['retail_multiplier'] = retail.multiplier({'retail_multiplier': body.retail_multiplier})
        revision = versions.append(row, snapshot)
        if body.activate:
            versions.apply(row, revision)
        audit(admin, "open_platform.model.version.create", f"{row.public_id}:{revision.version}")
    return success_response({"active_version": row.active_version, "version": versions.view(revision)})


@router.post("/models/{public_id}/versions/{version}/activate")
@django_db_connection
def activate_publication_version(public_id: str, version: int, body: PublicationVersionActivate, admin: AdminIdentity = ADMIN_REQUIRED):
    with transaction.atomic():
        row = _locked_publication(public_id)
        versions.check_expected(row, body.expected_version)
        versions.record_initial(row)
        revision = OpenModelPublicationVersion.objects.filter(publication=row, version=version).first()
        if revision is None:
            raise BusinessException("模型版本不存在", 404)
        candidate = OpenModelPublication(public_id=row.public_id, **{key: revision.snapshot[key] for key in versions.PUBLICATION_FIELDS})
        _validate_available(candidate)
        versions.apply(row, revision)
        audit(admin, "open_platform.model.version.activate", f"{row.public_id}:{revision.version}")
    return success_response(publication_view(row))


def _validate_available(row):
    if row.model.status != 1 or row.model.provider is None or row.model.provider.status != 1:
        raise BusinessException("请先启用对应模型与服务商", 409)
    if getattr(row, "open_media_connection_id", None):
        media.validate_publication(media.get(row.open_media_connection_id), row.task_type, row.parameters,
                                   row.defaults, input_schema=getattr(row, "input_schema", {}))
    elif row.open_image_connection_id:
        if not connections.get_connection(row.open_image_connection_id).enabled:
            raise BusinessException("对应连接已停用，请发布新的连接版本", 409)
    else:
        catalog.registered_contract(row.model, row.task_type, row.parameters, row.defaults)


@router.patch("/models/{public_id}")
@django_db_connection
def set_publication_status(public_id: str, body: PublicationStatus, admin: AdminIdentity = ADMIN_REQUIRED):
    with transaction.atomic():
        row = OpenModelPublication.objects.select_related("model__provider").select_for_update(of=("self",)).filter(public_id=public_id).first()
        if row is None:
            raise BusinessException("公开模型不存在", 404)
        if body.enabled:
            _validate_available(row)
        row.enabled = body.enabled
        row.supplier_sync_state = {}
        row.save(update_fields=["enabled", "supplier_sync_state", "updated_at"])
    audit(admin, "open_platform.model.enable" if body.enabled else "open_platform.model.disable", public_id)
    return success_response(publication_view(row))


from applications.hidata_backend.hidata_common_backend.src.service import open_platform_operations as operations

class TierAssignment(BaseModel):
    model_config = ConfigDict(extra='forbid')
    tier: str = Field(min_length=1, max_length=31)

class ModelVisibility(BaseModel):
    model_config = ConfigDict(extra='forbid')
    hidden: bool = Field(strict=True)

class RetailPrice(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_version: int = Field(strict=True, ge=1)
    multiplier: Decimal | None = Field(ge=Decimal('0.01'), le=Decimal('100'), allow_inf_nan=False, max_digits=8, decimal_places=4)

@router.get('/operations')
@django_db_connection
def get_operations(_admin: AdminIdentity = ADMIN_REQUIRED):
    return success_response(operations.policy().model_dump())

@router.put('/operations')
@django_db_connection
def update_operations(body: operations.Policy, admin: AdminIdentity = ADMIN_REQUIRED):
    with transaction.atomic():
        result = operations.save_policy(body)
        audit(admin, 'open_platform.tiers.update', result['revision'])
    return success_response(result)

@router.get('/users/{user_id}/tier')
@django_db_connection
def get_user_tier(user_id: int, _admin: AdminIdentity = ADMIN_REQUIRED):
    if not operations.User.objects.filter(pk=user_id, status=1).exists():
        raise BusinessException('用户不存在或已停用', 404)
    return success_response(operations.entitlement(user_id))

@router.put('/users/{user_id}/tier')
@django_db_connection
def set_user_tier(user_id: int, body: TierAssignment, admin: AdminIdentity = ADMIN_REQUIRED):
    with transaction.atomic():
        result = operations.assign(user_id, body.tier)
        audit(admin, 'open_platform.user.tier', user_id)
    return success_response(result)


@router.get('/users/{user_id}/limits')
@django_db_connection
def get_user_limits(user_id: int, _admin: AdminIdentity = ADMIN_REQUIRED):
    return success_response(operations.user_limits(user_id))


@router.put('/users/{user_id}/limits')
@django_db_connection
def set_user_limits(user_id: int, body: operations.UserLimits, admin: AdminIdentity = ADMIN_REQUIRED):
    with transaction.atomic():
        before, result = operations.save_user_limits(user_id, body)
        record_admin_audit(
            admin, action='open_platform.user.limits', resource_type='user', resource_id=str(user_id),
            description='恢复用户等级额度' if body.override is None else '调整用户并发与提交额度',
            metadata={'before': before, 'after': result},
        )
    return success_response(result)


@router.patch('/models/{public_id}/visibility')
@django_db_connection
def set_visibility(public_id: str, body: ModelVisibility, admin: AdminIdentity = ADMIN_REQUIRED):
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
    with transaction.atomic():
        _locked_publication(public_id)
        SystemConfig.objects.update_or_create(config_key='hispeed.hidden.' + hashlib.sha256(public_id.encode()).hexdigest(),
            defaults={'config_value': {'hidden': body.hidden, 'public_id': public_id}, 'is_public': False, 'status': 1})
        audit(admin, 'open_platform.model.visibility', public_id)
    return success_response({'hidden': body.hidden})

@router.put('/models/{public_id}/retail-price')
@django_db_connection
def set_retail_price(public_id: str, body: RetailPrice, admin: AdminIdentity = ADMIN_REQUIRED):
    with transaction.atomic():
        row = _locked_publication(public_id)
        versions.check_expected(row, body.expected_version)
        if row.model.code == "dreamkey-seedance-2-5" and body.multiplier != Decimal("1.6"):
            raise BusinessException("Seedance 2.5 按成本×1.6定价", 422)
        snapshot = versions.active_snapshot(row)
        if body.multiplier is None:
            snapshot.pop('retail_multiplier', None)
        else:
            snapshot['retail_multiplier'] = retail.multiplier({'retail_multiplier': body.multiplier})
        revision = versions.append(row, snapshot)
        versions.apply(row, revision)
        row.supplier_sync_state = {}
        row.save(update_fields=['supplier_sync_state'])
        audit(admin, 'open_platform.model.retail_price', f'{public_id}:{revision.version}')
    return success_response(publication_view(row))


from applications.hidata_backend.hidata_common_backend.src.controller.open_chat_admin_controller import routes as chat_reconciliation_routes
router.include_router(chat_reconciliation_routes(ADMIN_REQUIRED))
