"""Invitation attribution and immutable commission quotes, without payouts.

Companies/policy live in SystemConfig; the commission ledger is attached to its
paid Order. Payment settlement holds the user's point-account lock, serializing
first-payment eligibility across orders without a second financial transaction.
"""

from decimal import ROUND_HALF_UP, Decimal
import secrets
import string

from django.db.models import Q

from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    Order,
)
from applications.hidata_backend.hidata_common_backend.src.model.system_model import (
    SystemConfig,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)

COMPANY_PREFIX = "referral.company."
POLICY_KEY = "referral.commission_policy"
DEFAULT_RATES = {
    f"{tier}-{period}": "0"
    for tier in ("basic", "advanced")
    for period in ("monthly", "quarterly", "yearly")
}  # Explicit admin approval required; never inherit source financial rates.


def read_policy():
    row = SystemConfig.objects.filter(config_key=POLICY_KEY, status=1).first()
    return row.config_value if row else {"revision": 0, "rates": dict(DEFAULT_RATES)}


def find_company(code, *, active_only=True):
    code = str(code).strip()
    query = SystemConfig.objects.filter(
        Q(config_key__iexact=COMPANY_PREFIX + code)
        | Q(config_key__startswith=COMPANY_PREFIX, config_value__invite_code__iexact=code)
    )
    if active_only:
        query = query.filter(status=1)
    row = query.first()
    return {**row.config_value, "enabled": row.status == 1} if row else None


def generate_company_invite_code():
    """Allocate under the caller's atomic block, held through the company save.

    Existing company codes remain stable attribution IDs. A shared row lock
    serializes short-code allocation for both new companies and legacy aliases.
    Disabled companies keep their codes reserved as well.
    """
    key = "referral.invite_code_allocator"
    SystemConfig.objects.get_or_create(
        config_key=key,
        defaults={"config_value": {}, "is_public": False, "status": 1},
    )
    SystemConfig.objects.select_for_update().get(config_key=key)
    for _ in range(100):
        code = "".join(secrets.choice(string.ascii_uppercase) for _ in range(2))
        code += f"{secrets.randbelow(1000):03d}"
        if not find_company(code, active_only=False):
            return code
    raise BusinessException("邀请码生成失败，请稍后重试", status_code=503)


def company_tag(company):
    return {
        "sales_channel": "channel",
        "channel_code": company["code"],
        "channel_name": company["company_name"],
    }


def bind_registration(profile, code):
    """Bind an unassigned profile, during signup or explicit later binding."""
    from django.utils import timezone

    if (profile.metadata or {}).get("referral"):
        return

    if code.upper().startswith("P-"):
        from .personal_referral_service import bind_invitation

        bind_invitation(profile.user_id, code)
        return

    company = find_company(code)
    if not company:
        raise BusinessException(
            "邀请码不存在或已停用，请检查或留空", status_code=422
        )
    if company["recipient_user_id"] == profile.user_id:
        raise BusinessException("不能使用自己的邀请码", status_code=422)
    metadata = dict(profile.metadata or {})
    if metadata.get("referral"):
        return
    group_settings = (company.get("group_settings") or {}) if isinstance(company, dict) else {}
    member_limit = group_settings.get("member_limit")
    if member_limit:
        from applications.hidata_backend.hidata_common_backend.src.model.users_model import UserProfile
        current = UserProfile.objects.filter(metadata__referral__channel_code=company["code"]).count()
        if current >= int(member_limit):
            raise BusinessException("该群组成员已满，请联系群管理员", status_code=409)
    metadata["referral"] = {
        **company_tag(company),
        "recipient_user_id": company["recipient_user_id"],
        "bound_at": timezone.now().isoformat(),
        "group_status": "pending" if group_settings.get("require_approval") else "active",
    }
    profile.metadata = metadata
    profile.save(update_fields=["metadata", "updated_at"])


