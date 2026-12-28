import os
from collections.abc import Callable
from contextvars import ContextVar
from functools import wraps
from threading import local
from weakref import finalize

import django
from django.conf import settings as django_settings
from django.db import close_old_connections, connections

from ..utils.inference_metrics import sql_scope


# Only the standalone HTTP middleware opts in. The flag, never a database
# handle, travels with the request into the synchronous worker thread.
_api_reuse = ContextVar("hispeed_api_db_reuse", default=False)
_worker = local()


class _WorkerConnection:
    """Close on thread retirement, even if the Django wrapper is still cyclic."""

    def __init__(self, connection):
        self.connection = connection
        # The thread-local sentinel is released in the owning thread. A
        # process-wide atexit callback would violate Django thread affinity.
        # atexit is a writable property, typed as an attribute on a slotless stub.
        finalize(self, connection.close).atexit = False  # type: ignore[misc]


class ReuseAPIConnections:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        token = _api_reuse.set(True)
        try:
            return await self.app(scope, receive, send)
        finally:
            _api_reuse.reset(token)


def setup_django(*, standalone_api=False):
    """
    初始化Django运行环境
    """
    os.environ.setdefault(
        "DJANGO_SETTINGS_MODULE",
        "applications.hidata_backend.hidata_common_backend.src.config.settings",
    )

    if standalone_api and not django_settings.configured:
        db = django_settings.DATABASES["default"]
        if db["ENGINE"] == "django.db.backends.postgresql":
            db.setdefault("OPTIONS", {}).setdefault("connect_timeout", 3)
    django.setup()


def _release_connections(reuse: bool):
    if not reuse:
        connections.close_all()
        return
    for conn in connections.all(initialized_only=True):
        age = conn.settings_dict["CONN_MAX_AGE"]
        if (conn.alias != "default" or conn.vendor != "postgresql" or not conn.settings_dict["CONN_HEALTH_CHECKS"]
                or age is None or age <= 0 or conn.in_atomic_block or conn.needs_rollback
                or conn.errors_occurred):
            conn.close()
        else:
            # Django marks the persistent connection for a health check on
            # the next cursor and discards expired or non-autocommit handles.
            conn.close_if_unusable_or_obsolete()
            if conn.connection is not None:
                previous = getattr(_worker, "retained", None)
                if previous is None or previous.connection is not conn:
                    _worker.retained = _WorkerConnection(conn)


def django_db_connection[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    """
    管理FastAPI同步接口中的Django数据库连接

    FastAPI同步接口在线程池中运行，
    Django数据库连接保存在对应工作线程中。

    因此必须在接口实际执行的线程内：
    1. 请求开始前清理失效或过期连接；
    2. 只有独立 API 的正常返回可复用启用健康检查且未过期的 PostgreSQL 连接。
    """

    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        close_old_connections()
        reuse = False
        try:
            with sql_scope():
                result = func(*args, **kwargs)
            reuse = _api_reuse.get()
            return result
        finally:
            _release_connections(reuse)

    return wrapper
