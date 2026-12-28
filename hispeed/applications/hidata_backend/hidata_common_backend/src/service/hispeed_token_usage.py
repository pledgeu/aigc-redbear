"""Private usage totals for settled HiSpeed tasks, independent of the request path."""
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation, localcontext
from itertools import batched
import json
from typing import cast
from zoneinfo import ZoneInfo

from django.db import connection, transaction
from django.db.models import F, Q
from django.utils import timezone

from ..model.generation_model import GenerateTask, GenerateTaskOutput
from ..model.open_platform_model import OpenGeneration
from .seedance_public import MODEL, model_id

BATCH = 512
MANUAL = ("CHAT_INTERRUPTED_BILLED", "CHAT_INTERRUPTED_REFUNDED")
TEXT_CATEGORIES = ("chat", "embedding", "rerank")


def _object(value):
    return value if isinstance(value, dict) else {}


def _cost(value):
    # Keep the exact decimal written at settlement. Reject floats, booleans and
    # unreasonable exponents before addition or fixed-point serialization.
    if type(value) not in (str, int) or len(str(value)) > 80:
        return None
    try:
        amount = Decimal(value)
    except InvalidOperation:
        return None
    if not amount.is_finite() or amount < 0 or amount.adjusted() > 28 or cast(int, amount.as_tuple().exponent) < -36:
        return None
    return amount


def _total(receipt, category):
    """Only count provider totals. Never reconstruct totals from cost or a quote."""
    count = receipt.get("total_tokens")
    if count is None or type(count) is int and count == 0:
        # Some media adapters synthesize zero when a provider omits the field.
        return None
    if type(count) is not int or not 0 < count < 2**63:
        raise ValueError("Invalid token receipt")
    if category == "chat" and "prompt_tokens" in receipt and "completion_tokens" in receipt:
        prompt, completion = receipt["prompt_tokens"], receipt["completion_tokens"]
        if (type(prompt) is not int or type(completion) is not int
                or min(prompt, completion) < 0 or prompt + completion != count):
            raise ValueError("Conflicting chat counters")
    return count


@dataclass
class _Totals:
    settled_tasks: int = 0
    manual_tasks: int = 0
    charged_points: int = 0
    metered_tasks: int = 0
    known_tokens: int | None = None
    missing_tokens: int = 0
    invalid_tokens: int = 0
    legacy_text_receipts: int = 0
    receipted_cost_cny: Decimal | None = None
    rule_cost_cny: Decimal | None = None
    unverified_costs: int = 0

    def add_cost(self, settlement, receipt, manual):
        cost = _cost(settlement.get("provider_cost_cny"))
        source = settlement.get("cost_source")
        if cost is not None:
            if manual:
                verified = source == "manual_supplier_receipt" and settlement.get("reconciliation_receipt_id")
            else:
                verified = source == "supplier_receipt" and _cost(receipt.get("provider_cost_cny")) == cost
            if verified:
                self.receipted_cost_cny = (self.receipted_cost_cny or Decimal(0)) + cost
                return
            if not manual and source == "published_rule" and "provider_cost_cny" not in receipt:
                self.rule_cost_cny = (self.rule_cost_cny or Decimal(0)) + cost
                return
        self.unverified_costs += 1

    def render(self):
        return {key: format(n, "f") if isinstance(n, Decimal) else n for key, n in asdict(self).items()}


def _legacy_text(categories):
    """Before counter persistence, only the owned synchronous output held tokens."""
    if not categories:
        return {}
    number = "task_no" if any(f.name == "task_no" for f in GenerateTask._meta.fields) else "task_id"
    rows = GenerateTaskOutput.objects.filter(
        task_id__in=categories, user_id=F("task__user_id"), output_type="text"
    ).values_list("task_id", "task__" + number, "content")
    counters = {}
    for pk, identifier, text in rows.iterator(chunk_size=4):
        if pk in counters:
            counters[pk] = None  # Ambiguous outputs cannot prove one receipt.
            continue
        try:
            data = _object(json.loads(text))
            if categories[pk] == "chat" and (
                data.get("object") != "chat.completion" or data.get("id") != "chatcmpl-" + identifier
            ):
                raise ValueError("Mismatched chat output")
            counters[pk] = _total(_object(data.get("usage")), categories[pk])
        except (TypeError, ValueError, RecursionError):
            counters[pk] = None
    return counters


