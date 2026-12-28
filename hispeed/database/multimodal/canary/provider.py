"""Single-output v6 internal canary. Only submit() may start a paid job.

The caller authenticates the principal, enforces the internal slot and commits
the claim before network I/O. A submit exception means reconcile, never retry.
"""

import hashlib
import json
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from urllib.parse import urljoin, urlsplit

from django.db import transaction
from django.utils.timezone import now

from applications.hidata_backend.hidata_common_backend.src.config.aiend_client import (
    AiendClientError,
    aiend_client,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    open_inference_access as access,
    open_inference_registry as registry,
    open_media_connection_service as connections,
    open_platform_service as legacy,
)
from applications.hidata_backend.hidata_common_backend.src.service.storage_quota_service import (
    ensure_storage_available,
)
from applications.hidata_backend.hidata_common_backend.src.utils.oss_util import OssUtil
from applications.hidata_backend.shared.providers.open_media_protocol import PROVIDER, TERMINAL_FAILURE_CODE
from applications.hidata_backend.shared.providers.open_runtime_protocol import PROTOCOL, runtime_payload
from applications.shared.public_media import media_chunks, media_response

from ..gateway import worker
from ..gateway.metering import Item
from ..procurement.settlement import receipt_args

_MODELS = {"doubao-seedream-5-5": ("image", "generate"), "doubao-tts-2.0": ("audio", "tts")}
_LIMIT = 16 * 1024 * 1024
_JOB = re.compile(r"[A-Za-z0-9_-]{1,150}")


class TerminalFailure(Exception):
    """Only an authenticated, ID-checked upstream terminal failure permits release."""


def _require(valid):
    if not valid:
        raise ValueError("Canary publication, task or supplier evidence mismatch")


def _identity(user_id, prompt, params):
    return registry.fingerprint([user_id, prompt, params])


def _route(row):
    # Immutable connection ID and execution contract, never the credential or its digest.
    return registry.fingerprint(
        [
            str(row.id),
            row.base_url,
            row.upstream_model,
            row.task_type,
            row.protocol,
            row.lane_id,
            row.prompt_field,
            row.parameter_map,
            row.catalog["category"],
            row.catalog["kind"],
            # runtime_payload reads these mappings directly from the catalog.
            row.catalog["prompt_field"],
            row.catalog["parameter_map"],
            row.catalog["file_inputs"],
        ]
    )


@dataclass(frozen=True)
class Quote:
    model: str
    model_id: int
    publication_id: int
    family: str
    operation: str
    version: int
    connection_id: str
    upstream_model: str
    quoted_points: int
    cost_bound_cny: Decimal
    multiplier: Decimal
    point_value_cny: Decimal
    expires_at: datetime
    params: dict = field(repr=False)
    release: dict = field(repr=False)
    pricing_snapshot: dict = field(repr=False)
    request_digest: str = field(repr=False)
    route_digest: str = field(repr=False)

    def snapshot(self):
        return dict(
            model=self.model,
            model_id=self.model_id,
            publication_id=self.publication_id,
            version=self.version,
            connection_id=self.connection_id,
            upstream_model=self.upstream_model,
            quoted_points=self.quoted_points,
            cost_bound_cny=str(self.cost_bound_cny),
            multiplier=str(self.multiplier),
            point_value_cny=str(self.point_value_cny),
            expires_at=self.expires_at.isoformat(),
            request_digest=self.request_digest,
            route_digest=self.route_digest,
            release=self.release,
        )


def quote(caller, body):
    """Run the original scope, voice, media, publication and real-time quote checks."""
    _require(caller.key_id and body.model in _MODELS and not body.input_files)
    family, operation = _MODELS[body.model]
    caller = access.bind(caller)
    access.require_write(caller)
    ensure_storage_available(caller.user_id, _LIMIT)
    # Same pinning as the original endpoint. No wallet lock or task creation.
    with transaction.atomic():
        pub, request, ticket, prepared = legacy._prepare(caller, body, lock=True)
        runtime = pub._pinned_runtime
        model, params, inputs, pricing = prepared.values
        release = registry.manifest(pub, legacy._model_info(pub, runtime=runtime))
        _require(
            runtime
            and runtime.enabled
            and runtime.protocol == PROTOCOL
            and not inputs
            and pub.public_id == body.model
            and pub.active_version == 6
            and pub.model_id == model.pk
            and pub.open_media_connection_id == runtime.id
            and str(runtime.id) == release["connection"]
            and model.provider.code == release["provider_code"] == PROVIDER
            and runtime.catalog["kind"] == runtime.catalog["category"] == family
            and runtime.task_type == request.task_type == "text_to_" + family
            and request.prompt == body.prompt
            and ticket.expires_at > now()
        )
        if family == "image":
            _require(
                type(params.get("count", 1)) is int
                and params.get("count", 1) == 1
                and params.get("mode", "text-to-image") == "text-to-image"
            )
        else:
            _require(isinstance(params.get("voice"), str) and params["voice"].strip())
        price = pricing.pricing_snapshot
        bound = pricing.provider_cost_cny
        factor = Decimal(str(price["commercial"]["sale"]["multiplier"]))
        unit = Decimal(str(price["policy"]["point_value_cny"]))
        _require(
            price["commercial"]["require_cost_receipt"] is True
            and price["commercial"]["source"] == "hispeed_cost_multiplier"
            and price["model_pricing"]["currency"] == "CNY"
            and price["model_pricing"]["quote_rule"]["strategy"] == "provider_quote"
            and isinstance(bound, Decimal)
            and bound.is_finite()
            and bound > 0
            and factor.is_finite()
            and factor > 0
            and unit.is_finite()
            and unit > 0
            and ticket.quoted_point == pricing.point
            and ticket.quoted_point > 0
        )
        return Quote(
            body.model,
            model.pk,
            pub.pk,
            family,
            operation,
            6,
            str(runtime.id),
            runtime.upstream_model,
            ticket.quoted_point,
            bound,
            factor,
            unit,
            ticket.expires_at,
            params,
            release,
            price,
            _identity(caller.user_id, request.prompt, params),
            _route(runtime),
        )


