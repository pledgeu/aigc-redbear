"""Optional Redis load shedding before parsing and after bearer authentication."""
from dataclasses import replace
from functools import lru_cache
from hashlib import sha256
from ipaddress import ip_address, ip_network
import os

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from ..utils.exception import BusinessException
from ..utils.redis_util import redis_util, RedisError, RedisUtilError

# One Redis hash per peer or credential family. Integer units (60,000 per
# request) preserve fractional refill across calls. TIME uses one shared clock.
BUCKET = """
local time = redis.call('TIME')
local now = tonumber(time[1]) * 1000 + math.floor(tonumber(time[2]) / 1000)
local rpm = tonumber(ARGV[1])
local capacity = tonumber(ARGV[2]) * 60000
local old = redis.call('HMGET', KEYS[1], 'balance', 'at')
local at = tonumber(old[2]) or now
local elapsed = math.min(math.max(0, now-at), math.ceil(capacity/rpm))
local balance = math.min(capacity, (tonumber(old[1]) or capacity) + elapsed * rpm)
local wait = 0
if balance >= 60000 then
    balance = balance - 60000
else
    wait = math.ceil((60000 - balance) / (rpm * 1000))
end
redis.call('HSET', KEYS[1], 'balance', balance, 'at', math.max(now, at))
redis.call('PEXPIRE', KEYS[1], math.ceil(capacity / rpm) + 1000)
return wait
"""


class Bucket(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    rpm: int = Field(strict=True, ge=1, le=10_000_000)
    burst: int = Field(strict=True, ge=1, le=100_000)


class Limits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    peer: Bucket | None = None
    account: Bucket | None = None
    family: Bucket | None = None


@lru_cache(maxsize=4)
def _parse(raw):
    return Limits.model_validate_json(raw)


def _config(request):
    try:
        return _parse(os.getenv("HISPEED_EDGE_LIMITS", "{}"))
    except ValidationError:
        request.state.quota_unavailable = True
        return Limits()


def _consume(request, bucket, dimension, identity):
    digest = sha256(str(identity).encode()).hexdigest()
    try:
        key = redis_util.namespaced_key(f"inference-edge:v1:{dimension}:{digest}")
        delay = redis_util.client.eval(BUCKET, 1, key, bucket.rpm, bucket.burst)
        if type(delay) is not int or delay < 0:
            raise RedisUtilError("Invalid quota response")
    except (RedisError, RedisUtilError, OSError):
        # A read must still pass normal authorization. A new payment must fail
        # inside native.create, after resolving any existing idempotency link.
        request.state.quota_unavailable = True
        return
    if delay:
        error = BusinessException("请求过于频繁", 429)
        error.retry_after = delay
        raise error


async def check_peer(request):
    bucket = _config(request).peer
    if not bucket:
        return
    # Only the ASGI peer. Forwarding headers belong at a trusted proxy boundary.
    host = request.client.host if request.client else ""
    try:
        address = ip_address(host)
        if address.version == 6:
            host = str(address.ipv4_mapped or ip_network(f"{address}/64", strict=False))
        else:
            host = str(address)
    except ValueError:
        host = "unknown"
    await run_in_threadpool(_consume, request, bucket, "peer", host)


def check_identity(request, caller):
    limits = _config(request)
    if limits.account:
        _consume(request, limits.account, "account", caller.user_id)
    if limits.family and caller.key_id:
        _consume(request, limits.family, "family", caller.family_id or caller.key_id)
    if getattr(request.state, "quota_unavailable", False):
        return replace(caller, quota_unavailable=True)
    return caller
