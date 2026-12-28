"""Operator-only daily reconciliation. All reads share one committed PostgreSQL snapshot."""
from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation, ROUND_CEILING, localcontext
from itertools import batched
from typing import cast
from zoneinfo import ZoneInfo

from django.db import connection, transaction
from django.db.models import F, Q, Sum
from django.utils import timezone

from ..model.billing_model import Order, Payment, PointTransaction, UserPointAccount
from ..model.generation_model import GenerateTask, GenerateTaskOutput
from ..model.open_platform_model import OpenGeneration
from .open_task_contract import JOB_FIELD, JOB_KEY, NUMBER_FIELD, PRODUCTION_TASK
from .payment_credit import grant_is_complete

ACTIVE = ("pending", "processing")
BATCH = 200


def _object(value):
    return value if isinstance(value, dict) else {}


def _amount(value):
    """Treat corrupt or unbounded receipt amounts as missing, never as free."""
    if not isinstance(value, (str, int, Decimal)) or isinstance(value, bool) or len(str(value)) > 80:
        return None
    try:
        result = Decimal(value)
    except InvalidOperation:
        return None
    if not result.is_finite() or result < 0 or result.adjusted() > 28 or cast(int, result.as_tuple().exponent) < -36:
        return None
    return result


class _Report:
    def __init__(self, day, zone, stale_minutes, limit):
        self.start = datetime.combine(day, time.min, ZoneInfo(zone))
        self.end = self.start + timedelta(days=1)
        self.now = timezone.now()
        self.cutoff = self.now - timedelta(minutes=stale_minutes)
        self.limit = limit
        self.totals: defaultdict[str, Decimal | int] = defaultdict(int)
        self.errors: Counter[str] = Counter()
        self.examples = []

    def flag(self, code, kind, pk):
        self.errors[code] += 1
        if len(self.examples) < self.limit:
            # Only internal record IDs, never gateway references, prompts or asset URLs.
            self.examples.append({"code": code, "kind": kind, "pk": str(pk)})

    def on_day(self, stamp):
        return stamp is not None and self.start <= stamp < self.end

    def during(self, field):
        return Q(**{field + "__gte": self.start, field + "__lt": self.end})

    def result(self):
        return {
            "version": 1, "from": self.start.isoformat(), "until_exclusive": self.end.isoformat(),
            "observed_at": self.now.isoformat(), "stale_before": self.cutoff.isoformat(),
            "totals": {k: format(v, "f") if isinstance(v, Decimal) else v for k, v in self.totals.items()},
            "issue_counts": dict(self.errors), "examples": self.examples,
            "examples_truncated": sum(self.errors.values()) > len(self.examples),
        }


def _ledger(kind, ids):
    entries = PointTransaction.objects.filter(related_type=kind, related_id__in=ids).only(
        "user_id", "related_id", "transaction_type", "change_amount", "metadata", "created_at"
    )
    by_id = defaultdict(list)
    for entry in entries.iterator(chunk_size=BATCH):
        by_id[entry.related_id].append(entry)
    return by_id


