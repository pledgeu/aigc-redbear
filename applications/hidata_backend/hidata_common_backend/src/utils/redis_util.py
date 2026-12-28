import json
import uuid
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, NoReturn

from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)

try:
    from redis import ConnectionPool, Redis
    from redis.exceptions import RedisError
except ModuleNotFoundError as exc:
    ConnectionPool = None
    Redis = None
    RedisError = Exception
    _REDIS_IMPORT_ERROR = exc
else:
    _REDIS_IMPORT_ERROR = None


class RedisUtilError(RuntimeError):
    """
    Redis操作异常
    """


class RedisSerializationError(RedisUtilError):
    """
    Redis数据序列化或反序列化异常
    """


class _UnavailableRedisClient:
    def __init__(self, reason: str) -> None:
        self.reason = reason

    def __getattr__(self, _: str):
        raise RedisUtilError(self.reason)

    def close(self) -> None:
        return


class _UnavailableRedisPool:
    def disconnect(self) -> None:
        return


def _raise_unavailable_redis(*_: Any, **__: Any):
    raise RedisUtilError("Redis Python依赖未安装，当前开发环境已降级为无Redis启动")


class RedisUtil:
    """
    Redis基础工具类

    负责：
    1. 复用Redis连接池；
    2. 统一Key命名空间；
    3. 字符串和JSON缓存；
    4. TTL管理；
    5. 原子计数；
    6. 安全分布式锁；
    7. 基于SCAN的批量删除。

    说明：
    Redis异常不会在本工具层静默忽略。

    普通查询缓存是否允许降级，
    应由具体Service决定。

    登录限流、接口幂等、分布式锁等
    安全逻辑不能默认降级。
    """

    _RELEASE_LOCK_SCRIPT = """
    if redis.call(
        "GET",
        KEYS[1]
    ) == ARGV[1] then
        return redis.call(
            "DEL",
            KEYS[1]
        )
    end

    return 0
    """

    _INCREMENT_SCRIPT = """
    local existed = redis.call(
        "EXISTS",
        KEYS[1]
    )

    local value = redis.call(
        "INCRBY",
        KEYS[1],
        ARGV[1]
    )

    if (
        existed == 0
        and tonumber(ARGV[2]) > 0
    ) then
        redis.call(
            "EXPIRE",
            KEYS[1],
            ARGV[2]
        )
    end

    return value
    """

    def __init__(
        self,
        host: str | None = None,
        port: int | None = None,
        db: int | None = None,
        username: str | None = None,
        password: str | None = None,
        key_prefix: str | None = None,
        max_connections: int | None = None,
        socket_connect_timeout: float | None = None,
        socket_timeout: float | None = None,
        health_check_interval: int | None = None,
    ):
        if _REDIS_IMPORT_ERROR is not None:
            environment = str(settings.APP_ENV or "production").strip().lower()
            if environment in {"production", "staging"}:
                raise RedisUtilError(
                    "生产/预发环境必须安装redis Python依赖，禁止无Redis启动"
                ) from _REDIS_IMPORT_ERROR

            self._key_prefix = (
                (
                    key_prefix
                    or getattr(settings, "REDIS_KEY_PREFIX", None)
                    or "hidata_common_backend"
                )
                .strip()
                .strip(":")
            )
            self._client = _UnavailableRedisClient(
                "Redis Python依赖未安装，当前开发环境已降级为无Redis启动"
            )
            self._pool = _UnavailableRedisPool()
            self._release_lock = _raise_unavailable_redis
            self._increment_script = _raise_unavailable_redis
            return

        resolved_host = host or getattr(settings, "REDIS_HOST", None) or "127.0.0.1"

        resolved_port = int(
            port
            if port is not None
            else (getattr(settings, "REDIS_PORT", None) or 6379)
        )

        resolved_db = int(
            db if db is not None else (getattr(settings, "REDIS_DB", None) or 0)
        )

        resolved_username = (
            username
            if username is not None
            else (getattr(settings, "REDIS_USERNAME", None) or None)
        )

        resolved_password = (
            password
            if password is not None
            else (getattr(settings, "REDIS_PASSWORD", None) or None)
        )

        resolved_key_prefix = (
            key_prefix
            or getattr(settings, "REDIS_KEY_PREFIX", None)
            or "hidata_common_backend"
        )

        resolved_max_connections = int(
            max_connections
            if max_connections is not None
            else (getattr(settings, "REDIS_MAX_CONNECTIONS", None) or 50)
        )

        resolved_connect_timeout = float(
            socket_connect_timeout
            if socket_connect_timeout is not None
            else (getattr(settings, "REDIS_SOCKET_CONNECT_TIMEOUT", None) or 3)
        )

        resolved_socket_timeout = float(
            socket_timeout
            if socket_timeout is not None
            else (getattr(settings, "REDIS_SOCKET_TIMEOUT", None) or 3)
        )

        resolved_health_check_interval = int(
            health_check_interval
            if health_check_interval is not None
            else (getattr(settings, "REDIS_HEALTH_CHECK_INTERVAL", None) or 30)
        )

        if not isinstance(resolved_host, str):
            raise TypeError("REDIS_HOST必须是字符串")

        resolved_host = resolved_host.strip()

        if not resolved_host:
            raise ValueError("REDIS_HOST不能为空")

        if resolved_port < 1 or resolved_port > 65535:
            raise ValueError("REDIS_PORT必须在1到65535之间")

        if resolved_db < 0:
            raise ValueError("REDIS_DB不能小于0")

        if resolved_max_connections < 1:
            raise ValueError("REDIS_MAX_CONNECTIONS必须大于0")

        if resolved_connect_timeout <= 0:
            raise ValueError("REDIS_SOCKET_CONNECT_TIMEOUT必须大于0")

        if resolved_socket_timeout <= 0:
            raise ValueError("REDIS_SOCKET_TIMEOUT必须大于0")

        if resolved_health_check_interval < 0:
            raise ValueError("REDIS_HEALTH_CHECK_INTERVAL不能小于0")

        self._key_prefix = resolved_key_prefix.strip().strip(":")

        if not self._key_prefix:
            raise ValueError("REDIS_KEY_PREFIX不能为空")

        self._pool = ConnectionPool(
            host=resolved_host,
            port=resolved_port,
            db=resolved_db,
            username=resolved_username,
            password=resolved_password,
            max_connections=(resolved_max_connections),
            decode_responses=True,
            encoding="utf-8",
            socket_connect_timeout=(resolved_connect_timeout),
            socket_timeout=(resolved_socket_timeout),
            socket_keepalive=True,
            health_check_interval=(resolved_health_check_interval),
        )

        self._client = Redis(connection_pool=self._pool)

        self._release_lock = self._client.register_script(self._RELEASE_LOCK_SCRIPT)

        self._increment_script = self._client.register_script(self._INCREMENT_SCRIPT)

    @staticmethod
    def _raise_redis_error(operation: str, exc: RedisError) -> NoReturn:
        """
        统一转换Redis客户端异常。

        不在错误信息中暴露连接地址、
        用户名、密码等敏感配置。
        """
        raise RedisUtilError(f"Redis{operation}失败") from exc

    @staticmethod
    def _validate_ttl(ttl_seconds: int | None):
        """
        校验TTL。

        None表示不设置过期时间。
        """
        if ttl_seconds is None:
            return

        if (
            isinstance(ttl_seconds, bool)
            or not isinstance(ttl_seconds, int)
            or ttl_seconds <= 0
        ):
            raise ValueError("ttl_seconds必须是大于0的整数")

    @staticmethod
    def _json_default(value: Any) -> Any:
        """
        JSON序列化扩展。
        """
        if isinstance(value, (datetime, date)):
            return value.isoformat()

        if isinstance(value, Decimal):
            return str(value)

        if isinstance(value, Enum):
            return value.value

        if is_dataclass(value):
            return asdict(value)

        model_dump = getattr(value, "model_dump", None)

        if callable(model_dump):
            return model_dump(mode="json")

        raise TypeError(f"不支持序列化的数据类型：{type(value).__name__}")

    def namespaced_key(self, key: str) -> str:
        """Key namespace for atomic multi-key operations such as SMS limits."""
        return self._build_key(key)

    def _build_key(self, key: str) -> str:
        """
        添加统一Key前缀。
        """
        if not isinstance(key, str):
            raise TypeError("Redis Key必须是字符串")

        normalized_key = key.strip().strip(":")

        if not normalized_key:
            raise ValueError("Redis Key不能为空")

        if len(normalized_key) > 512:
            raise ValueError("Redis Key长度不能超过512")

        return f"{self._key_prefix}:{normalized_key}"

    @property
    def client(self) -> Redis:
        """
        获取底层Redis客户端。

        仅在Pipeline、Hash、Set、
        Sorted Set等工具类尚未封装的场景使用。
        """
        return self._client

    def ping(self) -> bool:
        """
        检查Redis连接。
        """
        try:
            return bool(self._client.ping())

        except RedisError as exc:
            self._raise_redis_error("连接检查", exc)

    def get(self, key: str) -> str | None:
        """
        获取字符串缓存。
        """
        redis_key = self._build_key(key)

        try:
            return self._client.get(redis_key)

        except RedisError as exc:
            self._raise_redis_error("读取", exc)

    def set(
        self, key: str, value: str | int | float, ttl_seconds: int | None = None
    ) -> bool:
        """
        设置字符串缓存。
        """
        self._validate_ttl(ttl_seconds)

        redis_key = self._build_key(key)

        try:
            return bool(self._client.set(name=redis_key, value=value, ex=ttl_seconds))

        except RedisError as exc:
            self._raise_redis_error("写入", exc)

    def set_if_absent(
        self, key: str, value: str | int | float, ttl_seconds: int
    ) -> bool:
        """
        Key不存在时原子写入。

        可用于：
        - 接口幂等；
        - 短期互斥标记；
        - 防止重复提交。
        """
        self._validate_ttl(ttl_seconds)

        redis_key = self._build_key(key)

        try:
            result = self._client.set(
                name=redis_key, value=value, ex=ttl_seconds, nx=True
            )

            return bool(result)

        except RedisError as exc:
            self._raise_redis_error("原子写入", exc)

    def get_json(self, key: str) -> Any | None:
        """
        获取JSON缓存。
        """
        raw_value = self.get(key)

        if raw_value is None:
            return None

        try:
            return json.loads(raw_value)

        except (
            TypeError,
            json.JSONDecodeError,
        ) as exc:
            raise RedisSerializationError("Redis JSON数据反序列化失败") from exc

    def set_json(self, key: str, value: Any, ttl_seconds: int | None = None) -> bool:
        """
        设置JSON缓存。
        """
        try:
            serialized_value = json.dumps(
                value,
                ensure_ascii=False,
                separators=(",", ":"),
                default=self._json_default,
            )

        except (
            TypeError,
            ValueError,
        ) as exc:
            raise RedisSerializationError("Redis JSON数据序列化失败") from exc

        return self.set(key=key, value=serialized_value, ttl_seconds=ttl_seconds)

    def delete(self, *keys: str) -> int:
        """
        删除一个或多个缓存。
        """
        if not keys:
            return 0

        redis_keys = [self._build_key(key) for key in keys]

        try:
            return int(self._client.delete(*redis_keys))

        except RedisError as exc:
            self._raise_redis_error("删除", exc)

    def exists(self, key: str) -> bool:
        """
        判断Key是否存在。
        """
        redis_key = self._build_key(key)

        try:
            return bool(self._client.exists(redis_key))

        except RedisError as exc:
            self._raise_redis_error("存在性检查", exc)

    def expire(self, key: str, ttl_seconds: int) -> bool:
        """
        更新Key过期时间。
        """
        self._validate_ttl(ttl_seconds)

        redis_key = self._build_key(key)

        try:
            return bool(self._client.expire(redis_key, ttl_seconds))

        except RedisError as exc:
            self._raise_redis_error("设置过期时间", exc)

    def ttl(self, key: str) -> int:
        """
        获取Key剩余有效时间。

        Redis返回值：
        - -2：Key不存在；
        - -1：Key未设置过期时间；
        - >=0：剩余秒数。
        """
        redis_key = self._build_key(key)

        try:
            return int(self._client.ttl(redis_key))

        except RedisError as exc:
            self._raise_redis_error("读取过期时间", exc)

    def increment(
        self, key: str, amount: int = 1, ttl_seconds: int | None = None
    ) -> int:
        """
        原子增加整数。

        如果设置TTL，仅在Key首次创建时设置，
        不会在后续递增时延长有效期。
        """
        if isinstance(amount, bool) or not isinstance(amount, int):
            raise TypeError("amount必须是整数")

        self._validate_ttl(ttl_seconds)

        redis_key = self._build_key(key)

        try:
            result = self._increment_script(
                keys=[redis_key],
                args=[
                    amount,
                    ttl_seconds or 0,
                ],
                client=self._client,
            )

            return int(result)

        except RedisError as exc:
            self._raise_redis_error("原子计数", exc)

    def acquire_lock(
        self, key: str, ttl_seconds: int = 10, token: str | None = None
    ) -> str | None:
        """
        获取带自动过期时间的分布式锁。

        获取成功返回锁Token；
        获取失败返回None。
        """
        self._validate_ttl(ttl_seconds)

        lock_token = token or uuid.uuid4().hex

        if not lock_token:
            raise ValueError("锁Token不能为空")

        lock_key = self._build_key(f"lock:{key}")

        try:
            acquired = self._client.set(
                name=lock_key, value=lock_token, ex=ttl_seconds, nx=True
            )

            if not acquired:
                return None

            return lock_token

        except RedisError as exc:
            self._raise_redis_error("获取分布式锁", exc)

    def release_lock(self, key: str, token: str) -> bool:
        """
        仅由锁持有者释放分布式锁。

        Lua脚本保证GET和DELETE原子执行，
        防止删除其他请求重新获取的锁。
        """
        if not token:
            raise ValueError("锁Token不能为空")

        lock_key = self._build_key(f"lock:{key}")

        try:
            result = self._release_lock(
                keys=[lock_key], args=[token], client=self._client
            )

            return int(result) == 1

        except RedisError as exc:
            self._raise_redis_error("释放分布式锁", exc)

    def delete_by_pattern(self, pattern: str, batch_size: int = 500) -> int:
        """
        使用SCAN批量删除匹配缓存。

        禁止使用KEYS，避免Redis数据量较大时
        阻塞服务。
        """
        if (
            isinstance(batch_size, bool)
            or not isinstance(batch_size, int)
            or batch_size < 1
        ):
            raise ValueError("batch_size必须是大于0的整数")

        redis_pattern = self._build_key(pattern)

        deleted_count = 0
        batch: list[str] = []

        try:
            for redis_key in self._client.scan_iter(
                match=redis_pattern, count=batch_size
            ):
                batch.append(redis_key)

                if len(batch) >= batch_size:
                    deleted_count += int(self._client.delete(*batch))

                    batch.clear()

            if batch:
                deleted_count += int(self._client.delete(*batch))

            return deleted_count

        except RedisError as exc:
            self._raise_redis_error("批量删除", exc)

    def close(self):
        """
        关闭Redis客户端并断开连接池。

        应在FastAPI应用关闭阶段调用。
        """
        try:
            self._client.close()
            self._pool.disconnect()

        except RedisError as exc:
            self._raise_redis_error("关闭连接", exc)


redis_util = RedisUtil()