def _matches(task, q):
    _require(
        _MODELS.get(q.model) == (q.family, q.operation)
        and q.version == 6
        and task.model_id == q.model_id
        and task.task_type == "text_to_" + q.family
        and not task.input_files
        and task.quoted_point == q.quoted_points
        and q.request_digest == _identity(task.user_id, task.prompt, task.params)
        and q.release["public_id"] == q.model
        and q.release["version"] == q.version
        and q.release["connection"] == q.connection_id
        and q.release["provider_code"] == PROVIDER
    )


def restore(task):
    """Recover using the persisted pricing snapshot. Never quote a second time."""
    price = task.pricing_snapshot
    s = price["hs_mm"]["supplier"]
    family, operation = _MODELS[s["model"]]
    q = Quote(
        s["model"],
        s["model_id"],
        s["publication_id"],
        family,
        operation,
        s["version"],
        s["connection_id"],
        s["upstream_model"],
        s["quoted_points"],
        Decimal(s["cost_bound_cny"]),
        Decimal(s["multiplier"]),
        Decimal(s["point_value_cny"]),
        datetime.fromisoformat(s["expires_at"]),
        task.params,
        s["release"],
        price,
        s["request_digest"],
        s["route_digest"],
    )
    _matches(task, q)
    return q


def _call(task, q, upstream_id):
    _matches(task, q)
    _require(transaction.get_autocommit() and task.status == "processing")
    conn = connections.get(q.connection_id)
    _require(
        conn.enabled
        and conn.protocol == PROTOCOL
        and conn.upstream_model == q.upstream_model
        and _route(conn) == q.route_digest
    )
    submit_job = upstream_id is None
    if submit_job:
        _require(not task.provider_task_id and q.expires_at > now())
    else:
        _require(_JOB.fullmatch(upstream_id) and task.provider_task_id == upstream_id)
    payload = (
        runtime_payload(conn.catalog, conn.upstream_model, task.prompt, task.params, [], task.task_id)
        if submit_job
        else {}
    )
    return aiend_client.open_media(
        "job",
        {
            "connection": connections.snapshot(conn),
            "action": "submit" if submit_job else "poll",
            "provider_task_id": upstream_id or "",
            "provider_state": {},
            "client_request_id": task.task_id,
            "payload": payload,
        },
    )


def submit(task, quote):
    """Caller must own a fresh submit lease. No transport retry or fallback."""
    response = _call(task, quote, None)
    uid = response.get("provider_task_id")
    _require(
        response.get("state") == "submitted"
        and isinstance(uid, str)
        and _JOB.fullmatch(uid)
        and not response.get("provider_state")
    )
    return uid


@dataclass(frozen=True)
class Result:
    task_id: int
    upstream_id: str
    family: str
    amount_cny: Decimal
    url: str = field(repr=False)


def poll(task, quote, upstream_id):
    """Read the existing supplier job, including when resuming a store lease."""
    _require(isinstance(upstream_id, str) and _JOB.fullmatch(upstream_id))
    try:
        response = _call(task, quote, upstream_id)
    except AiendClientError as exc:
        if (
            exc.status_code == 422
            and exc.error_code == TERMINAL_FAILURE_CODE
            and not exc.submission_uncertain
            and exc.terminal_task_id in (None, upstream_id)
        ):
            raise TerminalFailure("Confirmed failed media job") from None
        raise
    _require(response.get("provider_task_id") == upstream_id)
    if response.get("state") == "processing":
        return None
    _require(response.get("state") == "completed")
    result = response["result"]
    usage = result["usage"]
    outputs = result[quote.family + "s"]
    _require(
        result["provider_task_id"] == upstream_id
        and result["provider_name"] == PROVIDER
        and result["model"] == quote.upstream_model
        and result["provider_metadata"]["category"] == quote.family
        and usage.get("output_count") == 1
        and usage.get("generation_calls") == 1
        and isinstance(outputs, list)
        and len(outputs) == 1
        and isinstance(usage["provider_cost_cny"], str)
    )
    amount = Decimal(usage["provider_cost_cny"])
    receipt_args(reference=upstream_id, amount_cny=amount, source="settled")
    url = outputs[0]["url"]
    parsed = urlsplit(url)
    _require(parsed.scheme == "https" and parsed.hostname and not parsed.username and not parsed.password)
    return Result(task.pk, upstream_id, quote.family, amount, url)