def _orders(report, movements):
    # Join all collections and grants for each affected order, even across midnight.
    payments = Payment.objects.filter(
        report.during("paid_at") | report.during("updated_at") | report.during("created_at")
    )
    orders = Order.objects.filter(
        report.during("updated_at") | report.during("paid_at") | report.during("refunded_at")
        | Q(pk__in=payments.values("order_id"))
        | Q(pk__in=movements.filter(related_type="order").values("related_id"))
    ).only("user_id", "status", "amount", "currency", "grant_points", "metadata", "order_type")
    for batch in batched(orders.order_by("pk").iterator(chunk_size=BATCH), BATCH):
        ids = [order.pk for order in batch]
        grants = _ledger("order", ids)
        by_order = defaultdict(list)
        for payment in Payment.objects.filter(order_id__in=ids).only(
            "order_id", "user_id", "status", "payment_no", "third_party_trade_no", "channel",
            "paid_at", "amount", "currency"
        ).iterator(chunk_size=BATCH):
            by_order[payment.order_id].append(payment)
        for order in batch:
            report.totals["orders_reviewed"] += 1
            rows = grants[order.pk]
            successful = [p for p in by_order[order.pk] if p.status == "success"]
            finance = _object(order.metadata).get("settlement_mode") == "finance"
            if order.status == "paid" and not successful and not finance:
                report.flag("paid_order_without_collection", "order", order.pk)
            credited = [r for r in rows if r.transaction_type == "order_grant"]
            if any(row.user_id != order.user_id for row in rows):
                report.flag("credit_owner_conflict", "order", order.pk)
            if order.status == "refunded":
                reversals = [r for r in rows if r.transaction_type == "admin_refund"]
                grants_total = sum(r.change_amount for r in rows if r.transaction_type == "order_grant"
                                   or r.transaction_type.startswith("membership_"))
                if grants_total and (len(reversals) != 1 or reversals[0].change_amount != -grants_total):
                    report.flag("refund_link_review", "order", order.pk)
                report.totals["refunded_orders_reviewed"] += 1
            for payment in by_order[order.pk]:
                if (payment.user_id != order.user_id or payment.amount != order.amount
                        or payment.currency.upper() != order.currency.upper()):
                    report.flag("payment_order_conflict", "payment", payment.pk)
                if payment.status == "refunded" and order.status != "refunded":
                    report.flag("refund_order_review", "payment", payment.pk)
                if payment.status != "success":
                    continue
                if report.on_day(payment.paid_at):
                    report.totals["collections_day"] += 1
                    if payment.currency.upper() == "CNY":
                        report.totals["gross_collections_cny_day"] += payment.amount
                if not payment.paid_at or not payment.third_party_trade_no or order.status not in ("paid", "refunded"):
                    report.flag("collection_status_review", "payment", payment.pk)
                if not order.grant_points:
                    continue
                matches = [row for row in credited if row.user_id == order.user_id and (
                    _object(row.metadata).get("payment_no") == payment.payment_no or
                    ("payment_no" not in _object(row.metadata) and len(successful) == 1))]
                if len(matches) != 1:
                    report.flag("missing_or_duplicate_credit", "payment", payment.pk)
                    continue
                grant = matches[0]
                meta = _object(grant.metadata)
                if (not isinstance(grant.metadata, dict) or not grant_is_complete(order, grant)
                        or (order.order_type == "point_recharge" and grant.change_amount != order.grant_points)
                        or meta.get("channel", payment.channel) != payment.channel
                        or meta.get("third_party_trade_no") not in (None, "", payment.third_party_trade_no)):
                    report.flag("credit_conflict", "entry", grant.pk)
            if not finance and order.status != "refunded":
                identities = {p.payment_no for p in successful}
                for grant in credited:
                    number = _object(grant.metadata).get("payment_no")
                    if not (isinstance(number, str) and number in identities or number is None and len(successful) == 1):
                        report.flag("unattributed_credit", "entry", grant.pk)