def referral_snapshot(order):
    """Quote policy and payee at order creation; admin edits affect new orders."""
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
        UserProfile,
    )

    profile = UserProfile.objects.filter(user_id=order.user_id).first()
    referral = (profile.metadata or {}).get("referral", {}) if profile else {}
    tag = (order.metadata or {}).get("membership", {})
    company = find_company(referral.get("channel_code", "")) if referral else None
    if not company:
        return {}
    if order.order_type == "point_recharge":
        return {
            "kind": "company", "company_code": company["code"],
            "company_name": company["company_name"],
            "recipient_user_id": company["recipient_user_id"],
            "rate_percent": "5", "basis": "paid_cny",
            "eligibility": "every_recharge", "rule_version": "recharge-20261116",
            "settlement_method": "undecided",
        }
    features = (
        (order.product_snapshot or {}).get("features", {})
        if order.order_type == "plan_purchase"
        else tag
    )
    tier = features.get("membership_tier", features.get("tier", "none"))
    period = features.get("billing_period")
    if period is None:
        months = features.get("duration_months")
        period = (
            {1: "monthly", 3: "quarterly", 12: "yearly"}.get(months)
            if type(months) is int
            else None
        )
    if period not in {"monthly", "quarterly", "yearly"}:
        period = None
    policy = read_policy()
    return {
        "company_code": company["code"],
        "company_name": company["company_name"],
        "recipient_user_id": company["recipient_user_id"],
        "tier": tier,
        "billing_period": period,
        "rate_percent": str(policy["rates"].get(f"{tier}-{period}", "0")),
        "policy_revision": policy["revision"],
    }


def record_first_payment_commission(order, paid_at):
    """Caller holds point-account lock AND order lock in the payment transaction.

    New recharge quotes accrue 5% on every paid order. Older quotes and member
    purchases retain their first-payment rule. Nothing is paid out here.
    """
    metadata = dict(order.metadata or {})
    quote = metadata.get("referral", {})
    personal = metadata.get("personal_referral", {})
    if not quote and personal.get("settlement_method") == "undecided":
        quote = {
            "kind": "personal", "company_code": "", "company_name": "个人邀请",
            "recipient_user_id": personal["inviter_id"],
            "rate_percent": str(personal["rate"]), "basis": personal["basis"],
            "eligibility": personal["eligibility"], "rule_version": personal["rule_version"],
        }
    if not quote:
        return
    if "commission" in metadata:
        return
    previous = Order.objects.filter(user_id=order.user_id, amount__gt=0).exclude(
        id=order.id
    )
    # Include historic paid rows without paid_at and refunded rows as well.
    from django.db.models import Q

    first = not previous.filter(
        Q(paid_at__isnull=False) | Q(status__in=["paid", "refunded"])
    ).exists()
    every_recharge = quote.get("eligibility") == "every_recharge" and getattr(order, "order_type", None) == "point_recharge"
    rate = Decimal(str(quote.get("rate_percent", "0")))
    reason = (
        "not_first_payment"
        if not first and not every_recharge
        else "no_company"
        if not quote
        else "self_referral"
        if quote.get("recipient_user_id") == order.user_id
        else "unsupported_currency"
        if order.currency != "CNY"
        else "no_rate"
        if rate <= 0
        else ""
    )
    amount = (
        (order.amount * rate / 100).quantize(Decimal("0.0001") if every_recharge else Decimal("0.01"), rounding=ROUND_HALF_UP)
        if not reason
        else Decimal("0.00")
    )
    metadata["commission"] = {
        **quote,
        "first_payment": first,
        "status": "pending" if amount > 0 else "ineligible",
        "settlement_method": "undecided",
        "reason": reason or ("below_cent" if amount == 0 else ""),
        "amount": str(amount),
        "base_amount": str(order.amount),
        "currency": "CNY",
        "recorded_at": paid_at.isoformat(),
    }
    order.metadata = metadata
    order.save(update_fields=["metadata", "updated_at"])


def cancel_commission(order):
    commission = (order.metadata or {}).get("commission")
    if commission and commission.get("status") == "pending":
        order.metadata = {
            **order.metadata,
            "commission": {
                **commission,
                "status": "cancelled",
                "reason": "order_refunded",
            },
        }
        order.save(update_fields=["metadata", "updated_at"])
