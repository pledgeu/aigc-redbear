"""Opt-in, single-writer Django adapter for the hs_mm tariff and wallet functions.

The caller is an authenticated HiSpeed Caller. Enqueue and input binding hooks may write
to this transaction only. No network dispatch, automatic migration or legacy double charge.
"""

import json
from collections import Counter
from dataclasses import asdict, dataclass
from decimal import Decimal
from hashlib import sha256
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import connection, transaction

from applications.hidata_backend.hidata_common_backend.src.mapper.billing_mapper import (
    BillingMapper,
)
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
    GenerateTask,
)
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
    OpenModelPublication,
)
from applications.hidata_backend.hidata_common_backend.src.model.system_model import (
    SystemConfig,
)
from applications.hidata_backend.hidata_common_backend.src.schema.open_platform_schema import (
    resolve_parameters,
)
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import (
    GlobalPricingPolicySchema,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    open_inference_access as access,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    open_inference_admission as admission,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    open_inference_registry as registry,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    open_key_budget,
    open_webhook_service,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    open_platform_service as legacy,
)
from applications.hidata_backend.hidata_common_backend.src.service.open_platform_errors import (
    OpenError,
)
from applications.hidata_backend.hidata_common_backend.src.service.open_platform_limits import (
    enforce_submission_limits,
)

from . import catalog
from .metering import Item, Receipt, estimate, lines, record_items


@dataclass(frozen=True)
class Accepted:
    request_id: UUID
    task_id: int
    task_number: str
    quoted_points: int
    created: bool


