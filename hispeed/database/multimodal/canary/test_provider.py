"""Offline API and AIEND contract checks. SQLite and synthetic suppliers only."""

import io
import json
import subprocess
import tempfile
from contextlib import contextmanager
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import uuid4

import alibabacloud_oss_v2 as oss
import pytest
import requests
from PIL import Image

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import (
    environment as environment,
    make_app,
)
from applications.hidata_backend.hidata_common_backend.tests.test_open_media_connections import chain as chain
from applications.hidata_backend.hidata_common_backend.tests.test_hispeed_supplier_runtime import (
    supplier_runtime as supplier_runtime,
    import_supplier,
)
from applications.hidata_backend.hidata_common_backend.src.config.oss_client import oss_client
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
    OpenModelPublication,
)
from applications.hidata_backend.hidata_common_backend.src.schema.open_platform_schema import (
    GenerationRequest,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    open_publication_version_service as revisions,
)

from database.multimodal.canary import provider

IMAGE = "doubao-seedream-5-5"
AUDIO = "doubao-tts-2.0"


@pytest.fixture
def selected(supplier_runtime, monkeypatch):  # noqa: F811 - pytest fixture dependency
    env, manager, calls, state = supplier_runtime
    state["cards"][0]["name"] = IMAGE
    # The supplier fixture constructs its fake job ID from the model name.
    # Real upstream job identifiers cannot contain a dot.
    state["cards"][2]["name"] = AUDIO.replace(".", "-")
    import_supplier(manager)
    for public in (IMAGE, AUDIO):
        row = OpenModelPublication.objects.get(public_id=public.replace(".", "-"))
        row.public_id = public
        row.active_version = 6
        row.save(update_fields=["public_id", "active_version"])
        revisions.record_initial(row)
    _, key = make_app(env, "canary")
    caller = provider.legacy.authenticate(key["secret"])
    monkeypatch.setattr(provider, "ensure_storage_available", lambda *_: None)
    calls.clear()

    def start(name):
        body = GenerationRequest(
            model=name, prompt="hello", parameters={"voice": "default"} if name == AUDIO else {"count": 1}
        )
        q = provider.quote(caller, body)
        task = SimpleNamespace(
            pk=91,
            user_id=caller.user_id,
            task_id="GT" + uuid4().hex.upper(),
            task_type="text_to_" + q.family,
            prompt=body.prompt,
            params=q.params,
            input_files=[],
            model_id=q.model_id,
            quoted_point=q.quoted_points,
            status="processing",
            provider_task_id=None,
            pricing_snapshot={"hs_mm": {"supplier": json.loads(json.dumps(q.snapshot()))}},
        )
        return q, task

    return start, calls, state


def _content(name):
    if name == IMAGE:
        dest = io.BytesIO()
        Image.new("RGB", (32, 16)).save(dest, format="JPEG")
        return dest.getvalue()
    return subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=24000:duration=1",
            "-f",
            "mp3",
            "pipe:1",
        ]
    )


