"""Immutable model releases, activated under the same lock used for submission."""
from copy import deepcopy

from django.db.models import Max

from ..model.open_platform_model import OpenModelPublicationVersion
from ..utils.exception import BusinessException


PUBLICATION_FIELDS = (
    "model_id", "task_type", "open_image_connection_id", "open_media_connection_id",
    "display_name", "description", "defaults", "parameters", "input_schema",
)


def snapshot(row):
    values = {name: deepcopy(getattr(row, name)) for name in PUBLICATION_FIELDS}
    for name in ("open_image_connection_id", "open_media_connection_id"):
        values[name] = str(values[name]) if values[name] else None
    values["model_code"] = row.model.code
    values["pricing_config"] = deepcopy(row.model.pricing_config or {})
    return values


def record_initial(row, *, retail_multiplier=None):
    """Caller holds the publication lock, or has just inserted the publication."""
    initial = snapshot(row)
    if retail_multiplier is not None:
        from .open_platform_pricing import multiplier
        initial['retail_multiplier'] = multiplier({'retail_multiplier': retail_multiplier})
    return OpenModelPublicationVersion.objects.get_or_create(
        publication=row, version=row.active_version, defaults={
            "snapshot": initial, "model_id": row.model_id,
            "open_image_connection_id": row.open_image_connection_id,
            "open_media_connection_id": row.open_media_connection_id,
        },
    )[0]


def check_expected(row, expected):
    if row.active_version != expected:
        raise BusinessException("模型版本已变化，请刷新后重试", 409)


def active_snapshot(row, *, strict=False):
    revision = OpenModelPublicationVersion.objects.filter(publication=row, version=row.active_version).first()
    if revision:
        return deepcopy(revision.snapshot)
    if strict and (row.active_version != 1 or OpenModelPublicationVersion.objects.filter(publication=row).exists()):
        # Only the original, never-versioned publication can use the legacy rule.
        raise BusinessException("当前模型版本记录缺失", 503)
    return snapshot(row)


def preserve_retail_price(values, previous):
    """A supplier/parameter update must not reset an administrator's sale rule."""
    if previous.get("retail_multiplier") is not None:
        values["retail_multiplier"] = previous["retail_multiplier"]
    return values


def append(row, values):
    record_initial(row)
    current_max = OpenModelPublicationVersion.objects.filter(publication=row).aggregate(value=Max("version"))["value"]
    version = (current_max or 0) + 1
    return OpenModelPublicationVersion.objects.create(
        publication=row, version=version, snapshot=values, model_id=values["model_id"],
        open_image_connection_id=values["open_image_connection_id"],
        open_media_connection_id=values["open_media_connection_id"],
    )


def apply(row, version):
    for name in PUBLICATION_FIELDS:
        setattr(row, name, deepcopy(version.snapshot[name]))
    row.active_version = version.version
    row.save(update_fields=[*PUBLICATION_FIELDS, "active_version", "updated_at"])
    return row


def view(version):
    """Management view intentionally excludes supplier credentials and model internals."""
    data = version.snapshot
    connected = bool(data["open_image_connection_id"] or data["open_media_connection_id"])
    from .open_platform_pricing import multiplier
    return {
        "version": version.version, "created_at": version.created_at,
        "model_code": data["model_code"], "task_type": data["task_type"],
        "connection_id": data["open_image_connection_id"], "media_connection_id": data["open_media_connection_id"],
        "display_name": data["display_name"], "description": data["description"],
        "parameters": deepcopy(data["parameters"]), "defaults": deepcopy(data["defaults"]),
        "input_schema": deepcopy(data.get("input_schema") or {}),
        "retail_multiplier": data.get("retail_multiplier"),
        "effective_retail_multiplier": multiplier(data),
        "provider_pricing_rule": deepcopy(data["pricing_config"].get("quote_rule")) if connected else None,
    }
