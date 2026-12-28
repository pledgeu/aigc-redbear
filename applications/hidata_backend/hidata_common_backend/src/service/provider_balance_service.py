"""Supplier money accounting from durable generation receipts, never customer points."""
from collections import Counter
from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from zoneinfo import ZoneInfo

from django.conf import settings as django_settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Count, Q, Sum
from django.db.models.functions import Lower, TruncDate
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
from applications.hidata_backend.hidata_common_backend.src.model.provider_balance_model import (
    ProviderBalanceAccount as Account, ProviderBalanceCall as Call,
    ProviderBalanceTransaction as Movement,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.providers import hispeed

CONFIG_KEY = "ops.provider_balances"  # Retained by the SQL migration for rollback.
PRECISION = Decimal("0.000001")
ZERO = Decimal(0)
SUCCESS = {"success", "succeeded", "completed", "complete", "done"}
FAILED = {"failed", "error"}
CANCELLED = {"cancelled", "canceled"}
TERMINAL = SUCCESS | FAILED | CANCELLED
ZONE = ZoneInfo("Asia/Shanghai")


def amount(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        result = Decimal(str(value))
        if result.is_finite() and ZERO <= result < Decimal("100000000000000"):
            return result.quantize(PRECISION, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError):
        pass
    return None


def mapping(value):
    return value if isinstance(value, dict) else {}


def alert_recipient(account=None):
    return (account.alert_email if account else "") or django_settings.PROVIDER_BALANCE_ALERT_EMAIL


def usage_window(now):
    end = datetime.combine(now.astimezone(ZONE).date(), time.min, ZONE)
    return end - timedelta(days=30), end


def provider_status(provider, now=None):
    """Keep the existing response fields, with the required three-day threshold."""
    now = now or timezone.now()
    balance = Decimal(str(provider.get("balance", 0)))  # Negative debt must remain visible.
    total = Decimal(str(provider.get("cost_30d", 0)))
    average = total / 30
    threshold = total / 10
    return {**provider, "balance": str(balance), "average_30d": str(average),
            "alert_threshold": str(threshold),
            "days_remaining": float(balance / average) if average else None,
            "warning": balance < threshold,
            "checked_at": now.isoformat()}


def task_cost(task):
    """Return actual route identity and billable cost, leaving uncertain cost explicit."""
    snapshot = mapping(task.get("pricing_snapshot"))
    summary = mapping(task.get("result_summary"))
    job = mapping(summary.get("_provider_job"))
    settled = mapping(snapshot.get("settlement_result"))
    checkpoint = mapping(task.get("provider_result_snapshot")) or mapping(job.get("result"))
    result = checkpoint or mapping(settled.get("usage")) or summary
    route = mapping(job.get("route"))
    declared = mapping(snapshot.get("provider")).get("code") or task.get("model__provider__code") or ""
    code = result.get("provider_name") or route.get("provider_code") or declared
    billable = str(task.get("status", "")).lower() in SUCCESS or bool(settled) or bool(checkpoint) or bool(task.get("provider_succeeded_at"))
    cost, source = None, "missing"
    execution = settled.get("execution_provider")
    if billable and execution:
        # Cross-provider costs must be tied to the actual receipt, even if
        # the old provider's quote is available as a tempting fallback.
        if execution == code and settled.get("cost_source") == "supplier_receipt":
            cost = amount(settled.get("provider_cost_cny"))
            if cost is not None:
                source = "settled"
    elif billable and code == declared:
        cost = amount(settled.get("provider_cost_cny"))
        if cost is not None:
            source = "estimated" if settled.get("fallback") else "settled"
        elif checkpoint:
            # Vendor success can precede delivery/point settlement. No network or live repricing.
            from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
            try:
                cost = amount(PricingService.calculate_settlement(snapshot, result).provider_cost_cny)
                if cost is not None:
                    source = "settled"
            except (BusinessException, ValueError, TypeError, KeyError):
                pass
        if cost is None:
            cost = amount(mapping(snapshot.get("quote_result")).get("provider_cost_cny"))
            if cost is not None:
                source = "estimated"
    # Vendor model aliases (e.g. gpt-image-2) must not split the configured model's statistics.
    executed_model = settled.get("execution_model") if execution == code else None
    model_code = executed_model or route.get("model_code") or (task.get("model__code") if code == declared else None) or result.get("model") or ""
    # A fallback supplier cannot inherit the customer's original provider cost.
    return dict(provider_code=code, billable=billable, cost_cny=cost, cost_source=source,
                model_code=str(model_code)[:100],
                model_name=task.get("model__name") or "",
                provider_request_id=str(result.get("provider_request_id") or job.get("provider_task_id") or task.get("provider_task_id") or "")[:255])


def _move(account, value, kind, *, task_id="", actor="", note="", request_id=None):
    before = account.balance
    account.balance += value
    account.save(update_fields=["balance", "updated_at"])
    return Movement.objects.create(provider_code=account.code, kind=kind, amount=value,
                                   balance_before=before, balance_after=account.balance,
                                   task_id=task_id, actor=actor[:100], note=note, request_id=request_id)


def _account(code, lock=False):
    query = Account.objects.select_for_update() if lock else Account.objects
    row = query.filter(code=code).first()
    if row is None:
        raise BusinessException("请先设置供应商期初余额", status_code=404)
    return row


def usage_totals(query, *groups):
    """Final task outcomes, not supplier HTTP attempts or billable receipts."""
    return query.annotate(outcome=Lower("status")).values(*groups).annotate(
        call_count=Count("task_id"), success_count=Count("task_id", filter=Q(outcome__in=SUCCESS)),
        failed_count=Count("task_id", filter=Q(outcome__in=FAILED)),
        cancelled_count=Count("task_id", filter=Q(outcome__in=CANCELLED)),
        pending_count=Count("task_id", filter=~Q(outcome__in=TERMINAL)),
        total_cost_cny=Sum("cost_cny"),
        estimated_cost_cny=Sum("cost_cny", filter=Q(cost_source="estimated")),
        missing_cost_tasks=Count("task_id", filter=Q(billable=True, cost_cny__isnull=True)))


def usage_result(row=None):
    row = dict(row or {})
    for key in ("call_count", "success_count", "failed_count", "cancelled_count", "pending_count", "missing_cost_tasks"):
        row[key] = row.get(key, 0)
    for key in ("total_cost_cny", "estimated_cost_cny"):
        row[key] = str(row.get(key) or ZERO)
    finished = row["success_count"] + row["failed_count"]
    row["success_rate"] = round(row["success_count"] * 100 / finished, 2) if finished else None
    return row


def pricing_display(config):
    """Only publish tariff fields, never provider credentials or arbitrary config."""
    config = mapping(config)
    rule = mapping(config.get("settlement_rule"))
    labels = {"price": "每次", "input_per_million": "输入/百万Token", "output_per_million": "输出/百万Token",
              "cached_input_per_million": "缓存输入/百万Token", "cache_write_per_million": "缓存写入/百万Token",
              "cache_storage_per_million_hour": "缓存存储/百万Token小时", "price_matrix": "图片单价",
              "price_per_call": "每条", "price_per_second": "每秒", "reference_video_price_per_second": "参考视频/秒",
              "with_video_input_per_million": "含视频输入/百万Token", "without_video_input_per_million": "无视频输入/百万Token",
              "price_per_unit": "每计费单位", "quote_amount_cny": "回执报价/CNY",
              "additional_input_price": "额外输入", "additional_input_image_price": "额外参考图",
              "request_parameter_surcharges": "参数附加费"}
    prices = []
    def collect(label, value, depth=0):
        if isinstance(value, dict) and depth < 3:
            for key, child in value.items():
                collect(f"{label} · {key}", child, depth + 1)
        else:
            parsed = amount(value)
            if parsed is not None:
                prices.append({"label": label, "amount": str(parsed)})
    for key, label in labels.items():
        if key in rule:
            collect(label, rule[key])
    return {"currency": config.get("currency") if config.get("currency") in {"CNY", "USD"} else "未配置币种",
            "strategy": str(rule.get("strategy") or "missing"), "enabled": config.get("enabled", True),
            "prices": prices, "unit_characters": rule.get("unit_characters") if rule.get("strategy") == "character" else None}


class ProviderBalanceService:
    @staticmethod
    def snapshot(now=None):
        now = now or timezone.now()
        start, end = usage_window(now)
        costs = {r["provider_code"]: r for r in Call.objects.filter(occurred_at__gte=start, occurred_at__lt=end)
                 .values("provider_code").annotate(cost_30d=Sum("cost_cny"), call_count_30d=Count("task_id"),
                                                  missing_cost_tasks=Count("task_id", filter=Q(billable=True, cost_cny__isnull=True)),
                                                  estimated_cost_cny=Sum("cost_cny", filter=Q(cost_source="estimated")))}
        accounts = {a.code: a for a in Account.objects.all()}
        catalog = {p["code"]: p["name"] for p in AiProvider.objects.exclude(status=3).values("code", "name")}
        activity = ProviderBalanceService.analytics(now=now)
        models = Counter(row["provider_code"] for row in activity["models"] if row["in_catalog"])
        providers = []
        for code in sorted(catalog.keys() | accounts.keys() | costs.keys() | activity["providers"].keys()):
            if not hispeed.is_allowed(code):
                continue
            account = accounts.get(code)
            stats = costs.get(code, {})
            providers.append(provider_status(dict(
                activity=activity["providers"].get(code, usage_result()),
                today_cost_cny=activity["today_costs"].get(code, "0"),
                code=code, name=(account.name if account else catalog.get(code)) or code or "未归属供应商", configured=account is not None,
                balance=str(account.balance) if account else "0", model_count=models.get(code, 0),
                cost_30d=str(stats.get("cost_30d") or ZERO), call_count_30d=stats.get("call_count_30d", 0),
                missing_cost_tasks=stats.get("missing_cost_tasks", 0),
                estimated_cost_cny=str(stats.get("estimated_cost_cny") or ZERO),
                alert_email=alert_recipient(account), enabled=account.enabled if account else True,
                last_synced_at=account.last_synced_at.isoformat() if account and account.last_synced_at else None,
                tracking_started_at=account.tracking_started_at.isoformat() if account else None,
                last_alert_at=account.last_alert_at.isoformat() if account and account.last_alert_at else None,
                last_alert_error=account.last_alert_error if account else ""), now))
        return {"accounting_version": 1, "analytics_version": 1, "providers": providers,
                "window_start": start.isoformat(), "window_end": end.isoformat(),
                "activity_start": activity["start"], "activity_end": now.isoformat(),
                "summary": activity["summary"], "daily": activity["daily"], "models": activity["models"]}

    @staticmethod
    def analytics(now=None, code=None):
        now = now or timezone.now()
        _, today = usage_window(now)
        start = today - timedelta(days=29)  # 30 calendar dates including the partial current day.
        query = Call.objects.filter(occurred_at__gte=start, occurred_at__lte=now)
        if hispeed.uses_hispeed_catalog():
            query = query.filter(provider_code=hispeed.PROVIDER_CODE)
        if code is not None:
            query = query.filter(provider_code=code)
        providers = {r["provider_code"]: usage_result(r) for r in usage_totals(query, "provider_code")}
        summary = usage_result()
        for row in providers.values():
            for key in ("call_count", "success_count", "failed_count", "cancelled_count", "pending_count", "missing_cost_tasks"):
                summary[key] += row[key]
            for key in ("total_cost_cny", "estimated_cost_cny"):
                summary[key] = str(Decimal(summary[key]) + Decimal(row[key]))
        summary = usage_result(summary)
        daily_rows = {r["day"].isoformat(): usage_result(r) for r in usage_totals(
            query.annotate(day=TruncDate("occurred_at", tzinfo=ZONE)), "day")}
        daily = []
        for index in range(30):
            day = (start + timedelta(days=index)).date().isoformat()
            row = daily_rows.get(day, usage_result())
            row["day"] = day
            daily.append(row)
        today_costs = {r["provider_code"]: str(r["cost"] or ZERO) for r in query.filter(occurred_at__gte=today)
                       .values("provider_code").annotate(cost=Sum("cost_cny"))}
        catalog = AiModel.objects.exclude(status=3)
        if hispeed.uses_hispeed_catalog():
            catalog = catalog.filter(provider__code=hispeed.PROVIDER_CODE, status=1)
        if code is not None:
            catalog = catalog.filter(provider__code=code)
        models = {}
        for model in catalog.select_related("provider").order_by("code"):
            key = (model.provider.code if model.provider else "", model.code)
            models[key] = dict(usage_result(), provider_code=key[0], model_code=model.code, model_name=model.name,
                               model_type=model.model_type, status=model.status, in_catalog=True,
                               pricing=pricing_display(model.pricing_config))
        for row in usage_totals(query, "provider_code", "model_code"):
            key = (row["provider_code"], row["model_code"])
            if key not in models:
                models[key] = dict(model_name=row["model_code"] or "未识别模型", model_type="unknown", status=None,
                                   in_catalog=False, pricing=pricing_display({}))
            models[key].update(usage_result(row))
        return {"start": start.isoformat(), "end": now.isoformat(), "providers": providers, "summary": summary,
                "today_costs": today_costs, "daily": daily, "models": list(models.values())}

    @staticmethod
    @transaction.atomic
    def upsert(code, values, actor=""):
        if not hispeed.is_allowed(code):
            raise BusinessException("供应商不存在", 404)
        provider = AiProvider.objects.filter(code=code).exclude(status=3).first()
        if provider is None:
            raise BusinessException("供应商不存在", status_code=404)
        if "alert_email" in values and values["alert_email"]:
            try:
                validate_email(values["alert_email"])
            except ValidationError as exc:
                raise BusinessException("提醒邮箱格式不正确", status_code=400) from exc
        # Lock the catalog row too: initialization and a concurrent recharge serialize.
        AiProvider.objects.select_for_update().get(pk=provider.pk)
        row, created = Account.objects.get_or_create(code=code, defaults={
            "name": provider.name, "tracking_started_at": timezone.now()})
        row = _account(code, lock=True)
        target = values.get("balance", values.get("initial_balance"))
        if created and target is None:
            raise BusinessException("首次设置需要填写期初余额", status_code=400)
        if target is not None:
            if not created and values.get("expected_balance") is not None and Decimal(str(values["expected_balance"])) != row.balance:
                raise BusinessException("余额已更新，请刷新后再校准，避免覆盖刚入账的成本或充值", status_code=409)
            target = amount(target)
            if target is None:
                raise BusinessException("余额必须是非负有效金额", status_code=400)
            _move(row, target - row.balance, "opening" if created else "adjustment", actor=actor,
                  note=values.get("note") or ("设置期初余额" if created else "管理员校准余额"))
        for field in ("alert_email", "enabled"):
            if field in values:
                setattr(row, field, values[field])
        if values.get("name") is not None:
            name = values["name"].strip()
            if not name or len(name) > 100:
                raise BusinessException("供应商名称不能为空且不能超过100个字符", status_code=400)
            row.name = name
        row.save()
        return next(item for item in ProviderBalanceService.snapshot()["providers"] if item["code"] == code)

    @staticmethod
    @transaction.atomic
    def recharge(code, value, request_id, actor, note=""):
        if not hispeed.is_allowed(code):
            raise BusinessException("供应商不存在", 404)
        value = amount(value)
        if value is None or value <= 0:
            raise BusinessException("充值金额必须大于 0", status_code=400)
        row = _account(code, lock=True)
        existing = Movement.objects.filter(request_id=request_id).first()
        if existing:
            if existing.provider_code != code or existing.amount != value or existing.kind != "recharge":
                raise BusinessException("同一充值请求不能重复用于不同金额或供应商", status_code=409)
            return {"code": code, "balance": str(row.balance), "transaction_id": existing.id}
        try:
            with transaction.atomic():
                movement = _move(row, value, "recharge", actor=actor, note=note, request_id=request_id)
        except IntegrityError as exc:
            raise BusinessException("该充值请求已被使用，请核对资金流水", status_code=409) from exc
        return {"code": code, "balance": str(row.balance), "transaction_id": movement.id}

    @staticmethod
    def _apply_call(accounts, task):
        data = task_cost(task)
        account = accounts.get(data["provider_code"])
        call = Call.objects.filter(task_id=task["task_id"]).first()
        if call is None:
            call = Call(task_id=task["task_id"], occurred_at=task["created_at"])
        if call.provider_code and call.provider_code != data["provider_code"]:
            previous = accounts.get(call.provider_code)
            if call.debited_cny and previous is None:
                raise BusinessException("原供应商账目缺失，无法更正调用归属", status_code=409)
            if call.debited_cny:
                _move(previous, call.debited_cny, "cost_correction", task_id=call.task_id, note="调用供应商归属更正")
            call.debited_cny = ZERO
            call.manual_override = False
        if call.manual_override:
            data.update(cost_cny=call.cost_cny, cost_source="manual", billable=True)
        # Keep a previously recorded billable cost if a later incomplete receipt arrives.
        if data["cost_cny"] is None and call.cost_cny is not None and call.provider_code == data["provider_code"]:
            data.update(cost_cny=call.cost_cny, cost_source=call.cost_source, billable=call.billable)
        changed = call._state.adding or call.status != str(task["status"]).lower() or any(
            getattr(call, key) != value for key, value in data.items())
        for key, value in data.items():
            setattr(call, key, value)
        call.status = str(task["status"]).lower()
        target = (call.cost_cny or ZERO) if account and call.occurred_at >= account.tracking_started_at else ZERO
        delta = target - call.debited_cny
        if delta:
            _move(account, -delta, "usage" if not call.debited_cny else "cost_correction",
                  task_id=call.task_id, note=f"{call.model_code} · {call.cost_source}")
        call.debited_cny = target
        if changed or delta:
            call.save()

    @staticmethod
    @transaction.atomic
    def settle(now=None):
        now = now or timezone.now()
        providers = AiProvider.objects.select_for_update()
        balances = Account.objects.select_for_update()
        if hispeed.uses_hispeed_catalog():
            providers = providers.filter(code=hispeed.PROVIDER_CODE)
            balances = balances.filter(code=hispeed.PROVIDER_CODE)
        catalog = list(providers.order_by("code").values_list("code", flat=True))
        accounts = {a.code: a for a in balances.order_by("code")}
        if catalog or accounts:
            start, _ = usage_window(now)
            # Overlap tolerates delayed commits; unresolved receipts are always revisited.
            floors = [(a.last_synced_at - timedelta(minutes=10)) if a.last_synced_at else start for a in accounts.values()]
            if set(catalog) - accounts.keys() or not floors:
                floors.append(start)
            floor = min(floors)
            unresolved = Call.objects.filter(Q(billable=True, cost_cny__isnull=True) | ~Q(status__in=TERMINAL)).values("task_id")
            fields = {field.name for field in GenerateTask._meta.fields}
            task_key = "task_id" if "task_id" in fields else "task_no"
            tasks = GenerateTask.objects.exclude(task_type="workflow_snapshot").filter(
                Q(updated_at__gte=floor) | Q(**{f"{task_key}__in": unresolved})).filter(created_at__lte=now)
            if hispeed.uses_hispeed_catalog():
                tasks = tasks.filter(model__provider__code=hispeed.PROVIDER_CODE)
            selected = [task_key, "status", "created_at", "pricing_snapshot", "result_summary",
                        "provider_task_id", "model__provider__code", "model__code", "model__name"]
            selected += [field for field in ("provider_result_snapshot", "provider_succeeded_at") if field in fields]
            for task in tasks.values(*selected).iterator(chunk_size=500):
                if task_key != "task_id":
                    task["task_id"] = task.pop(task_key)
                ProviderBalanceService._apply_call(accounts, task)
            for account in accounts.values():
                account.last_synced_at = now
                account.save(update_fields=["last_synced_at", "updated_at"])
        result = ProviderBalanceService.snapshot(now)
        result["warnings"] = [p for p in result["providers"] if p["configured"] and p["warning"]]
        return result

    @staticmethod
    def details(code, kind="calls", offset=0, limit=50):
        if not hispeed.is_allowed(code):
            raise BusinessException("供应商不存在", 404)
        if not (AiProvider.objects.filter(code=code).exists() or Account.objects.filter(code=code).exists()
                or Call.objects.filter(provider_code=code).exists()):
            raise BusinessException("供应商不存在", status_code=404)
        if kind == "transactions":
            query = Movement.objects.filter(provider_code=code).order_by("-id")
            fields = ("id", "kind", "amount", "balance_before", "balance_after", "task_id", "actor", "note", "created_at")
        else:
            query = Call.objects.filter(provider_code=code).order_by("-occurred_at", "task_id")
            fields = ("task_id", "model_code", "model_name", "provider_request_id", "status", "billable", "cost_cny", "cost_source", "debited_cny", "occurred_at")
        items = [{key: str(v) if isinstance(v, Decimal) else v for key, v in item.items()}
                 for item in query.values(*fields)[offset:offset + limit]]
        models = list(Call.objects.filter(provider_code=code).values("model_code", "model_name")
                      .annotate(call_count=Count("task_id"), total_cost_cny=Sum("cost_cny"),
                                missing_cost_tasks=Count("task_id", filter=Q(billable=True, cost_cny__isnull=True)))
                      .order_by("model_code"))
        for model in models:
            model["total_cost_cny"] = str(model["total_cost_cny"] or ZERO)
        return {"items": items, "total": query.count(), "models": models, "offset": offset, "limit": limit,
                "analytics": ProviderBalanceService.analytics(code=code)}

    @staticmethod
    @transaction.atomic
    def correct_cost(code, task_id, value, actor, note):
        if not hispeed.is_allowed(code):
            raise BusinessException("供应商不存在", 404)
        row = _account(code, lock=True)
        call = Call.objects.select_for_update().filter(provider_code=code, task_id=task_id).first()
        value = amount(value)
        if call is None:
            raise BusinessException("调用记录不存在", status_code=404)
        if value is None:
            raise BusinessException("成本必须是非负有效金额", status_code=400)
        if not note.strip():
            raise BusinessException("请填写成本校准原因", status_code=400)
        target = value if call.occurred_at >= row.tracking_started_at else ZERO
        delta = target - call.debited_cny
        if delta or call.cost_cny != value or not call.manual_override:
            _move(row, -delta, "cost_correction", task_id=task_id, actor=actor, note=note)
        call.cost_cny, call.debited_cny = value, target
        call.billable, call.manual_override, call.cost_source = True, True, "manual"
        call.save()
        return {"task_id": task_id, "balance": str(row.balance)}

    @staticmethod
    def notify_low_balances(now=None):
        """Lease delivery per supplier; failures retry next scan, successful reminders daily."""
        from django.core.mail import send_mail
        from django.conf import settings
        now = now or timezone.now()
        result = {"sent": 0, "failed": 0}
        for status in ProviderBalanceService.snapshot(now)["providers"]:
            if not status["configured"]:
                continue
            with transaction.atomic():
                account = _account(status["code"], lock=True)
                # Recheck the current balance under lock: a recharge may have just completed.
                status["balance"] = str(account.balance)
                status["warning"] = account.balance < Decimal(status["alert_threshold"])
                if not status["warning"]:
                    account.last_alert_at = None
                    account.last_alert_error = ""
                    account.save(update_fields=["last_alert_at", "last_alert_error"])
                    continue
                recipient = alert_recipient(account)
                if (not account.enabled or not recipient
                        or account.last_alert_at and now - account.last_alert_at < timedelta(days=1)
                        or account.alert_claimed_at and now - account.alert_claimed_at < timedelta(minutes=10)):
                    continue
                account.alert_claimed_at = now
                account.save(update_fields=["alert_claimed_at"])
            error = ""
            try:
                if not settings.EMAIL_HOST or not settings.DEFAULT_FROM_EMAIL:
                    raise RuntimeError("SMTP 未配置")
                sent = send_mail("供应商余额预警", (
                    f"供应商：{status['name']}（{status['code']}）\n当前余额：¥{status['balance']}\n"
                    f"近30日日均成本：¥{status['average_30d']}\n三日预警线：¥{status['alert_threshold']}\n"
                    f"缺少成本记录：{status['missing_cost_tasks']} 条；估算成本：¥{status['estimated_cost_cny']}\n"
                    "请及时核查供应商余额并充值。"), settings.DEFAULT_FROM_EMAIL, [recipient], fail_silently=False)
                if sent != 1:
                    raise RuntimeError("邮件服务未确认发送")
            except Exception as exc:
                error = str(exc) if isinstance(exc, RuntimeError) else f"邮件发送失败（{type(exc).__name__}）"
            with transaction.atomic():
                account = _account(status["code"], lock=True)
                if account.alert_claimed_at == now:
                    account.alert_claimed_at = None
                    account.last_alert_error = error[:300]
                    if not error:
                        account.last_alert_at = now
                    account.save(update_fields=["alert_claimed_at", "last_alert_error", "last_alert_at"])
            result["failed" if error else "sent"] += 1
        return result