@pytest.mark.parametrize("name", [IMAGE, AUDIO])
def test_real_quote_and_one_invoke_with_read_only_recovery(selected, monkeypatch, name):
    start, calls, state = selected
    q, task = start(name)
    assert q.version == 6 and q.cost_bound_cny == Decimal("0.03") and q.quoted_points == 5
    assert q.point_value_cny == Decimal("0.01") and q.multiplier == Decimal("1.5")
    assert not any(x in json.dumps(q.snapshot()) for x in ("secret", "encrypted_key", "https://", "hello"))
    uid = provider.submit(task, provider.restore(task))
    assert uid == "paid-" + q.upstream_model
    task.provider_task_id = uid
    with pytest.raises(ValueError):
        provider.submit(task, q)
    with pytest.raises(ValueError):
        provider.poll(task, q, "unrelated")
    state["receipt"] = False
    with pytest.raises(provider.AiendClientError):
        provider.poll(task, q, uid)
    state["receipt"] = True
    response = provider.poll(task, q, uid)
    assert response == provider.poll(task, provider.restore(task), uid)
    (body,) = [json.loads(body) for method, path, body in calls if path == "/api/v1/model-runtime/invoke"]
    assert body["client_request_id"] == task.task_id
    assert body["operation"] == ("speech" if name == AUDIO else "generate")
    assert response.amount_cny == Decimal("0.01234")
    assert "outputs.example.test" not in repr(response)
    content = _content(name)
    storage = {}

    @contextmanager
    def cdn(method, url, **kwargs):
        assert method == "GET" and url == response.url
        yield SimpleNamespace(
            status=200,
            headers={"Content-Length": str(len(content))},
            stream=lambda *_args, **_kw: iter([content]),
        )

    monkeypatch.setattr(provider, "media_response", cdn)
    claim = SimpleNamespace(task_id=task.pk, upstream_id=uid, work="store")
    role = "result"
    mime, suffix = ("image/jpeg", "jpeg") if name == IMAGE else ("audio/mpeg", "mp3")
    key = f"hidata_ai/users/{task.user_id}/{q.family}s/" + uuid4().hex + "." + suffix

    def prepare(claim_, **kw):
        assert claim_ == claim and kw == dict(mime=mime, size=len(content), role=role)
        return SimpleNamespace(object_key=key, file_id=101, role=role)

    monkeypatch.setattr(provider.worker, "prepare_output", prepare)

    def put(request):
        assert request.acl == "private" and request.forbid_overwrite and request.content_type == mime
        storage[request.key] = request.body.read()

    monkeypatch.setattr(oss_client, "put_object", put)
    monkeypatch.setattr(
        oss_client,
        "head_object",
        lambda request: SimpleNamespace(content_length=len(storage[request.key]), etag="e"),
    )

    def get(request):
        assert request.if_match == "e"
        return SimpleNamespace(
            body=SimpleNamespace(iter_bytes=lambda: iter([storage[request.key]]), close=lambda: None)
        )

    monkeypatch.setattr(oss_client, "get_object", get)
    obj, (prompt, output), kwargs = provider.stage(claim, response)
    assert obj.object_key == key and storage[key] == content
    assert prompt.modality == "text" and output.modality == q.family
    if name == IMAGE:
        assert (output.width_px, output.height_px) == (32, 16)
    else:
        assert output.sample_rate_hz == 24000 and 1000 <= output.duration_ms <= 1100
    assert kwargs["counters"] == {"supplier.units": 12340}
    assert kwargs["receipt"].amount == Decimal("0.01234") and kwargs["receipt"].reference == uid


def test_only_confirmed_failure_may_release(selected):
    start, calls, state = selected
    q, task = start(IMAGE)
    uid = provider.submit(task, q)
    task.provider_task_id = uid
    state["query_body"] = {"id": uid, "is_final": False}
    assert provider.poll(task, q, uid) is None
    for body in (
        {"id": "other", "status": "failed", "is_final": True},
        {"id": uid, "status": "failed", "is_final": True, "failure_definitive": False},
        {"id": uid, "status": "completed", "is_final": True, "cdn_pending": True},
    ):
        state["query_body"] = body
        with pytest.raises(provider.AiendClientError):
            provider.poll(task, q, uid)
    del state["query_body"]
    state["failed"] = True
    with pytest.raises(provider.TerminalFailure):
        provider.poll(task, q, uid)
    assert len([p for _, p, _ in calls if p.endswith("/invoke")]) == 1


def test_immutable_quote_and_no_resubmit_on_unknown(selected):
    start, calls, state = selected
    q, task = start(IMAGE)
    with pytest.raises(ValueError):
        provider.submit(task, replace(q, expires_at=q.expires_at - timedelta(days=2)))
    task.prompt = "changed"
    with pytest.raises(ValueError):
        provider.restore(task)
    task.prompt = "hello"
    with pytest.raises(ValueError):
        provider.submit(task, replace(q, route_digest="0" * 64))
    conn = provider.connections.get(q.connection_id)
    conn.catalog["prompt_field"] = "another_field"
    assert q.route_digest != provider._route(conn)
    state["unknown"] = True
    with pytest.raises(provider.AiendClientError):
        provider.submit(task, q)
    assert len([p for _, p, _ in calls if p.endswith("/invoke")]) == 1


