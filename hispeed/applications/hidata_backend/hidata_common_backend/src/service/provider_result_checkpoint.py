"""Keep large paid results durable without moving image bodies through SQL.

The private, immutable OSS object is retained for as long as its database
checkpoint. Failure to stage it falls back to the original inline checkpoint.
"""
import copy
import hashlib
import json
import logging
import re
from threading import BoundedSemaphore

logger = logging.getLogger(__name__)
MARKER = '_hidata_result_blob'
INLINE_LIMIT = 512 * 1024
MAX_BLOB_BYTES = 100 * 1024 * 1024
_STAGE_SLOTS = BoundedSemaphore(2)


def _put_blob(key, raw):
    import alibabacloud_oss_v2 as oss
    from applications.hidata_backend.hidata_common_backend.src.config.oss_client import oss_client
    from applications.hidata_backend.hidata_common_backend.src.config.settings import settings
    oss_client.put_object(oss.models.PutObjectRequest(
        bucket=settings.ALIYUN_OSS_BUCKET, key=key, body=raw,
        content_type='application/json', acl='private', forbid_overwrite=True,
    ))


def _get_blob(key, size):
    import alibabacloud_oss_v2 as oss
    from applications.hidata_backend.hidata_common_backend.src.config.oss_client import oss_client
    from applications.hidata_backend.hidata_common_backend.src.config.settings import settings
    response = oss_client.get_object(oss.models.GetObjectRequest(
        bucket=settings.ALIYUN_OSS_BUCKET, key=key,
    ))
    try:
        raw = bytearray()
        for chunk in response.body.iter_bytes():
            if len(chunk) > size - len(raw):
                raise ValueError('Provider result checkpoint exceeds recorded size')
            raw.extend(chunk)
        return bytes(raw)
    finally:
        response.body.close()


def _encoded_result(result):
    encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    data = bytearray()
    for part in encoder.iterencode(result):
        if len(part) > MAX_BLOB_BYTES - len(data):
            return None
        chunk = part.encode("utf-8")
        if len(chunk) > MAX_BLOB_BYTES - len(data):
            return None
        data.extend(chunk)
    return bytes(data)


def compact_provider_result(result, *, user_id, task_id):
    """Bound concurrent staging in the existing worker. Never lose a paid receipt."""
    if not isinstance(result, dict) or MARKER in result:
        return result
    total = 0
    for kind in ("images", "videos", "audios"):
        outputs = result.get(kind)
        if isinstance(outputs, list):
            for item in outputs:
                if isinstance(item, dict):
                    body = item.get("b64_json") or item.get("base64")
                    if isinstance(body, str):
                        total += len(body)
    if not INLINE_LIMIT < total <= MAX_BLOB_BYTES or not _STAGE_SLOTS.acquire(blocking=False):
        return result
    try:
        raw = _encoded_result(result)
        if raw is None:
            return result
        digest = hashlib.sha256(raw).hexdigest()
        key = f"hidata_ai/provider-checkpoints/{int(user_id)}/{int(task_id)}/{digest}.json"
        marker = {"key": key, "sha256": digest, "bytes": len(raw)}
        from . import local_result_checkpoint
        if local_result_checkpoint.enabled():
            local_result_checkpoint.put(key, raw)
            marker["store"] = "local"
        else:
            _put_blob(key, raw)
    except Exception as exc:
        logger.warning("Provider checkpoint storage unavailable task=%s error_type=%s", task_id, type(exc).__name__)
        return result
    finally:
        _STAGE_SLOTS.release()
    metadata = {key: copy.deepcopy(result[key]) for key in (
        'provider_name', 'model', 'created', 'provider_task_id', 'provider_request_id', 'usage', 'provider_metadata'
    ) if key in result and len(json.dumps(result[key])) < 16384}
    return {**metadata, MARKER: marker}


def restore_provider_result(result, *, user_id, task_id):
    if not isinstance(result, dict) or MARKER not in result:
        return copy.deepcopy(result)
    blob = result[MARKER]
    if not isinstance(blob, dict):
        raise ValueError("Invalid provider result checkpoint")
    digest = str(blob.get('sha256') or '')
    size = blob.get('bytes')
    expected = f'hidata_ai/provider-checkpoints/{int(user_id)}/{int(task_id)}/{digest}.json'
    if (not re.fullmatch(r'[0-9a-f]{64}', digest) or blob.get('key') != expected
            or type(size) is not int or not 0 < size <= MAX_BLOB_BYTES):
        raise ValueError('Invalid provider result checkpoint')
    if blob.get("store") == "local":
        from . import local_result_checkpoint
        raw = local_result_checkpoint.get(expected, size)
    elif blob.get("store", "oss") == "oss":
        raw = _get_blob(expected, size)
    else:
        raise ValueError("Unsupported result checkpoint storage")
    if len(raw) != size or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError('Provider result checkpoint integrity mismatch')
    restored = json.loads(raw)
    if not isinstance(restored, dict) or MARKER in restored:
        raise ValueError('Invalid provider result checkpoint content')
    return restored
