import os
from collections.abc import Callable
from functools import wraps

import django
from django.db import close_old_connections, connections


def setup_django() -> None:
    """
    初始化 Canvas Backend 使用的 Django ORM 环境。
    """
    os.environ.setdefault(
        "DJANGO_SETTINGS_MODULE",
        ("applications.hidata_backend.hidata_canvas_backend.src.config.settings"),
    )

    django.setup()


def django_db_connection[**P, R](
    func: Callable[P, R],
) -> Callable[P, R]:
    """
    管理 FastAPI 同步路由在线程池中使用的 Django 数据库连接。
    """

    @wraps(func)
    def wrapper(
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> R:
        close_old_connections()

        try:
            return func(
                *args,
                **kwargs,
            )
        finally:
            connections.close_all()

    return wrapper
