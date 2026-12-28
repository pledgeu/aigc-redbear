"""Live HiSpeed catalog reads and the publication lock for paid submissions."""
from django.db import connection, transaction
from django.db.models import OuterRef, Q, Subquery

from applications.hidata_backend.shared.providers.open_image_protocol import PROTOCOL as IMAGE_PROTOCOL
from applications.hidata_backend.shared.providers.open_runtime_protocol import PROTOCOL as RUNTIME_PROTOCOL
from ..model.ai_model import AiModel, AiProvider
from ..model.open_image_connection_model import OpenImageConnection
from ..model.open_media_connection_model import OpenMediaConnection
from ..model.open_platform_model import OpenModelPublication, OpenModelPublicationVersion
from ..schema.open_platform_schema import PARAMETERS_BY_TASK
from ..utils.exception import BusinessException
from .generation_policy import GENERATION_TASK_RULES
from .open_platform_operations import hidden_models
from .open_platform_pricing import multiplier


_OUTPUT_HELP = {
    "doubao-seedream-5-5": {"resolution": "按 2K 档位生成，实际像素尺寸会随宽高比和生成结果变化。"},
    "muse-video": {"resolution": "按 720p 档位生成，实际像素尺寸以成片为准。"},
    "music": {
        "duration": "目标时长为 10 至 360 秒。填写歌词或选择纯音乐后生效，实际时长会随歌词和编曲浮动。",
        "sample_rate": "新歌原始 MP3 规格与显式指定的采样率或码率不一致时按需转码。转码不会提升原始音质。",
        "bitrate": "设置 MP3 输出码率，单位为比特每秒。",
    },
}


def public_parameter_help(info):
    """Correct inherited catalog hints without modifying the pinned publication or its validation."""
    hints = _OUTPUT_HELP.get(info["id"])
    if not hints:
        return
    parameters = dict(info["parameters"])
    for key, description in hints.items():
        if isinstance(parameters.get(key), dict):
            parameters[key] = {**parameters[key], "description": description}
    info["parameters"] = parameters
    info["input_schema"] = {**info["input_schema"], "properties": parameters}


def _catalog():
    image = OpenImageConnection.objects.filter(enabled=True, protocol=IMAGE_PROTOCOL).values("id")
    media = OpenMediaConnection.objects.filter(enabled=True).values("id")
    native = Q(open_image_connection_id__isnull=True, open_media_connection_id__isnull=True)
    return OpenModelPublication.objects.select_related("model__provider").filter(
        enabled=True, model__status=1, model__provider__status=1, task_type__in=PARAMETERS_BY_TASK,
    ).filter(
        (native & ~Q(model__provider__code__in=(IMAGE_PROTOCOL, "open_media_v1")))
        | Q(open_image_connection_id__in=image, model__provider__code=IMAGE_PROTOCOL, task_type="text_to_image")
        | Q(open_media_connection_id__in=media, model__provider__code="open_media_v1")
    )


def find(public_id, *, lock):
    query = _catalog().filter(public_id=public_id)
    if not lock:
        return query.first()
    if connection.vendor != "postgresql":
        return query.select_for_update(of=("self",)).first()
    if transaction.get_autocommit():
        raise transaction.TransactionManagementError("A paid submission needs an open transaction")

    # Django has no FOR SHARE. Readers of one release may quote concurrently,
    # but admin UPDATE/DELETE must wait for all accepted snapshots to commit.
    # Follow one locked foreign key at a time. A join started before an admin
    # rebind could lock the old model/provider while returning the new route.
    quote = connection.ops.quote_name
    table = quote(OpenModelPublication._meta.db_table)
    model = quote(AiModel._meta.db_table)
    provider = quote(AiProvider._meta.db_table)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT id, model_id FROM {table} WHERE public_id = %s AND enabled FOR SHARE", [public_id])
        locked = cursor.fetchone()
        if not locked:
            return None
        cursor.execute(f"SELECT provider_id FROM {model} WHERE id = %s AND status = 1 FOR SHARE", [locked[1]])
        route = cursor.fetchone()
        if not route or route[0] is None:
            return None
        cursor.execute(f"SELECT id FROM {provider} WHERE id = %s AND status = 1 FOR SHARE", [route[0]])
        if not cursor.fetchone():
            return None
    # An admin might have committed a new version or disabled the route while
    # we waited. Re-evaluate all eligibility predicates after acquiring the lock.
    return query.filter(pk=locked[0]).first()


def task_compatible(row):
    rule = GENERATION_TASK_RULES[row.task_type]
    return (
        row.model.model_type == rule["model_type"]
        and rule["required_input_type"] in (row.model.input_types or [])
        and rule["output_type"] in (row.model.output_types or [])
    )


def _allowed_rows(rows, user_id):
    from ..model.system_model import SystemConfig
    from .model_access_service import ModelAccess, access_key, is_allowed

    # A published route pins a model. Read its live policies once per request.
    keys = {access_key(row.model.code) for row in rows}
    policies = {
        item.config_key: ModelAccess.model_validate(item.config_value)
        for item in SystemConfig.objects.filter(config_key__in=keys, status=1)
    }
    default = ModelAccess()
    for row in rows:
        if is_allowed(policies.get(access_key(row.model.code), default), user_id):
            yield row


def visible(user_id):
    """Yield publications and their public runtime metadata without per-model SQL."""
    retail = OpenModelPublicationVersion.objects.filter(
        publication_id=OuterRef("pk"), version=OuterRef("active_version")
    ).values("snapshot__retail_multiplier")[:1]
    rows = list(
        _catalog().annotate(_retail_multiplier=Subquery(retail))
        .defer("supplier_sync_state", "model__default_params", "model__pricing_config", "model__provider__config")
        .exclude(public_id__in=hidden_models()).order_by("public_id")
    )
    eligible = []
    for row in _allowed_rows(rows, user_id):
        if not task_compatible(row):
            continue
        try:
            # Match single-model lookup even if an imported version has bad pricing.
            multiplier({"retail_multiplier": row._retail_multiplier})
        except BusinessException as error:
            if error.status_code != 503:
                raise
            continue
        eligible.append(row)
    ids = {row.open_media_connection_id for row in eligible if row.open_media_connection_id}
    connections = OpenMediaConnection.objects.filter(
        pk__in=ids, protocol=RUNTIME_PROTOCOL,
    ).only("id", "protocol", "catalog").in_bulk()
    for row in eligible:
        yield row, connections.get(row.open_media_connection_id)
