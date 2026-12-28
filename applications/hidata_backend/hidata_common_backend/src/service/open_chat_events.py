"""Bounded transient deltas. Final output and financial state stay in the task ledger."""
import json

from ..utils.redis_util import redis_util

TTL = 3600
MAX_EVENTS = 20000
MAX_BYTES = 4 * 1024 * 1024


def key(task_id):
    return redis_util.namespaced_key('open-chat-events:' + str(task_id))


def publish(task_id, payload, *, total_bytes, event_count):
    data = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
    total_bytes += len(data.encode())
    event_count += 1
    if total_bytes > MAX_BYTES or event_count > MAX_EVENTS:
        raise ValueError('Chat output exceeds the supported response limit')
    client = redis_util.client
    with client.pipeline() as pipe:
        pipe.rpush(key(task_id), data)
        pipe.expire(key(task_id), TTL)
        pipe.execute()
    return total_bytes, event_count


def read(task_id, offset):
    return [json.loads(value) for value in redis_util.client.lrange(key(task_id), offset, offset + 99)]
