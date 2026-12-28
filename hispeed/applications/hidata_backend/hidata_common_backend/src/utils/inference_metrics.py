"""Bounded numeric observations only. No network calls, Redis keys or SQL text."""
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from functools import wraps
import json
import logging
import math
import os
from time import perf_counter, time

LOG = logging.getLogger("hidata.hispeed.metrics")
PREFIX = "hispeed.metrics.v1 "
OPERATIONS = frozenset({
    "http", "aiend", "stream", "worker", "cooldown", "quote", "admission", "transfer",
})
LABELS = frozenset({
    "native", "console", "seedance", "compat", "image", "chat", "other", "read", "write",
    "submit", "poll", "generate", "estimate", "upload", "media", "delivery", "route",
    "history", "detail", "models", "files", "usage", "quotes",
})
OUTCOMES = frozenset({
    "ok", "rejected", "unauthorized", "throttled", "failed", "timeout", "interrupted",
    "unavailable", "blocked", "available", "unknown", "cancelled", "occupied",
})
FIELDS = frozenset({
    "elapsed_ms", "headers_ms", "ttft_ms", "completion_tokens", "queries", "slow_queries",
    "sql_ms", "max_sql_ms", "active_ms", "dispatch_ms", "retry_after_s",
})


def enabled():
    return os.getenv("HISPEED_TELEMETRY") == "1"


def emit(operation, label, outcome, *, route="other", **values):
    """Metric failures cannot turn a paid success into an ambiguous result."""
    if not enabled():
        return
    try:
        if operation not in OPERATIONS or label not in LABELS or route not in LABELS or outcome not in OUTCOMES:
            return
        numeric = {k: round(v, 3) for k, v in values.items()
                   if k in FIELDS and type(v) in (int, float) and 0 <= v < 10**15 and math.isfinite(v)}
        LOG.info("%s%s", PREFIX, json.dumps({
            "at_ms": int(time() * 1000), "operation": operation, "label": label,
            "route": route, "outcome": outcome, **numeric,
        }, separators=(",", ":"), allow_nan=False))
    except Exception:
        # Logging handlers can fail while closing files or flushing buffers.
        pass


def elapsed(start):
    return max(0.0, (perf_counter() - start) * 1000)


def outcome(status):
    if status in (401, 403):
        return "unauthorized"
    if status == 429:
        return "throttled"
    if status in (408, 504):
        return "timeout"
    if 400 <= status < 500:
        return "rejected"
    if status >= 500:
        return "unavailable" if status == 503 else "failed"
    return "ok"


def measure(operation, label):
    """Decorate a synchronous boundary. Never retry or inspect bodies."""
    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            if not enabled():
                return function(*args, **kwargs)
            start = perf_counter()
            result = "failed"
            try:
                value = function(*args, **kwargs)
                result = "ok"
                return value
            except Exception as exc:
                status = getattr(exc, "status_code", None)
                if not isinstance(status, int):
                    status = getattr(exc, "status", 500)
                code = getattr(exc, "error_code", "")
                if isinstance(exc, TimeoutError) or isinstance(code, str) and code.endswith("_TIMEOUT"):
                    result = "timeout"
                elif isinstance(status, int) and status >= 400:
                    result = outcome(status)
                raise
            finally:
                emit(operation, label, result, elapsed_ms=elapsed(start))
        return wrapped
    return decorate


class RequestStats:
    """Owned by a single ASGI request and its sequential ORM thread calls."""
    def __init__(self):
        self.start = perf_counter()
        self.sql_ms = self.max_sql_ms = 0.0
        self.dispatch_ms: float | None = None
        self.active_ms = 0.0
        self.queries = self.slow_queries = 0
        self.ttft_ms: float | None = None
        self.stream_error = False

    def query(self, execute, sql, params, many, context):
        start = perf_counter()
        try:
            return execute(sql, params, many, context)
        finally:
            duration = elapsed(start)
            self.queries += 1
            self.sql_ms += duration
            self.max_sql_ms = max(self.max_sql_ms, duration)
            if duration >= 200:
                self.slow_queries += 1

    @contextmanager
    def sync_work(self, connection):
        # Includes validation and peer checks before the first Django scope.
        if self.dispatch_ms is None:
            self.dispatch_ms = elapsed(self.start)
        start = perf_counter()
        try:
            with connection.execute_wrapper(self.query):
                yield
        finally:
            self.active_ms += elapsed(start)


ACTIVE: ContextVar[RequestStats | None] = ContextVar("hispeed_request_stats", default=None)


def sql_scope():
    stats = ACTIVE.get()
    if stats is None:
        return nullcontext()
    from django.db import connection
    if stats.query in connection.execute_wrappers:
        return nullcontext()
    return stats.sync_work(connection)


def has_fragment(choices):
    """A role preamble, heartbeat and receipt carry no generated content."""
    for part in choices:
        delta = part.get("delta") or {}
        if any(delta.get(k) for k in ("content", "reasoning_content", "refusal")):
            return True
        for tool in delta.get("tool_calls") or []:
            function = tool.get("function") or {}
            if function.get("arguments") or function.get("name"):
                return True
    return False


def stream_frame(payload):
    stats = ACTIVE.get()
    if stats is None:
        return
    try:
        if "error" in payload:
            stats.stream_error = True
        elif stats.ttft_ms is None and has_fragment(payload.get("choices") or []):
            stats.ttft_ms = elapsed(stats.start)
    except (TypeError, AttributeError):
        pass