def _cost(report, row, done_today):
    task = row.task
    snapshot = _object(task.pricing_snapshot)
    settlement = _object(snapshot.get("settlement_result"))
    price = _object(snapshot.get("policy"))
    cost = _amount(settlement.get("provider_cost_cny"))
    unit = _amount(price.get("point_value_cny"))
    source = settlement.get("cost_source")
    if (settlement.get("charged_point") != task.cost_point
            or settlement.get("quoted_point") != task.quoted_point):
        report.flag("settlement_snapshot_conflict", "task", task.pk)
    if not unit or not row.version:
        report.flag("pricing_snapshot_review", "task", task.pk)
    if task.cost_point > task.quoted_point and price.get("settlement_overage_policy") != "charge_balance_if_available":
        report.flag("charge_exceeds_quote", "task", task.pk)
    if done_today:
        report.totals["charged_points_day"] += task.cost_point
        if unit:
            report.totals["customer_charge_cny_day"] += unit * task.cost_point
    receipt = _object(settlement.get("usage"))
    nested = _object(receipt.get("usage"))
    costs = [_amount(value["provider_cost_cny"]) for value in (receipt, nested) if "provider_cost_cny" in value]
    contract = _object(snapshot.get("commercial"))
    required = contract.get("require_cost_receipt") is True
    manual = source == "manual_supplier_receipt" and bool(settlement.get("reconciliation_receipt_id"))
    if task.status == "failed" and (not manual or (
            task.error_code == "CHAT_INTERRUPTED_BILLED") != (task.cost_point > 0)):
        report.flag("invalid_chat_settlement", "task", task.pk)
    if cost is None or any(value != cost for value in costs):
        report.flag("supplier_cost_missing_or_conflicting", "task", task.pk)
    elif (required and not manual and source != "supplier_receipt") or (
            source == "supplier_receipt" and not costs) or (source == "manual_supplier_receipt" and not manual):
        report.flag("supplier_receipt_missing", "task", task.pk)
    else:
        if done_today:
            key = "receipted_cost_cny_day" if manual or source == "supplier_receipt" else "rule_cost_cny_day"
            report.totals[key] += cost
        # Historical, non-multiplier schedules have separate pricing rules.
        if unit and contract.get("source") == "hispeed_cost_multiplier":
            factor = _amount(_object(contract.get("sale")).get("multiplier"))
            if not factor or not Decimal("0.01") <= factor <= 100:
                report.flag("invalid_price_multiplier", "task", task.pk)
                return
            expected = int((cost * factor / unit).to_integral_value(rounding=ROUND_CEILING))
            allowed = {min(expected, task.quoted_point)}
            if price.get("settlement_overage_policy") == "charge_balance_if_available":
                allowed.add(expected)
            if expected != settlement.get("calculated_point") or task.cost_point not in allowed:
                report.flag("locked_price_conflict", "task", task.pk)


def _task(report, row, entries, outputs):
    task = row.task
    report.totals["open_tasks_reviewed"] += 1
    if row.application.owner_id != task.user_id or (row.key_id and row.key.application_id != row.application_id):
        report.flag("task_owner_conflict", "task", task.pk)
    if any(e.user_id != task.user_id for e in entries):
        report.flag("ledger_owner_conflict", "task", task.pk)
    entries = [e for e in entries if e.user_id == task.user_id]
    holds = [e for e in entries if e.transaction_type == "task_cost"]
    active = task.status in ACTIVE
    manual = task.status == "failed" and task.error_code in ("CHAT_INTERRUPTED_BILLED", "CHAT_INTERRUPTED_REFUNDED")
    settled = task.status == "success" or manual
    expected = "frozen" if active else ("settled" if settled else "refunded")
    if len(holds) != int(task.quoted_point > 0):
        report.flag("reservation_count", "task", task.pk)
    elif holds:
        meta = _object(holds[0].metadata)
        if (holds[0].change_amount != -task.quoted_point or meta.get("status") != expected
                or meta.get("quoted_point") != task.quoted_point
                or meta.get(NUMBER_FIELD) != getattr(task, NUMBER_FIELD)
                or (settled and meta.get("charged_point") != task.cost_point)):
            report.flag("reservation_conflict", "task", task.pk)
    # Include recovery debit/refund cycles. Their net must match the current business state.
    net = sum(e.change_amount for e in entries)
    if (net != -(task.quoted_point if active else task.cost_point)
            or (not settled and task.cost_point != 0) or min(task.quoted_point, task.cost_point) < 0):
        report.flag("task_points_conflict", "task", task.pk)
    for entry in entries:
        link = _object(entry.metadata).get("reservation_id")
        if link is not None and (not holds or link != holds[0].id):
            report.flag("refund_reservation_conflict", "entry", entry.pk)
    if active:
        report.totals["reserved_points_current"] += task.quoted_point
        if task.created_at < report.start:
            report.totals["carry_in_tasks_current"] += 1
        if row.review or task.error_code in ("PROVIDER_RECONCILIATION_REQUIRED", "PROVIDER_SUBMISSION_UNKNOWN"):
            report.flag("supplier_reconciliation_required", "task", task.pk)
        if task.quoted_point and task.updated_at < report.cutoff:
            report.flag("stale_reservation", "task", task.pk)
        if row.received and task.updated_at < report.cutoff:
            report.flag("result_persistence_review", "task", task.pk)
        return
    if task.status not in ("success", "failed", "cancelled") or task.finished_at is None:
        report.flag("terminal_state_review", "task", task.pk)
    if settled:
        _cost(report, row, report.on_day(task.finished_at))
    if task.status == "success":
        if not outputs:
            report.flag("result_missing", "task", task.pk)
        for output in outputs:
            valid = output["user_id"] == task.user_id
            if output["output_type"] == "text":
                valid &= output["has_text"] and task.task_type.endswith("_to_text")
            else:
                valid &= (output["output_type"] in ("image", "video", "audio")
                          and output["file__user_id"] == task.user_id and output["file__status"] == 1
                          and output["file__file_type"] == output["output_type"] and output["has_path"])
            if not valid:
                report.flag("result_file_review", "output", output["id"])


