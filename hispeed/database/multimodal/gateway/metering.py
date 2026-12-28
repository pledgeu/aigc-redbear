"""Server-side conversion of normalized media measurements to exact rate lines."""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from math import ceil

from django.db import connection


@dataclass(frozen=True)
class Item:
    direction: str
    role: str
    modality: str
    width_px: int | None = None
    height_px: int | None = None
    quality: str | None = None
    resolution: str | None = None
    duration_ms: int | None = None
    generated_ms: int | None = None
    frame_count: int | None = None
    audio_tokens: int | None = None
    receipt_ref: str | None = None
    sample_rate_hz: int | None = None

    def __post_init__(self):
        if self.direction not in ("in", "out") or self.modality not in ("text", "image", "audio", "video"):
            raise ValueError("Unsupported media item")
        for v in (
            self.width_px,
            self.height_px,
            self.duration_ms,
            self.generated_ms,
            self.frame_count,
            self.audio_tokens,
            self.sample_rate_hz,
        ):
            if v is not None and (type(v) is not int or not 0 <= v < 2**63):
                raise ValueError("Expected unsigned integer measurement")
        if self.audio_tokens is not None and (self.modality != "audio" or not self.receipt_ref):
            raise ValueError("Audio token count requires provider evidence")

    def variant(self, choices):
        # Ordered from most specific to base. Never accept a client-supplied tariff identifier.
        size = f"{self.width_px}x{self.height_px}" if self.width_px and self.height_px else None
        for name in (
            f"{size}.{self.quality}" if size and self.quality else None,
            f"{self.resolution}.{self.quality}" if self.resolution and self.quality else None,
            size,
            self.resolution,
            self.quality,
            "base",
        ):
            if name in choices:
                return name
        raise ValueError("No matching media price band")

    def values(self):
        side = self.direction
        if self.modality == "image":
            yield f"image.{side}", 1
            yield "image.pixels", self.width_px * self.height_px if self.width_px and self.height_px else None
        if self.modality == "audio":
            yield f"audio.{side}_ms", self.duration_ms
            yield f"audio.{side}_tokens", self.audio_tokens
        if self.modality == "video":
            yield f"video.{side}_ms", self.duration_ms
            yield "video.frames", self.frame_count
            if side == "out":
                yield "video.generated_ms", self.generated_ms


@dataclass(frozen=True)
class Receipt:
    reference: str
    currency: str
    amount: Decimal
    fx_to_cny: Decimal

    def __post_init__(self):
        if (
            not all(isinstance(n, Decimal) and n.is_finite() for n in (self.amount, self.fx_to_cny))
            or self.amount < 0
            or self.fx_to_cny <= 0
        ):
            raise ValueError("Cost and FX must be exact and finite")


@dataclass(frozen=True)
class Line:
    meter: str
    variant: str
    quantity: int
    source: str
    step: int
    rate: Decimal

    @property
    def amount(self):
        return Fraction(self.rate) * ((self.quantity + self.step - 1) // self.step)


def lines(tariff, items, *, counters=None):
    """Build one line per meter/band. counters are trusted adapter observations only."""
    bands = defaultdict(dict)
    mandatory = set()
    with connection.cursor() as cur:
        cur.execute(
            """SELECT r.meter,r.variant,r.step,r.unit_price,r.required,m.source
                       FROM hs_mm.rates r JOIN hs_mm.meters m ON m.code=r.meter
                       WHERE r.tariff_id=%s ORDER BY 1,2""",
            [tariff],
        )
        for code, band, step, unit_price, required, source in cur:
            bands[code][band] = (step, unit_price, source)
            if required:
                mandatory.add(code)
    quantities = defaultdict(int)
    for item in items:
        for code, qty in item.values():
            if code not in bands:
                continue
            if qty is None:
                if code in mandatory:
                    raise ValueError(f"Missing quantity for {code}")
                continue
            variant = item.variant(bands[code])
            source = "upstream" if code.endswith("_tokens") else "platform"
            quantities[code, variant, source] += qty
    for code in ("api.calls", "task.count"):
        if code in bands:
            quantities[code, "base", "platform"] = 1
    for code, value in (counters or {}).items():
        if code not in bands:
            continue
        if code not in (
            "image.ops",
            "audio.ops",
            "video.ops",
            "audio.characters",
            "compute.ms",
            "supplier.units",
        ):
            raise ValueError("A scalar counter cannot override measured media or call counts")
        if type(value) is not int or not 0 <= value < 2**63:
            raise ValueError("Invalid adapter counter")
        quantities[code, "base", "upstream" if code == "supplier.units" else "platform"] = value
    if mandatory - {key[0] for key in quantities}:
        raise ValueError("Missing mandatory meter")
    result = []
    for (code, band, source), qty in sorted(quantities.items()):
        step, rate, allowed = bands[code][band]
        if allowed not in ("either", source):
            raise ValueError("Unsupported meter origin")
        result.append(Line(code, band, qty, source, step, rate))
    return result


def estimate(tariff, items, point_value, *, counters=None, cost_bound=None):
    with connection.cursor() as cur:
        cur.execute(
            "SELECT multiplier FROM hs_mm.tariffs WHERE id=%s AND side='sale' AND sealed AND enabled",
            [tariff],
        )
        row = cur.fetchone()
    if row is None:
        raise ValueError("No effective tariff")
    if row[0] is not None:
        if not isinstance(cost_bound, Decimal) or not cost_bound.is_finite() or cost_bound < 0:
            raise ValueError("Verified supplier CNY upper bound required")
        sale = Fraction(cost_bound) * Fraction(row[0])
    else:
        quote = lines(tariff, items, counters=counters)
        if not quote:
            raise ValueError("No price evidence")
        sale = sum(line.amount for line in quote)
    points = ceil(sale / Fraction(point_value))
    if points >= 2**63:
        raise ValueError("Point overflow")
    return points


def record_items(cur, req, when, cap, items):
    for n, item in enumerate(items, 1):
        cur.execute(
            "INSERT INTO hs_mm.io_items VALUES(%s,%s,%s,%s,%s,%s,%s)",
            [when, req, n, cap, item.direction, item.role, item.modality],
        )
        key = [when, req, n]
        if item.modality == "image":
            cur.execute(
                """INSERT INTO hs_mm.image_usage(accepted_at,request_id,item_no,width_px,height_px,quality,resolution)
                           VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                key + [item.width_px, item.height_px, item.quality, item.resolution],
            )
        elif item.modality == "audio":
            cur.execute(
                """INSERT INTO hs_mm.audio_usage(accepted_at,request_id,item_no,duration_ms,audio_tokens,
                           receipt_ref,sample_rate_hz) VALUES(%s,%s,%s,%s,%s,%s,%s)""",
                key + [item.duration_ms, item.audio_tokens, item.receipt_ref, item.sample_rate_hz],
            )
        elif item.modality == "video":
            cur.execute(
                """INSERT INTO hs_mm.video_usage(accepted_at,request_id,item_no,duration_ms,generated_ms,
                           width_px,height_px,resolution,frame_count) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                key
                + [
                    item.duration_ms,
                    item.generated_ms,
                    item.width_px,
                    item.height_px,
                    item.resolution,
                    item.frame_count,
                ],
            )