def _read(start, end, account_id):
    # OpenGeneration.task is unique. Skip non-HiSpeed work in shared wallets.
    # Do not join outputs, ledger movements or callback attempts into this stream.
    query = OpenGeneration.objects.filter(
        Q(task__status="success") | Q(task__status="failed", task__error_code__in=MANUAL),
        task__finished_at__gte=start, task__finished_at__lt=end,
    )
    if account_id is not None:
        query = query.filter(application__owner_id=account_id)
    rows = query.values_list(
        "task_id", "public_model", "task__status", "task__task_type", "task__cost_point",
        "task__pricing_snapshot__settlement_result", "task__user_id", "application__owner_id",
    )
    groups: dict[str, _Totals] = defaultdict(_Totals)
    issues: Counter[str] = Counter()
    for batch in batched(rows.iterator(chunk_size=BATCH), BATCH):
        pending = []
        categories = {}
        for pk, name, status, kind, points, value, user, owner in batch:
            if user != owner:
                issues["excluded_owner_mismatch"] += 1
                continue
            name = model_id(name)
            group = groups[name]
            manual = status == "failed"
            group.settled_tasks += 1
            group.manual_tasks += int(manual)
            group.charged_points += points
            settlement = _object(value)
            summary = _object(settlement.get("usage"))
            receipt = _object(summary.get("usage", summary))
            group.add_cost(settlement, receipt, manual)
            category = _object(summary.get("provider_metadata")).get("category")
            try:
                tokens = _total(receipt, category)
            except ValueError:
                group.invalid_tokens += 1
                issues["invalid_tokens"] += 1
                continue
            if not manual and kind == "text_to_text" and category in TEXT_CATEGORIES and "total_tokens" not in receipt:
                categories[pk] = category
            pending.append((pk, group, name, category, tokens))
        legacy = _legacy_text(categories)
        for pk, group, name, category, tokens in pending:
            if tokens is None:
                tokens = legacy.get(pk)
                group.legacy_text_receipts += int(tokens is not None)
            if tokens is not None:
                group.metered_tasks += 1
                group.known_tokens = (group.known_tokens or 0) + tokens
            else:
                group.missing_tokens += 1
                if name == MODEL or category == "chat":
                    issues["missing_expected_tokens"] += 1
    unknown = sum(item.unverified_costs for item in groups.values())
    if unknown:
        issues["unverified_costs"] = unknown
    return {"models": {name: item.render() for name, item in sorted(groups.items())}, "issue_counts": dict(issues)}


def report(day: date, *, monthly=False, zone="Asia/Shanghai", account_id=None):
    """A calendar day or month by local finish time, inclusive start and exclusive end."""
    if type(day) is not date or (account_id is not None and (type(account_id) is not int or not 0 < account_id < 2**63)):
        raise ValueError("Invalid date or account id")
    start = datetime.combine(day.replace(day=1) if monthly else day, time.min, ZoneInfo(zone))
    end = (start + timedelta(days=32)).replace(day=1) if monthly else start + timedelta(days=1)
    if (connection.vendor != "postgresql" or connection.in_atomic_block or not connection.get_autocommit()
            or connection.settings_dict.get("DISABLE_SERVER_SIDE_CURSORS")):
        raise RuntimeError("Requires an independent PostgreSQL connection with server-side cursors")
    with transaction.atomic(), localcontext() as context:
        context.prec = 120
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            cursor.execute("SET LOCAL statement_timeout = '60s'")
            cursor.execute("SET LOCAL lock_timeout = '2s'")
        return {"version": 1, "basis": "settled_task_finished_at", "zone": zone,
                "from": start.isoformat(), "until_exclusive": end.isoformat(),
                "scope": "account" if account_id is not None else "all", "observed_at": timezone.now().isoformat(),
                **_read(start, end, account_id)}