def _tasks(report, movements):
    from django.db.models import BooleanField, Case, Value, When
    path = f"task__{JOB_FIELD}__{JOB_KEY}"
    review = Q(**{f"{path}__reconciliation_manual_required": True}) | Q(**{f"{path}__phase": "unknown"})
    received = Q(**{f"{path}__phase": "completed"}) | Q(**{f"{path}__delivery_failures__gt": 0})
    if PRODUCTION_TASK:
        review |= Q(task__execution_stage="reconciliation_required")
        received |= Q(task__provider_succeeded_at__isnull=False)
    query = OpenGeneration.objects.filter(
        report.during("task__created_at") | report.during("task__finished_at")
        | report.during("task__updated_at") | Q(task__status__in=ACTIVE) | Q(task_id__isnull=True)
        | Q(task_id__in=movements.filter(related_type="generate_task").values("related_id"))
    ).select_related("application", "key", "task").only(
        "application__owner_id", "key__application_id", "task__user_id", "task__status",
        "task__error_code", "task__task_type", "task__quoted_point", "task__cost_point",
        "task__pricing_snapshot", f"task__{NUMBER_FIELD}", "task__created_at", "task__updated_at",
        "task__finished_at"
    ).annotate(version=F("snapshot__model_version"),
               review=Case(When(review, then=Value(True)), default=False, output_field=BooleanField()),
               received=Case(When(received, then=Value(True)), default=False, output_field=BooleanField()))
    for batch in batched(query.order_by("pk").iterator(chunk_size=BATCH), BATCH):
        ids = [r.task_id for r in batch if r.task_id]
        entries = _ledger("generate_task", ids)
        outputs = defaultdict(list)
        for item in GenerateTaskOutput.objects.filter(task_id__in=ids).annotate(
            has_text=~Q(content__isnull=True) & ~Q(content=""),
            has_path=~Q(file__storage_path__isnull=True) & ~Q(file__storage_path=""),
        ).values("id", "task_id", "user_id", "output_type", "has_text", "has_path",
                 "file__user_id", "file__status", "file__file_type"):
            outputs[item["task_id"]].append(item)
        for row in batch:
            if row.task_id is None:
                report.flag("unlinked_generation", "generation", row.pk)
            else:
                _task(report, row, entries[row.task_id], outputs[row.task_id])


def _wallets(report):
    # All products share these wallets. Compare every active reservation, not just HiSpeed's.
    missing = GenerateTask.objects.filter(status__in=ACTIVE, quoted_point__gt=0).exclude(
        user_id__in=UserPointAccount.objects.values("user_id"))
    for pk in missing.values_list("pk", flat=True).iterator(chunk_size=BATCH):
        report.flag("missing_wallet", "task", pk)
    for ids in batched(UserPointAccount.objects.order_by("user_id").values_list(
            "user_id", flat=True).iterator(chunk_size=BATCH), BATCH):
        frozen = dict(GenerateTask.objects.filter(user_id__in=ids, status__in=ACTIVE)
                      .values("user_id").annotate(total=Sum("quoted_point")).values_list("user_id", "total"))
        latest = PointTransaction.objects.filter(user_id__in=ids).order_by(
            "user_id", "-created_at", "-id").distinct("user_id").values_list("user_id", "balance_after")
        balances = dict(latest)
        for user, available, held in UserPointAccount.objects.filter(user_id__in=ids).values_list(
                "user_id", "balance", "frozen_balance"):
            report.totals["wallets_reviewed"] += 1
            if held != frozen.get(user, 0) or held < 0:
                report.flag("wallet_hold_conflict", "wallet_user", user)
            if balances.get(user, available) != available or available < 0:
                report.flag("wallet_balance_conflict", "wallet_user", user)


