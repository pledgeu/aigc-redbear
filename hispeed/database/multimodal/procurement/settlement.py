"""Map an already verified final CNY debit to the isolated receipt tariff."""

import re
from decimal import Decimal, Inexact, localcontext


def receipt_args(*, reference: str, amount_cny: Decimal, source: str) -> dict:
    """Keyword arguments for gateway.billing.settle, never from an API request.

    The caller authenticates the supplier message and binds upstream job and
    account to the unique successful attempt. This only checks representation.
    """
    if source != "settled":
        raise ValueError("A final supplier debit is required")
    if not isinstance(reference, str) or not re.fullmatch(r"[a-zA-Z0-9_.:+-]{1,225}", reference):
        raise ValueError("Use a stable, opaque receipt reference")
    if (
        not isinstance(amount_cny, Decimal)
        or not amount_cny.is_finite()
        or not Decimal("0.000001") <= amount_cny <= Decimal("9223372036854.775807")
    ):
        raise ValueError("Expected a positive exact CNY debit in the pilot range")
    with localcontext() as ctx:
        ctx.prec = 24
        ctx.traps[Inexact] = True
        try:
            amount = amount_cny.quantize(Decimal("0.000001"))
        except Inexact:
            raise ValueError("Receipt exceeds micro-CNY precision") from None
        units = int(amount * 1_000_000)

    from ..gateway.metering import Receipt

    return {
        "receipt": Receipt(reference=reference, currency="CNY", amount=amount, fx_to_cny=Decimal(1)),
        "counters": {"supplier.units": units},
    }
