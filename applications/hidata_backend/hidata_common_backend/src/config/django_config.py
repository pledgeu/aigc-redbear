import os
from collections.abc import Callable
from functools import wraps

import django
from django.db import close_old_connections, connections


def setup_django():
    """
    初始化Django运行环境
    """
    os.environ.setdefault(
        "DJANGO_SETTINGS_MODULE",
        "applications.hidata_backend.hidata_common_backend.src.config.settings",
    )

    django.setup()


def django_db_connection[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    """
    管理FastAPI同步接口中的Django数据库连接

    FastAPI同步接口在线程池中运行，
    Django数据库连接保存在对应工作线程中。

    因此必须在接口实际执行的线程内：
    1. 请求开始前清理失效或过期连接；
    2. 请求结束后关闭当前线程的数据库连接。
    """

    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        close_old_connections()

        try:
            return func(*args, **kwargs)

        finally:
            connections.close_all()

    return wrapper