def _entries(report, movements):
    users = movements.order_by("user_id").values_list("user_id", flat=True).distinct()
    for batch in batched(users.iterator(chunk_size=BATCH), BATCH):
        previous = dict(PointTransaction.objects.filter(user_id__in=batch, created_at__lt=report.start)
                        .order_by("user_id", "-created_at", "-id").distinct("user_id")
                        .values_list("user_id", "balance_after"))
        stream = movements.filter(user_id__in=batch).order_by("user_id", "created_at", "pk").values_list(
            "user_id", "id", "transaction_type", "change_amount", "balance_after", "metadata")
        for user, pk, kind, delta, after, metadata in stream.iterator(chunk_size=BATCH):
            yield pk, kind, delta, after, previous.get(user), metadata
            previous[user] = after


def _movement_links(report, movements):
    # Validate continuity within each day's postings and across the first boundary.
    for pk, kind, delta, after, before, metadata in _entries(report, movements):
        report.totals["ledger_points_day"] += delta
        if before is not None and before + delta != after:
            report.flag("ledger_balance_gap", "entry", pk)
        if kind == "admin_refund":
            report.totals["order_refund_points_day"] -= delta
        meta = _object(metadata)
        if "lot_remaining" in meta:
            remaining = meta["lot_remaining"]
            if type(remaining) is not int or not 0 <= remaining <= delta:
                report.flag("invalid_lot_balance", "entry", pk)
        if "package_base_points" in meta or "package_bonus_points" in meta:
            base, bonus = meta.get("package_base_points"), meta.get("package_bonus_points")
            if (type(base) is not int or type(bonus) is not int
                    or min(base, bonus) < 0 or base + bonus != delta):
                report.flag("invalid_package_composition", "entry", pk)
            else:
                report.totals["package_bonus_issued_day"] += bonus


def _shadow(report):
    if PRODUCTION_TASK:
        return "not_applicable"
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass('hidata_common.hispeed_shadow_postings')")
        if cursor.fetchone()[0] is None:
            return "not_installed"
        cursor.execute("""
            SELECT user_id, MIN(id), COUNT(*),
                   SUM(CASE WHEN stream='wallet' THEN delta_available ELSE -delta_available END)
            FROM hidata_common.hispeed_shadow_postings
            WHERE recorded_at >= %s AND recorded_at < %s
            GROUP BY user_id, db_transaction ORDER BY MIN(id)
        """, [report.start, report.end])
        while batch := cursor.fetchmany(BATCH):
            for _, first, count, gap in batch:
                report.totals["shadow_postings_day"] += count
                if gap:
                    report.flag("shadow_wallet_gap", "posting", first)
    return "observed"


def reconcile(day: date, *, zone="Asia/Shanghai", stale_minutes=15, limit=100):
    """Run outside any business transaction. No updates, refunds or network requests."""
    if type(day) is not date or not 1 <= stale_minutes <= 525600 or not 0 <= limit <= 1000:
        raise ValueError("Invalid accounting day, threshold or sample limit")
    if connection.vendor != "postgresql" or connection.in_atomic_block or not connection.get_autocommit():
        raise RuntimeError("Reconciliation requires an independent PostgreSQL read-only transaction")
    with transaction.atomic(), localcontext() as context:
        context.prec = 120
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cursor.execute("SET LOCAL statement_timeout = '60s'")
            cursor.execute("SET LOCAL lock_timeout = '2s'")
        report = _Report(day, zone, stale_minutes, limit)
        movements = PointTransaction.objects.filter(report.during("created_at"))
        _movement_links(report, movements)
        _orders(report, movements)
        _tasks(report, movements)
        _wallets(report)
        shadow = _shadow(report)
        return {**report.result(), "shadow": shadow}
