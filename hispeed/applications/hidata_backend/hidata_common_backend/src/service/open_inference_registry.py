"""Evidence for a release. Only persisted server-side, never part of public JSON."""
import hashlib
import json

from django.db import connection

from ..model.open_image_connection_model import OpenImageConnection
from ..model.open_media_connection_model import OpenMediaConnection
from ..utils.exception import BusinessException
from .open_publication_version_service import active_snapshot
from .open_platform_pricing import multiplier


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def pin_release(row):
    """The publication/model/provider are already locked. Pin the final connection too."""
    for table, pk in ((OpenImageConnection, row.open_image_connection_id),
                      (OpenMediaConnection, row.open_media_connection_id)):
        if not pk:
            continue
        if connection.vendor == "postgresql":
            name = connection.ops.quote_name(table._meta.db_table)
            with connection.cursor() as cur:
                cur.execute(f"SELECT id FROM {name} WHERE id=%s AND enabled FOR SHARE", [pk])
                enabled = cur.fetchone() is not None
        else:
            enabled = table.objects.select_for_update().filter(pk=pk, enabled=True).exists()
        if not enabled:
            raise BusinessException("模型通道暂不可用", 503)
    snapshot = active_snapshot(row, strict=True)
    expected = {
        "model_code": row.model.code, "model_id": row.model_id, "task_type": row.task_type,
        "defaults": row.defaults, "parameters": row.parameters, "input_schema": row.input_schema,
        "open_media_connection_id": str(row.open_media_connection_id) if row.open_media_connection_id else None,
        "open_image_connection_id": str(row.open_image_connection_id) if row.open_image_connection_id else None,
    }
    # Historical versions may predate new optional fields. Never allow an
    # explicitly different model, connection or input contract under one version.
    if any(snapshot[k] != value for k, value in expected.items() if k in snapshot):
        raise BusinessException("模型发布记录与活动版本不一致", 503)
    row._pinned_release = snapshot


def manifest(row, info):
    """Use the same protocol predicates, aliases, schema and defaults as discovery."""
    release = getattr(row, "_pinned_release", None) or active_snapshot(row)
    protocols = {key: {k: value[k] for k in ("available", "stream") if k in value}
                 for key, value in info.get("protocols", {}).items() if isinstance(value, dict)}
    capabilities = {
        "public_id": info["id"], "version": row.active_version, "task_type": row.task_type,
        "provider_code": row.model.provider.code, "model_code": row.model.code,
        "connection": str(row.open_image_connection_id or row.open_media_connection_id or ""),
        "modality": info["modality"], "protocols": protocols,
        "input_digest": fingerprint({k: info[k] for k in ("parameters", "input_schema", "defaults", "file_inputs")}),
        "outputs": sorted(row.model.output_types or []),
    }
    return {
        "schema_version": 1, **capabilities, "capability_digest": fingerprint(capabilities),
        "price_rule_digest": fingerprint({"pricing": release["pricing_config"], "sale": multiplier(release)}),
    }


def price_digest(snapshot):
    """Include the effective currency/point policy and any family overage cap."""
    return fingerprint({k: snapshot.get(k) for k in ("model_pricing", "policy", "commercial")})
