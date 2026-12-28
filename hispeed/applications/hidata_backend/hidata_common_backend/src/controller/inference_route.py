"""Measure the complete HTTP exchange including deferred SSE and file responses."""
from fastapi.routing import APIRoute

from ..utils import inference_metrics as metrics


def protocol(path, request_path=""):
    if path.endswith("/chat/completions"):
        return "chat"
    if "/images/" in path:
        return "image"
    if "/contents/generations/tasks" in path:
        return "seedance"
    # Nested FastAPI routers can expose just the final path template.
    # Inspect only known prefixes, never export request paths or parameters.
    if path.startswith("/api/developers/") or request_path.startswith("/api/developers/"):
        return "console"
    if path.startswith("/api/open/") or request_path.startswith("/api/open/"):
        return "native"
    return "compat"


def route_group(path, method):
    # Only static route templates reach here. Never publish unmatched paths.
    if path.endswith(("/generations", "/predictions", "/contents/generations/tasks")):
        return "history" if method == "GET" or path.endswith("/predictions") else "submit"
    if path.endswith(("/chat/completions", "/images/edits", "/{model_path:path}")):
        return "submit"
    if path.endswith(("/result", "/{task_id}")):
        return "detail"
    if "/files" in path or "/media/" in path or "/outputs/" in path:
        return "files"
    if "/models" in path:
        return "models"
    if path.endswith("/usage"):
        return "usage"
    if path.endswith(("/quotes", "/model/price")):
        return "quotes"
    return "read" if method == "GET" else "write"


class InferenceRoute(APIRoute):
    async def handle(self, scope, receive, send):
        if not metrics.enabled():
            return await super().handle(scope, receive, send)
        stats = metrics.RequestStats()
        token = metrics.ACTIVE.set(stats)
        status = 500
        headers_ms = None
        complete = False
        interrupted = True

        async def observe(message):
            nonlocal headers_ms, status, complete
            await send(message)
            if message["type"] == "http.response.start":
                status = message["status"]
                headers_ms = metrics.elapsed(stats.start)
            elif message["type"] == "http.response.body" and not message.get("more_body"):
                complete = True

        try:
            await super().handle(scope, receive, observe)
            interrupted = False
        finally:
            metrics.ACTIVE.reset(token)
            result = "interrupted" if interrupted or not complete else metrics.outcome(status)
            if stats.stream_error:
                result = "failed"
            metrics.emit("http", protocol(self.path, scope["path"]), result, route=route_group(self.path, scope["method"]),
                         elapsed_ms=metrics.elapsed(stats.start), headers_ms=headers_ms, ttft_ms=stats.ttft_ms,
                         dispatch_ms=stats.dispatch_ms, active_ms=stats.active_ms,
                         queries=stats.queries, slow_queries=stats.slow_queries,
                         sql_ms=stats.sql_ms, max_sql_ms=stats.max_sql_ms)
