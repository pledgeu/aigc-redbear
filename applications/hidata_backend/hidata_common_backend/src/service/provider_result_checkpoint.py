"""Keep large paid results durable without moving image bodies through SQL.

The private, immutable OSS object is retained for as long as its database
checkpoint. Failure to stage it falls back to the original inline checkpoint.
"""
import copy
import hashlib
import json
import logging
import re

logger = logging.getLogger(__name__)
MARKER = '_hidata_result_blob'
INLINE_LIMIT = 512 * 1024
MAX_BLOB_BYTES = 100 * 1024 * 1024


def _put_blob(key, raw):
    import alibabacloud_oss_v2 as oss
    from applications.hidata_backend.hidata_common_backend.src.config.oss_client import oss_client
    from applications.hidata_backend.hidata_common_backend.src.config.settings import settings
    oss_client.put_object(oss.models.PutObjectRequest(
        bucket=settings.ALIYUN_OSS_BUCKET, key=key, body=raw,
        content_type='application/json', acl='private',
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
            raw.extend(chunk)
            if len(raw) > size:
                raise ValueError('Provider result checkpoint exceeds recorded size')
        return bytes(raw)
    finally:
        response.body.close()


def compact_provider_result(result, *, user_id, task_id):
    if not isinstance(result, dict) or MARKER in result:
        return result
    images = result.get('images') or result.get('videos') or []
    if not any(isinstance(image, dict) and len(str(image.get('b64_json') or image.get('base64') or '')) > INLINE_LIMIT for image in images):
        return result
    raw = json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
    if len(raw) > MAX_BLOB_BYTES:
        return result
    digest = hashlib.sha256(raw).hexdigest()
    key = f'hidata_ai/provider-checkpoints/{int(user_id)}/{int(task_id)}/{digest}.json'
    try:
        _put_blob(key, raw)
    except Exception as exc:
        # Keep the original result: storage failure must never cause another
        # paid submission or discard an image that can still be saved in SQL.
        logger.warning('Provider checkpoint storage unavailable task=%s error_type=%s', task_id, type(exc).__name__)
        return result
    metadata = {key: copy.deepcopy(result[key]) for key in (
        'provider_name', 'model', 'created', 'provider_task_id', 'provider_request_id', 'usage', 'provider_metadata'
    ) if key in result and len(json.dumps(result[key])) < 16384}
    return {**metadata, MARKER: {'key': key, 'sha256': digest, 'bytes': len(raw)}}


def restore_provider_result(result, *, user_id, task_id):
    if not isinstance(result, dict) or MARKER not in result:
        return copy.deepcopy(result)
    blob = result[MARKER]
    digest = str(blob.get('sha256') or '')
    size = blob.get('bytes')
    expected = f'hidata_ai/provider-checkpoints/{int(user_id)}/{int(task_id)}/{digest}.json'
    if (not re.fullmatch(r'[0-9a-f]{64}', digest) or blob.get('key') != expected
            or not isinstance(size, int) or not 0 < size <= MAX_BLOB_BYTES):
        raise ValueError('Invalid provider result checkpoint')
    raw = _get_blob(expected, size)
    if len(raw) != size or hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError('Provider result checkpoint integrity mismatch')
    restored = json.loads(raw)
    if not isinstance(restored, dict) or MARKER in restored:
        raise ValueError('Invalid provider result checkpoint content')
    return restored
