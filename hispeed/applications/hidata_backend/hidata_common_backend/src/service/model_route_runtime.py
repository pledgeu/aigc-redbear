"""Shared routing state; no process-local counters or provider credentials."""

import hashlib

from loguru import logger

from applications.hidata_backend.hidata_common_backend.src.utils.redis_util import (
    RedisUtilError,
    redis_util,
)


from ..utils.inference_metrics import emit


def cooldown_key(family, mode, provider):
    return f"model-routing:cooldown:{family}:{mode}:{provider}"


def cooldown_remaining(family, mode, provider):
    try:
        remaining = max(0, redis_util.ttl(cooldown_key(family, mode, provider)))
    except RedisUtilError:
        emit("cooldown", "route", "unavailable")
        return None
    emit("cooldown", "route", "blocked" if remaining else "available")
    return remaining


def order_candidates(family, mode, candidates, *, rotate=False, ignore_cooldown=False):
    """Filter cooling routes, then atomically rotate the eligible pool across workers.

    A Redis outage degrades to the supplied priority order, never a private counter.
    Include the pool in the cursor key so filtering cannot starve a healthy route.
    """
    remaining = [0 if ignore_cooldown else cooldown_remaining(family, mode, row.provider.code) for row in candidates]
    if any(value is None for value in remaining):
        logger.warning("Model routing state unavailable; using priority order for {}", family)
        return candidates
    healthy = [row for row, ttl in zip(candidates, remaining) if not ttl]
    if not rotate or len(healthy) < 2:
        return healthy
    fingerprint = hashlib.sha256(
        ",".join(row.provider.code for row in healthy).encode()
    ).hexdigest()[:16]
    try:
        position = redis_util.increment(
            f"model-routing:cursor:{family}:{mode}:{fingerprint}", ttl_seconds=86400
        ) - 1
    except RedisUtilError:
        logger.warning("Model routing cursor unavailable; using priority order for {}", family)
        return healthy
    offset = position % len(healthy)
    return healthy[offset:] + healthy[:offset]


def record_route_failure(model_code, provider_code, error):
    """Resolve the live policy only for failures that can affect channel health."""
    from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import (
        model_family, read_provider_policy,
    )

    if not is_channel_failure(error):
        return
    family, mode = model_family(model_code)
    policy = read_provider_policy(family) if family else None
    if not policy or not policy.cooldown_seconds:
        return
    cool_route(family, mode, provider_code, error, policy.cooldown_seconds)


def is_channel_failure(error):
    from applications.hidata_backend.hidata_common_backend.src.service.provider_failover_policy import is_terminal_provider_failure
    if is_terminal_provider_failure(error):
        return False
    code = str(getattr(error, "error_code", "")).upper()
    return getattr(error, "status_code", 0) in {401, 402, 403, 404, 429, 500, 502, 503, 504} and not any(
        marker in code for marker in ("CONTENT", "POLICY", "COPYRIGHT", "INPUT_")
    )


def cool_route(family, mode, provider_code, error, seconds):
    """Transport-independent hook shared with the production lease worker."""
    if not seconds or not is_channel_failure(error):
        return
    try:
        # Do not let concurrent failures extend the cooldown indefinitely.
        redis_util.set_if_absent(
            cooldown_key(family, mode, provider_code), "1", seconds
        )
    except RedisUtilError:
        logger.warning("Model routing cooldown unavailable for {} / {}", family, provider_code)