def _digest(payload):
    return sha256(
        json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def _identity(caller, model, client_ip):
    return dict(
        user_id=caller.user_id,
        application_id=caller.app_id,
        key_id=caller.key_id,
        model=model,
        client_ip=client_ip,
    )


def _policy():
    value = SystemConfig.objects.values_list("config_value", flat=True).get(
        config_key="generation_pricing_policy", status=1, is_public=False
    )
    policy = GlobalPricingPolicySchema.model_validate(value)
    if not policy.enabled:
        raise ValueError("Pricing policy disabled")
    return policy


def _locked_release(publication_id):
    # Shared locks allow many owners to use the same release while an edit waits.
    with connection.cursor() as cur:
        cur.execute(
            "SELECT model_id FROM hidata_common.open_model_publications WHERE id=%s AND enabled FOR SHARE",
            [publication_id],
        )
        model = cur.fetchone()
        if model is None:
            raise LookupError("Unpublished model")
        cur.execute(
            "SELECT provider_id FROM hidata_common.ai_models WHERE id=%s AND status=1 FOR SHARE", model
        )
        provider = cur.fetchone()
        if provider is None:
            raise LookupError("Unavailable model")
        cur.execute("SELECT id FROM hidata_common.ai_providers WHERE id=%s AND status=1 FOR SHARE", provider)
        if not cur.fetchone():
            raise LookupError("Unavailable provider")
    return OpenModelPublication.objects.select_related("model__provider").get(pk=publication_id)


def _price(cur, cap, user):
    cur.execute(
        """WITH ctx AS (SELECT statement_timestamp() AS stamp,
        (SELECT plan_id FROM hidata_common.user_subscriptions WHERE user_id=%s AND status='active'
          AND started_at<=statement_timestamp() AND (expired_at IS NULL OR expired_at>statement_timestamp())
          ORDER BY started_at DESC,id DESC LIMIT 1) AS plan)
        SELECT stamp,plan,hs_mm.select_tariff(%s,stamp,plan,NULL) FROM ctx""",
        [user, cap],
    )
    at, plan, tariff = cur.fetchone()
    if tariff is None:
        raise ValueError("No sale tariff")
    return at, plan, tariff


def _image_bound(params):
    n = params.get("max_images", 1)
    if type(n) is not int or not 1 <= n <= 1000:
        raise ValueError("Invalid output bound")
    return (Item("in", "prompt", "text"),) + (
        Item("out", "result", "image", quality=params.get("quality"), resolution=params.get("resolution")),
    ) * n


def _check_ports(cur, cap, items):
    cur.execute(
        "SELECT direction,role,modality,min_count,max_count FROM hs_mm.ports WHERE capability_id=%s", [cap]
    )
    available = {(d, role, media): (low, high) for d, role, media, low, high in cur}
    counts = Counter((item.direction, item.role, item.modality) for item in items)
    if set(counts) - available.keys() or any(
        not lo <= counts[key] <= hi for key, (lo, hi) in available.items()
    ):
        raise ValueError("Expected bound media for every required port")


@transaction.atomic
def submit(
    *,
    caller,
    body,
    idempotency_key,
    operation,
    profile="default",
    execution="async",
    client_ip=None,
    bounds=None,
    counters=None,
    cost_bound_cny=None,
    bind_inputs=None,
    enqueue=None,
    provider_quote=None,
):
    """Admit one task. Bounds and counters are supplied by trusted media adapters only."""
    if not isinstance(idempotency_key, str) or not idempotency_key.strip() or len(idempotency_key) > 128:
        raise ValueError("Stable idempotency key required")
    identity = _identity(caller, body.model, client_ip)
    pub_id = catalog.authorize(**identity, invoke=True)
    payload = body.model_dump(exclude={"input_files"} if not body.input_files else set())
    fingerprint = _digest(payload)
    link, new = legacy._reserve_generation(caller, body, idempotency_key, fingerprint)
    signature = [operation, profile, execution]
    if not new:
        if link.request_hash != fingerprint:
            raise OpenError(409, "idempotency_conflict", "同一幂等键的请求内容不一致")
        if (
            not link.task_id
            or link.task.user_id != caller.user_id
            or catalog.authorize(**_identity(caller, link.public_model, client_ip), invoke=True) != pub_id
        ):
            raise PermissionDenied("Request ownership mismatch")
        if link.snapshot.get("hs_mm") and link.snapshot["hs_mm"]["signature"] != signature:
            raise OpenError(409, "idempotency_conflict", "同一幂等键的能力组合不一致")
        return Accepted(link.pk, link.task_id, link.task.task_id, link.task.quoted_point, False)

    enforce_submission_limits(caller)
    caller = access.bind(caller)
    access.require_write(caller)
    pub = _locked_release(pub_id)
    target = catalog.resolve(**identity, operation=operation, profile=profile, execution=execution)
    if target.publication_id != pub.pk or target.model_id != pub.model_id:
        raise ValueError("Publication changed")
    registry.pin_release(pub)
    params = (resolve_parameters(pub.parameters, pub.defaults, body.parameters)
              if provider_quote is None else provider_quote.params)
    release = dict(
        public_id=target.public_id,
        provider_code=pub.model.provider.code,
        model_code=pub.model.code,
        version=target.version,
        task_type=pub.task_type,
        protocols={},
        capability_id=target.capability_id,
    )
    if provider_quote is not None:
        # The supplier adapter has already validated voice, schema and storage.
        # The quote never comes from the wire. Recheck the release after taking locks.
        q = provider_quote
        if (body.input_files or q.publication_id != pub.pk or q.model_id != pub.model_id
                or q.model != target.public_id or q.version != target.version
                or q.family != target.family or q.operation != operation
                or q.request_digest != registry.fingerprint([caller.user_id, body.prompt, q.params])
                or q.cost_bound_cny != cost_bound_cny
                or str(pub.open_media_connection_id) != q.connection_id
                or q.release.get("model_code") != pub.model.code
                or q.release.get("provider_code") != pub.model.provider.code):
            raise ValueError("Quote does not match the locked release")
        release = dict(q.release, capability_id=target.capability_id)
    decision = admission.enforce(caller, release, params)
    if body.input_files and (bind_inputs is None or bounds is None):
        raise ValueError("Media inputs require authorization and measured bounds")
    if bounds is None:
        if target.family != "image" or operation != "generate":
            raise ValueError("A verified upper bound is required")
        bounds = _image_bound(params)
    bounds = tuple(bounds)
    policy = _policy()
    cap = target.capability_id
    with connection.cursor() as cur:
        _check_ports(cur, cap, bounds)
        cur.execute("SELECT 1 FROM hs_mm.capabilities WHERE id=%s AND enabled FOR SHARE", [cap])
        if not cur.fetchone():
            raise LookupError("Capability disabled")
        cur.execute("SELECT hs_mm.pick_route(%s)", [cap])
        if cur.fetchone()[0] is None:
            raise ValueError("No viable route")
        stamp, plan, tariff = _price(cur, cap, caller.user_id)
        quoted = estimate(
            tariff, bounds, policy.point_value_cny, counters=counters, cost_bound=cost_bound_cny
        )
        if body.max_points is not None and quoted > body.max_points:
            raise OpenError(409, "budget_exceeded", "预计积分超过 max_points")
        if BillingMapper.get_point_account_for_update(caller.user_id) is None:
            raise ValueError("Missing wallet")
        price = {
            "policy": policy.model_dump(mode="json"),
            "model_pricing": pub._pinned_release["pricing_config"],
            "hs_mm": {"tariff": tariff, "capability": cap, "signature": signature},
        }
        price["policy"]["settlement_overage_policy"] = "cap_at_quote"
        cur.execute("SELECT multiplier FROM hs_mm.tariffs WHERE id=%s", [tariff])
        factor = cur.fetchone()[0]
        if provider_quote is not None:
            from django.utils.timezone import now
            if (q.expires_at <= now() or factor != q.multiplier or policy.point_value_cny != q.point_value_cny
                    or quoted != q.quoted_points or quoted <= 0):
                raise ValueError("Requote before reserving points")
            price["hs_mm"]["supplier"] = q.snapshot()
            price["model_pricing"] = q.pricing_snapshot["model_pricing"]
            price["quote_context"] = q.pricing_snapshot.get("quote_context", {})
            price["quote_result"] = dict(q.pricing_snapshot["quote_result"], provider_cost_cny=str(cost_bound_cny))
        if factor is not None:
            if not Decimal("0.01") <= factor <= 100:
                raise ValueError("Price multiplier outside legacy contract")
            price["commercial"] = {
                "source": "hispeed_cost_multiplier",
                "require_cost_receipt": True,
                "sale": {"mode": "multiplier", "multiplier": str(factor)},
            }
        release["effective_price_digest"] = registry.price_digest(price)
        task = GenerateTask.objects.create(
            user_id=caller.user_id,
            model_id=target.model_id,
            task_type=pub.task_type,
            task_id=legacy.GenerateService._generate_task_id(),
            prompt=body.prompt,
            params=params,
            request_hash=fingerprint,
            quoted_point=quoted,
            pricing_snapshot=price,
            input_files=[v.model_dump() for v in body.input_files],
        )
        # Normalize new aliases before legacy quota/visibility aggregations inspect the link.
        link.public_model = target.public_id
        link.task = task
        link.snapshot = {
            "release": release,
            "admission": decision,
            "model_version": target.version,
            "model_code": pub.model.code,
            "parameters": params,
            "task_type": pub.task_type,
            "input_files": task.input_files,
            "hs_mm": price["hs_mm"],
        }
        link.save(update_fields=["task", "snapshot", "public_model"])
        open_key_budget.enforce(caller, task=task)
        cur.execute("SELECT current_setting('hs_mm.client_ip',true)")
        previous = cur.fetchone()[0]
        cur.execute("SELECT set_config('hs_mm.client_ip',%s,true)", [str(client_ip or "")])
        cur.execute(
            """INSERT INTO hs_mm.requests(id,generation_id,application_id,user_id,key_id,capability_id,
                    plan_id,sale_tariff_id,point_value_cny,max_points,created_at)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            [
                link.pk,
                link.pk,
                caller.app_id,
                caller.user_id,
                caller.key_id,
                cap,
                plan,
                tariff,
                policy.point_value_cny,
                body.max_points,
                stamp,
            ],
        )
        cur.execute("SELECT set_config('hs_mm.client_ip',%s,true)", [previous or ""])
        if body.input_files:
            bind_inputs(link.pk, body.input_files)
        cur.execute("SELECT state FROM hs_mm.apply_wallet(%s,'hold')", [link.pk])
        open_webhook_service.reserve(link)
        if enqueue:
            enqueue(task.pk)
    return Accepted(link.pk, task.pk, task.task_id, quoted, True)


@transaction.atomic
def settle(request_id, items, *, counters=None, receipt: Receipt | None = None):
    """Persist trusted measurements, optional final supplier invoice and one capped capture."""
    items = tuple(items)
    proof = _digest(
        {
            "items": [asdict(item) for item in items],
            "counters": counters or {},
            "receipt": [receipt.reference, receipt.currency, str(receipt.amount), str(receipt.fx_to_cny)]
            if receipt
            else None,
        }
    )
    with connection.cursor() as cur:
        cur.execute("SELECT hs_mm.lock_task(%s)", [request_id])
        cur.execute(
            """SELECT q.created_at,q.capability_id,q.sale_tariff_id,r.task_id,r.state,r.charged_points,
                    t.multiplier FROM hs_mm.requests q JOIN hs_mm.reservations r ON r.request_id=q.id
                    JOIN hs_mm.tariffs t ON t.id=q.sale_tariff_id WHERE q.id=%s""",
            [request_id],
        )
        stamp, cap, tariff, task_id, state, charged, multiplier = cur.fetchone()
        task = GenerateTask.objects.get(pk=task_id)
        if state != "held":
            if state != "captured" or task.pricing_snapshot["hs_mm"].get("proof") != proof:
                raise ValueError("Conflicting settlement")
            return charged
        cur.execute(
            """SELECT a.id,a.cost_tariff_id,c.account_id,p.code FROM hs_mm.attempts a
            JOIN hs_mm.channels c ON c.id=a.channel_id JOIN hidata_common.ai_providers p ON p.id=c.provider_id WHERE a.request_id=%s AND a.state='succeeded'""",
            [request_id],
        )
        attempt = cur.fetchone()
        if attempt is None:
            raise ValueError("Missing successful attempt")
        attempt_id, cost_tariff, account, actual_provider = attempt
        task.pricing_snapshot["provider"] = {"code": actual_provider}
        record_items(cur, request_id, stamp, cap, items)
        if receipt:
            locked_fx = {
                "CNY": Decimal(1),
                "USD": Decimal(str(task.pricing_snapshot["policy"]["usd_cny_rate"])),
            }
            if receipt.currency not in locked_fx or receipt.fx_to_cny != locked_fx[receipt.currency]:
                raise ValueError("Receipt FX does not match accepted pricing policy")
            cur.execute(
                """INSERT INTO hs_mm.cost_receipts(attempt_id,receipt_ref,currency,amount,fx_to_cny)
                           VALUES(%s,%s,%s,%s,%s) RETURNING amount*fx_to_cny""",
                [
                    attempt_id,
                    f"{account}/{receipt.reference}",
                    receipt.currency,
                    receipt.amount,
                    receipt.fx_to_cny,
                ],
            )
            cost = str(cur.fetchone()[0])
            task.pricing_snapshot["settlement_result"] = {
                "cost_source": "supplier_receipt",
                "cost_currency": receipt.currency,
                "provider_cost": str(receipt.amount),
                "provider_cost_cny": cost,
                "usage": {"provider_name": actual_provider, "provider_cost_cny": cost},
            }
            if task.pricing_snapshot["hs_mm"].get("supplier"):
                task.pricing_snapshot["settlement_result"]["usage"].update(
                    provider_request_id=task.provider_task_id,
                    usage={"provider_cost_cny":cost,"output_count":1,"generation_calls":1},
                )
        if multiplier is not None and receipt is None:
            raise ValueError("Missing verified cost receipt")
        sequence = 0
        for version, owner in [(tariff, None), (cost_tariff, attempt_id)]:
            if owner is None and multiplier:
                continue
            for line in lines(version, items, counters=counters):
                sequence += 1
                cur.execute(
                    """INSERT INTO hs_mm.bill_lines(accepted_at,request_id,line_no,attempt_id,tariff_id,
                      meter,variant,quantity,source,evidence_ref) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    [
                        stamp,
                        request_id,
                        sequence,
                        owner,
                        version,
                        line.meter,
                        line.variant,
                        line.quantity,
                        line.source,
                        proof,
                    ],
                )
        task.pricing_snapshot["hs_mm"]["proof"] = proof
        task.save(update_fields=["pricing_snapshot"])
        cur.execute("SELECT charged_points FROM hs_mm.capture_request(%s)", [request_id])
        amount = cur.fetchone()[0]
        BillingMapper.get_point_account_for_update(task.user_id)
        return amount


@transaction.atomic
def release(request_id, reason):
    with connection.cursor() as cur:
        cur.execute(
            "SELECT user_id,state FROM hs_mm.apply_wallet(%s,'release',NULL,%s)", [request_id, reason]
        )
        user_id, state = cur.fetchone()
    BillingMapper.get_point_account_for_update(user_id)
    return state


@dataclass(frozen=True)
class Comparison:
    previous: int
    proposed: int
    tariff: int


def compare(request_id, items, *, tariff_id=None, counters=None):
    """Read-only reconciliation, even for an older generation without an hs_mm reservation.

    Never infer a historical version from today's effective time. The caller must explicitly
    select a proposed tariff for pre-migration generations, and supply verified media facts.
    """
    with connection.cursor() as cur:
        cur.execute(
            """SELECT g.public_model,t.cost_point,t.quoted_point,
                         t.pricing_snapshot#>>'{policy,point_value_cny}',
                         t.pricing_snapshot#>>'{settlement_result,provider_cost_cny}',
                         q.sale_tariff_id, t.pricing_snapshot#>>'{settlement_result,cost_source}'
                       FROM hidata_common.open_generations g
                       JOIN hidata_common.generate_tasks t ON t.id=g.task_id
                       LEFT JOIN hs_mm.requests q ON q.generation_id=g.id
                       WHERE g.id=%s AND t.status='success'""",
            [request_id],
        )
        row = cur.fetchone()
        if not row:
            raise LookupError("Successful generation required")
        model, charged, ceiling, value, cost, pinned, source = row
        selected = pinned if tariff_id is None else tariff_id
        cur.execute(
            """SELECT t.capability_id FROM hs_mm.tariffs t
                       JOIN hs_mm.capabilities c ON t.capability_id=c.id
                       JOIN hidata_common.open_model_publications p ON p.id=c.publication_id
                       LEFT JOIN hs_mm.model_aliases a ON a.alias=%s AND a.publication_id=p.id
                       WHERE t.id=%s AND (p.public_id=%s OR a.alias IS NOT NULL)""",
            [model, selected, model],
        )
        found = cur.fetchone()
        if not found or not value:
            raise ValueError("An explicit compatible tariff and historical point value are required")
        items = tuple(items)
        _check_ports(cur, found[0], items)
    projected = estimate(
        selected,
        items,
        Decimal(value),
        counters=counters,
        cost_bound=Decimal(cost) if cost and source == "supplier_receipt" else None,
    )
    return Comparison(charged, min(projected, ceiling), selected)


def report(caller, number, *, client_ip=None):
    """Client-safe lookup. Filter by app and current grants before returning any amounts."""
    with connection.cursor() as cur:
        cur.execute(
            """SELECT g.public_model,r.id,r.status,r.net_points,r.money_state FROM hs_mm.request_report r
                       JOIN hidata_common.open_generations g ON g.id=r.id
                       WHERE r.application_id=%s AND r.user_id=%s AND r.task_id=%s""",
            [caller.app_id, caller.user_id, number],
        )
        row = cur.fetchone()
    if not row:
        raise LookupError("Generation unavailable")
    catalog.authorize(**_identity(caller, row[0], client_ip))
    return dict(
        request_id=row[1], task_id=number, status=row[2], charged_points=int(row[3]), money_state=row[4]
    )


def record_http(
    *,
    occurred_at,
    trace_id,
    kind,
    outcome,
    http_status,
    elapsed_ms,
    request_id=None,
    first_ms=None,
    error_code=None,
):
    """Gateway hook, called after the business transaction commits or rolls back."""
    if connection.in_atomic_block:
        raise RuntimeError("HTTP telemetry must not share the wallet transaction")
    paths = {
        "submit": "/api/open/v1/generations",
        "quote": "/api/open/v1/quotes",
        "poll": "/api/open/v1/generations/{task_id}",
        "download": "/api/open/v1/generations/{task_id}/outputs/{file_id}",
    }
    if error_code is not None and (
        not error_code.isascii() or not error_code.replace("_", "").isalnum() or len(error_code) > 64
    ):
        raise ValueError("Use a short error code")
    if occurred_at.utcoffset() is None:
        raise ValueError("Expected an aware timestamp")
    with connection.cursor() as cur:
        cur.execute(
            """INSERT INTO hs_mm.http_logs(occurred_at,trace_id,kind,path_template,request_id,outcome,
                       http_status,elapsed_ms,first_ms,error_code)
                       VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(occurred_at,trace_id) DO NOTHING""",
            [
                occurred_at,
                trace_id,
                kind,
                paths[kind],
                request_id,
                outcome,
                http_status,
                elapsed_ms,
                first_ms,
                error_code,
            ],
        )
        return cur.rowcount == 1