@pytest.mark.parametrize("corrupted", [False, True])
def test_signed_prefixed_oss_round_trip_offline(monkeypatch, corrupted):
    """Exercise the project's prefix adapter, real SDK signing and streaming path."""
    from applications.hidata_backend.hidata_common_backend.src.config import oss_client as storage
    from applications.hidata_backend.hidata_common_backend.src.config import settings as settings_module

    key = f"hidata_ai/users/42/images/{uuid4().hex}.jpeg"
    content = _content(IMAGE)
    methods = []

    def send(_session, request, **_kwargs):
        assert urlsplit(request.url).path == "/canary/offline/" + key
        assert request.headers["Authorization"].startswith("OSS4-HMAC-SHA256 ")
        methods.append(request.method)
        if request.method == "PUT":
            assert request.headers["x-oss-object-acl"] == "private"
            assert request.headers["x-oss-forbid-overwrite"] == "true"
            assert int(request.headers["Content-Length"]) == len(content)
            assert b"".join(request.body) == content
        elif request.method == "GET":
            assert request.headers["If-Match"] == '"fixed"'
        else:
            assert request.method == "HEAD"
        response = requests.Response()
        response.status_code = 200
        response.headers.update({"ETag": '"fixed"', "Content-Length": str(len(content))})
        data = content[::-1] if corrupted else content
        response.raw = io.BytesIO(data if request.method == "GET" else b"")
        return response

    monkeypatch.setattr(requests.Session, "send", send)
    cfg = oss.config.load_default()
    cfg.region, cfg.endpoint = "cn-guangzhou", "https://oss.example.test"
    cfg.credentials_provider = oss.credentials.StaticCredentialsProvider("fixture", "dummy")
    client = storage._PrefixedClient(oss.Client(cfg), "canary/offline")
    settings = SimpleNamespace(ALIYUN_OSS_BUCKET="offline-test")
    monkeypatch.setattr(storage, "settings", settings)
    monkeypatch.setattr(settings_module, "settings", settings)
    monkeypatch.setattr(storage, "oss_client", client)
    with tempfile.NamedTemporaryFile() as stream:
        stream.write(content)
        args = (stream, key, len(content), "image/jpeg", sha256(content).digest())
        if corrupted:
            with pytest.raises(ValueError):
                provider._store(*args)
        else:
            provider._store(*args)
    assert methods == ["PUT", "HEAD", "GET"]


def test_reject_stale_store_and_foreign_receipts(selected):
    start, calls, state = selected
    q, task = start(IMAGE)
    task.provider_task_id = uid = provider.submit(task, q)
    result = provider.poll(task, q, uid)
    for claim in (
        SimpleNamespace(work="poll", task_id=task.pk, upstream_id=uid),
        SimpleNamespace(work="store", task_id=task.pk + 1, upstream_id=uid),
        SimpleNamespace(work="store", task_id=task.pk, upstream_id="other"),
    ):
        with pytest.raises(ValueError):
            provider.stage(claim, result)
    state["query_body"] = {
        "id": uid,
        "status": "completed",
        "is_final": True,
        "billing": {"actual_cost_credits": "0.01"},
        "images": ["https://cdn.example.test/1", "https://cdn.example.test/2"],
    }
    with pytest.raises(ValueError):
        provider.poll(task, q, uid)
    state["query_body"]["delivery_provenance"] = {"client_request_id": "another-GT"}
    with pytest.raises(provider.AiendClientError):
        provider.poll(task, q, uid)
    assert len([p for _, p, _ in calls if p.endswith("/invoke")]) == 1