def _download(url, stream):
    deadline = time.monotonic() + 60
    for _ in range(OssUtil.MAX_REMOTE_REDIRECTS + 1):
        with media_response("GET", url, deadline=deadline, connect_timeout=8, read_timeout=20) as response:
            if response.status in OssUtil.REMOTE_REDIRECT_STATUS_CODES:
                _require(response.headers.get("Location"))
                url = urljoin(url, response.headers["Location"])
                continue
            _require(response.status == 200 and int(response.headers.get("Content-Length", 1)) <= _LIMIT)
            digest = hashlib.sha256()
            for chunk in media_chunks(response, OssUtil.REMOTE_DOWNLOAD_CHUNK_SIZE):
                _require(time.monotonic() < deadline and stream.tell() + len(chunk) <= _LIMIT)
                stream.write(chunk)
                digest.update(chunk)
            _require(stream.tell() > 0)
            return stream.tell(), digest.digest()
    raise ValueError("Too many media redirects")


def _inspect(stream, family):
    stream.seek(0)
    if family == "image":
        from PIL import Image

        with Image.open(stream, formats=("JPEG", "PNG", "WEBP")) as image:
            width, height = image.size
            _require(0 < width * height <= 20_000_000 and not getattr(image, "is_animated", False))
            image.load()
            return Image.MIME[image.format], Item("out", "result", family, width_px=width, height_px=height)
    _require(family == "audio")
    # Limit the demuxer and protocols. Derive duration from decoded MP3 samples.
    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-f",
            "mp3",
            "-show_entries",
            "stream=codec_name,sample_rate:frame=nb_samples",
            "-of",
            "json",
            stream.name,
        ],
        capture_output=True,
        timeout=15,
        check=True,
    )
    body = json.loads(probe.stdout)
    (track,) = body["streams"]
    rate = int(track["sample_rate"])
    samples = sum(int(frame["nb_samples"]) for frame in body["frames"])
    _require(not probe.stderr and track["codec_name"] == "mp3" and rate > 0 and samples > 0)
    return "audio/mpeg", Item(
        "out", "result", "audio", duration_ms=(1000 * samples + rate - 1) // rate, sample_rate_hz=rate
    )


def _store(stream, key, size, mime, checksum):
    import alibabacloud_oss_v2 as oss
    from applications.hidata_backend.hidata_common_backend.src.config.oss_client import oss_client
    from applications.hidata_backend.hidata_common_backend.src.config.settings import settings

    bucket = settings.ALIYUN_OSS_BUCKET
    stream.seek(0)
    OssUtil._validate_object_key(key)
    oss_client.put_object(
        oss.models.PutObjectRequest(
            bucket=bucket,
            key=key,
            body=stream,
            content_length=size,
            content_type=mime,
            acl="private",
            forbid_overwrite=True,
        )
    )
    head = oss_client.head_object(oss.models.HeadObjectRequest(bucket=bucket, key=key))
    _require(int(head.content_length) == size and head.etag)
    response = oss_client.get_object(oss.models.GetObjectRequest(bucket=bucket, key=key, if_match=head.etag))
    try:
        digest = hashlib.sha256()
        count = 0
        for chunk in response.body.iter_bytes():
            count += len(chunk)
            _require(count <= size)
            digest.update(chunk)
        _require(count == size and digest.digest() == checksum)
    finally:
        response.body.close()


def stage(store_claim, result):
    """Stage and verify a private object. The caller publishes it in worker.deliver()."""
    _require(
        transaction.get_autocommit()
        and store_claim.work == "store"
        and result.task_id == store_claim.task_id
        and store_claim.upstream_id == result.upstream_id
    )
    kwargs = receipt_args(reference=result.upstream_id, amount_cny=result.amount_cny, source="settled")
    with tempfile.NamedTemporaryFile() as stream:
        size, checksum = _download(result.url, stream)
        mime, measurement = _inspect(stream, result.family)
        obj = worker.prepare_output(store_claim, role="result", mime=mime, size=size)
        _store(stream, obj.object_key, size, mime, checksum)
    return obj, (Item("in", "prompt", "text"), measurement), kwargs
