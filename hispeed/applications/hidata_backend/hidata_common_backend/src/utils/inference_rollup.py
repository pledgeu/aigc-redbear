"""Aggregate a JSON log stream with bounded storage, independent of Django."""
from bisect import bisect_left
from collections import Counter
import json
from math import ceil, isfinite

from .inference_metrics import FIELDS, LABELS, OPERATIONS, OUTCOMES, PREFIX

# Approximate nearest ranks by conservative upper bucket edges. The final
# bucket uses the maximum actually observed, never infinity or a clipped sample.
BOUNDS = tuple(m * (10 ** e) for e in range(-2, 9) for m in (1, 1.25, 1.5, 2, 2.5, 3, 4, 5, 6, 8))
MAX_LINE = 16384
MAX_SERIES = 256


class Histogram:
    def __init__(self):
        self.bins = [0] * (len(BOUNDS) + 1)
        self.total = self.maximum = 0.0
        self.samples = 0

    def add(self, ms):
        if type(ms) not in (float, int) or not 0 <= ms < 10**15 or not isfinite(ms):
            return
        self.bins[bisect_left(BOUNDS, ms)] += 1
        self.total += ms
        self.maximum = max(ms, self.maximum)
        self.samples += 1

    def upper(self, percentile):
        if not self.samples:
            return None
        target = ceil(self.samples * percentile / 100)
        for i, count in enumerate(self.bins):
            target -= count
            if target <= 0:
                return min(BOUNDS[i], self.maximum) if i < len(BOUNDS) else self.maximum
        return self.maximum

    def summary(self):
        return {"samples": self.samples, "sum_ms": round(self.total, 3),
                "max_ms": self.maximum if self.samples else None,
                **{f"p{p}_upper_ms": self.upper(p) for p in (50, 95, 99)}}


class Series:
    def __init__(self):
        self.outcomes: Counter = Counter()
        self.times: dict[str, Histogram] = {}
        self.totals: Counter = Counter()
        self.metered_ms = 0.0

    def observe(self, item):
        self.outcomes[item["outcome"]] += 1
        for key in FIELDS.intersection(item):
            value = item[key]
            if key.endswith("_ms"):
                self.times.setdefault(key, Histogram()).add(value)
            else:
                self.totals[key] += value
        if "completion_tokens" in item and "elapsed_ms" in item:
            self.metered_ms += item["elapsed_ms"]

    def report(self, seconds):
        count = sum(self.outcomes.values())
        result = {"events": count, "per_second": round(count / seconds, 5),
                  "success_ratio": round(self.outcomes["ok"] / count, 6) if count else None,
                  "outcomes": dict(self.outcomes), "totals": dict(self.totals),
                  "durations": {k: v.summary() for k, v in self.times.items()}}
        if self.metered_ms:
            result["completion_tokens_per_stream_second"] = round(
                self.totals["completion_tokens"] * 1000 / self.metered_ms, 3)
            result["completion_tokens_per_wall_second"] = round(self.totals["completion_tokens"] / seconds, 3)
        return result


def _read(line):
    line = line.decode("utf-8").strip()
    if line.startswith("{"):
        envelope = json.loads(line)
        line = envelope.get("message", envelope.get("msg"))
    if not isinstance(line, str) or not line.startswith(PREFIX):
        return None
    item = json.loads(line[len(PREFIX):])
    if (not isinstance(item, dict) or set(item) - FIELDS - {"operation", "label", "route", "outcome", "at_ms"}
            or item["operation"] not in OPERATIONS or item["label"] not in LABELS
            or item["route"] not in LABELS or item["outcome"] not in OUTCOMES
            or type(item["at_ms"]) is not int):
        raise ValueError()
    for key in FIELDS.intersection(item):
        value = item[key]
        if (type(value) not in (int, float) or not 0 <= value < 10**15 or not isfinite(value)
                or (not key.endswith("_ms") and type(value) is not int)):
            raise ValueError()
    return item


def aggregate(stream, *, start, end, worker_slots=None):
    """Only count completed observations in the explicit half-open interval."""
    seconds = (end - start).total_seconds()
    if start.tzinfo is None or end.tzinfo is None or not 0 < seconds <= 86400:
        raise ValueError("Expected a positive time window up to one day with explicit timezone")
    if worker_slots is not None and not 1 <= worker_slots <= 100000:
        raise ValueError("Invalid worker capacity")
    groups: dict[tuple, Series] = {}
    rejected = ignored = 0
    low, high = start.timestamp() * 1000, end.timestamp() * 1000
    while line := stream.readline(MAX_LINE + 1):
        if len(line) > MAX_LINE:
            while line and not line.endswith(b"\n"):
                line = stream.readline(MAX_LINE + 1)
            rejected += 1
            continue
        try:
            item = _read(line)
            if not item or not low <= item["at_ms"] < high:
                ignored += 1
                continue
            key = item["operation"], item["label"], item["route"]
            if key not in groups:
                if len(groups) >= MAX_SERIES:
                    raise ValueError()
                groups[key] = Series()
            groups[key].observe(item)
        except (TypeError, ValueError, KeyError, RecursionError):
            rejected += 1
    rows = []
    for (operation, label, route), series in sorted(groups.items()):
        row = {"operation": operation, "label": label, "route": route, **series.report(seconds)}
        if operation == "worker" and worker_slots and "active_ms" in series.times:
            row["completed_busy_time_ratio"] = round(series.times["active_ms"].total / (worker_slots * seconds * 1000), 6)
        if operation in ("cooldown", "worker"):
            row.pop("success_ratio")
        rows.append(row)
    return {"from": start.isoformat(), "until_exclusive": end.isoformat(),
            "rejected_lines": rejected, "ignored_lines": ignored, "series": rows}
