import json
import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Never

from applications.hidata_backend.hidata_canvas_backend.src.config.settings import (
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
    Redis 操作异常。
    """


class RedisSerializationError(RedisUtilError):
    """
    Redis 序列化或反序列化异常。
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
    Canvas Backend Redis 基础工具。
    """

    _RELEASE_LOCK_SCRIPT = """
    if redis.call("GET", KEYS[1]) == ARGV[1] then
        return redis.call("DEL", KEYS[1])
    end

    return 0
    """

    def __init__(self) -> None:
        if _REDIS_IMPORT_ERROR is not None:
            environment = str(settings.APP_ENV or "production").strip().lower()
            if environment in {"production", "staging"}:
                raise RedisUtilError(
                    "生产/预发环境必须安装redis Python依赖，禁止无Redis启动"
                ) from _REDIS_IMPORT_ERROR

            self._key_prefix = (
                (settings.REDIS_KEY_PREFIX or "hidata_canvas_backend")
                .strip()
                .strip(":")
            )
            self._client = _UnavailableRedisClient(
                "Redis Python依赖未安装，当前开发环境已降级为无Redis启动"
            )
            self._pool = _UnavailableRedisPool()
            self._release_lock = _raise_unavailable_redis
            return

        host = (settings.REDIS_HOST or "127.0.0.1").strip()
        port = int(settings.REDIS_PORT or "6379")
        db = int(settings.REDIS_DB or "0")
        username = settings.REDIS_USERNAME or None
        password = settings.REDIS_PASSWORD or None
        max_connections = int(settings.REDIS_MAX_CONNECTIONS or "50")
        socket_connect_timeout = float(settings.REDIS_SOCKET_CONNECT_TIMEOUT or "3")
        socket_timeout = float(settings.REDIS_SOCKET_TIMEOUT or "3")
        health_check_interval = int(settings.REDIS_HEALTH_CHECK_INTERVAL or "30")

        key_prefix = (
            (settings.REDIS_KEY_PREFIX or "hidata_canvas_backend").strip().strip(":")
        )

        if not host:
            raise RuntimeError("REDIS_HOST 不能为空")

        if port < 1 or port > 65535:
            raise RuntimeError("REDIS_PORT 必须在1到65535之间")

        if db < 0:
            raise RuntimeError("REDIS_DB 不能小于0")

        if max_connections < 1:
            raise RuntimeError("REDIS_MAX_CONNECTIONS 必须大于0")

        if not key_prefix:
            raise RuntimeError("REDIS_KEY_PREFIX 不能为空")

        self._key_prefix = key_prefix

        self._pool = ConnectionPool(
            host=host,
            port=port,
            db=db,
            username=username,
            password=password,
            max_connections=max_connections,
            decode_responses=True,
            encoding="utf-8",
            socket_connect_timeout=socket_connect_timeout,
            socket_timeout=socket_timeout,
            socket_keepalive=True,
            health_check_interval=health_check_interval,
        )

        self._client = Redis(
            connection_pool=self._pool,
        )

        self._release_lock = self._client.register_script(self._RELEASE_LOCK_SCRIPT)

    @staticmethod
    def _raise_redis_error(
        operation: str,
        exc: RedisError,
    ) -> Never:
        raise RedisUtilError(f"Redis {operation}失败") from exc

    @staticmethod
    def _validate_ttl(
        ttl_seconds: int | None,
    ) -> None:
        if ttl_seconds is None:
            return

        if (
            isinstance(ttl_seconds, bool)
            or not isinstance(ttl_seconds, int)
            or ttl_seconds <= 0
        ):
            raise ValueError("ttl_seconds 必须是大于0的整数")

    @staticmethod
    def _json_default(
        value: Any,
    ) -> Any:
        if isinstance(value, (datetime, date)):
            return value.isoformat()

        if isinstance(value, Decimal):
            return str(value)

        if isinstance(value, Enum):
            return value.value

        model_dump = getattr(value, "model_dump", None)

        if callable(model_dump):
            return model_dump(mode="json")

        raise TypeError(f"不支持序列化的数据类型：{type(value).__name__}")

    def _build_key(
        self,
        key: str,
    ) -> str:
        if not isinstance(key, str):
            raise TypeError("Redis Key 必须是字符串")

        normalized_key = key.strip().strip(":")

        if not normalized_key:
            raise ValueError("Redis Key 不能为空")

        if len(normalized_key) > 512:
            raise ValueError("Redis Key 长度不能超过512")

        return f"{self._key_prefix}:{normalized_key}"

    @property
    def client(self) -> Redis:
        """
        获取底层 Redis 客户端。
        """
        return self._client

    def ping(self) -> bool:
        """
        检查 Redis 连接。
        """
        try:
            return bool(self._client.ping())

        except RedisError as exc:
            self._raise_redis_error(
                "连接检查",
                exc,
            )

    def get(
        self,
        key: str,
    ) -> str | None:
        """
        读取字符串缓存。
        """
        redis_key = self._build_key(key)

        try:
            return self._client.get(redis_key)

        except RedisError as exc:
            self._raise_redis_error(
                "读取",
                exc,
            )

    def set(
        self,
        key: str,
        value: str | int | float,
        ttl_seconds: int | None = None,
    ) -> bool:
        """
        写入字符串缓存。
        """
        self._validate_ttl(ttl_seconds)

        redis_key = self._build_key(key)

        try:
            return bool(
                self._client.set(
                    name=redis_key,
                    value=value,
                    ex=ttl_seconds,
                )
            )

        except RedisError as exc:
            self._raise_redis_error(
                "写入",
                exc,
            )

    def set_if_absent(
        self,
        key: str,
        value: str | int | float,
        ttl_seconds: int,
    ) -> bool:
        """
        Key 不存在时原子写入。
        """
        self._validate_ttl(ttl_seconds)

        redis_key = self._build_key(key)

        try:
            result = self._client.set(
                name=redis_key,
                value=value,
                ex=ttl_seconds,
                nx=True,
            )

            return bool(result)

        except RedisError as exc:
            self._raise_redis_error(
                "原子写入",
                exc,
            )

    def get_json(
        self,
        key: str,
    ) -> Any | None:
        """
        读取 JSON 缓存。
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
            raise RedisSerializationError("Redis JSON 数据反序列化失败") from exc

    def set_json(
        self,
        key: str,
        value: Any,
        ttl_seconds: int | None = None,
    ) -> bool:
        """
        写入 JSON 缓存。
        """
        try:
            serialized_value = json.dumps(
                value,
                ensure_ascii=False,
                separators=(",", ":"),
                default=self._json_default,
            )

        except (TypeError, ValueError) as exc:
            raise RedisSerializationError("Redis JSON 数据序列化失败") from exc

        return self.set(
            key=key,
            value=serialized_value,
            ttl_seconds=ttl_seconds,
        )

    def delete(
        self,
        *keys: str,
    ) -> int:
        """
        删除一个或多个缓存。
        """
        if not keys:
            return 0

        redis_keys = [self._build_key(key) for key in keys]

        try:
            return int(self._client.delete(*redis_keys))

        except RedisError as exc:
            self._raise_redis_error(
                "删除",
                exc,
            )

    def exists(
        self,
        key: str,
    ) -> bool:
        """
        判断 Key 是否存在。
        """
        redis_key = self._build_key(key)

        try:
            return bool(self._client.exists(redis_key))

        except RedisError as exc:
            self._raise_redis_error(
                "存在性检查",
                exc,
            )

    def expire(
        self,
        key: str,
        ttl_seconds: int,
    ) -> bool:
        """
        更新 Key 过期时间。
        """
        self._validate_ttl(ttl_seconds)

        redis_key = self._build_key(key)

        try:
            return bool(
                self._client.expire(
                    redis_key,
                    ttl_seconds,
                )
            )

        except RedisError as exc:
            self._raise_redis_error(
                "设置过期时间",
                exc,
            )

    def acquire_lock(
        self,
        key: str,
        ttl_seconds: int = 10,
    ) -> str | None:
        """
        获取带自动过期时间的分布式锁。
        """
        self._validate_ttl(ttl_seconds)

        lock_token = uuid.uuid4().hex
        lock_key = self._build_key(f"lock:{key}")

        try:
            acquired = self._client.set(
                name=lock_key,
                value=lock_token,
                ex=ttl_seconds,
                nx=True,
            )

            if not acquired:
                return None

            return lock_token

        except RedisError as exc:
            self._raise_redis_error(
                "获取分布式锁",
                exc,
            )

    def release_lock(
        self,
        key: str,
        token: str,
    ) -> bool:
        """
        仅由锁持有者释放分布式锁。
        """
        if not token:
            raise ValueError("锁 Token 不能为空")

        lock_key = self._build_key(f"lock:{key}")

        try:
            result = self._release_lock(
                keys=[lock_key],
                args=[token],
                client=self._client,
            )

            return int(result) == 1

        except RedisError as exc:
            self._raise_redis_error(
                "释放分布式锁",
                exc,
            )

    def delete_by_pattern(
        self,
        pattern: str,
        batch_size: int = 500,
    ) -> int:
        """
        使用 SCAN 删除匹配缓存，避免使用 KEYS 阻塞 Redis。
        """
        if (
            isinstance(batch_size, bool)
            or not isinstance(batch_size, int)
            or batch_size < 1
        ):
            raise ValueError("batch_size 必须是大于0的整数")

        redis_pattern = self._build_key(pattern)
        deleted_count = 0
        batch: list[str] = []

        try:
            for redis_key in self._client.scan_iter(
                match=redis_pattern,
                count=batch_size,
            ):
                batch.append(redis_key)

                if len(batch) >= batch_size:
                    deleted_count += int(self._client.delete(*batch))

                    batch.clear()

            if batch:
                deleted_count += int(self._client.delete(*batch))

            return deleted_count

        except RedisError as exc:
            self._raise_redis_error(
                "批量删除",
                exc,
            )

    def close(self) -> None:
        """
        关闭 Redis 客户端和连接池。
        """
        try:
            self._client.close()
            self._pool.disconnect()

        except RedisError as exc:
            self._raise_redis_error(
                "关闭连接",
                exc,
            )


redis_util = RedisUtil()
