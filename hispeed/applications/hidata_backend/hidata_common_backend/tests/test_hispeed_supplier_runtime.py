"""Supplier import -> customer Key -> durable job -> original-price ledger.

Only external supplier HTTP/storage are substituted. The published contracts,
versions, authentication, freezing, checkpoints, outputs and ledger are real.
"""
from decimal import Decimal

import json
from copy import deepcopy
from io import BytesIO

import httpx
import pytest
from django.db.models import Sum
from httpx._client import Client as HttpClient

from applications.hidata_backend.hidata_common_backend.tests.test_open_media_connections import chain, tick
from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment, make_app, auth
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask, GenerateTaskOutput
from applications.hidata_backend.hidata_common_backend.src.model.open_media_connection_model import OpenMediaConnection
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenModelPublication, OpenModelPublicationVersion
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.service import open_runtime_service as runtime, generation_service as generation
from applications.hidata_aiend.src.controller import open_media_controller as engine
from applications.hidata_aiend.src.controller import open_runtime_controller
from applications.hidata_backend.shared.providers.open_runtime_protocol import compile_card, runtime_payload


@pytest.fixture
def supplier_runtime(chain, monkeypatch):
    env, manager, _, _, cloud = chain
    calls = []
    state = {"receipt": True, "unknown": False, "failed": False, "price": "0.03"}
    cards = [{"name": name, "type": kind, "description": "Fixture", "param_schema": schema}
        for name, kind, schema in [
            ("test-image", "image", {"count": {"type": "int", "default": 1, "min": 1, "max": 2}}),
            ("test-video", "video", {"duration": {"type": "enum", "enum": ["5", "10"], "default": "5"}}),
            ("test-audio", "audio", {"voice": {"type": "string", "required": True}}),
            ("test-chat", "chat", {}), ("qwen3-embedding-8b", "embedding", {}),
            ("qwen3-reranker-8b", "rerank", {}), ("voice-design", "audio", {}),
        ]]
    state["cards"] = cards

    def supplier(request):
        if request.headers.get("host") == "outputs.example.test":
            assert "authorization" not in request.headers
            return httpx.Response(200, content=state["output_bytes"], headers={"content-type": state["output_mime"]})
        assert request.headers["authorization"] == "Bearer supplier-secret-only"
        path = request.url.path
        calls.append((request.method, path, request.content))
        if path == "/v1/files":
            number = sum(url == "/v1/files" for _, url, _ in calls)
            return httpx.Response(200, json={"id": f"input-{number}", "url": f"https://inputs.example.test/source-{number}.png"})
        if path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": c["name"]} for c in cards] + [{"id": "stale-model"}]})
        if path == "/v1/logical-models": return httpx.Response(200, json={"models": [{**c, "id": c["name"]} for c in cards]})
        if path == "/v1/skills/models": return httpx.Response(200, json={"models": cards})
        if path == "/v1/skills/pricing":
            return httpx.Response(200, json={"models": [{"name": c["name"], "channel_groups": [
                {"user_price_rmb": state["price"], "is_active": True}]} for c in cards]})
        if path.endswith("/pricing"):
            return httpx.Response(200, json={"channel_groups": [{"user_price_per_million_input_rmb": "1", "is_active": True}]})
        if path == "/v1/pricing-estimate":
            body = json.loads(request.content)
            assert body["include_all_channels"] is True
            return httpx.Response(200, json={"required_freeze_rmb": state["price"], "effective_total_rmb": state["price"]})
        if path in {"/v1/embeddings", "/v1/rerank"}:
            body = json.loads(request.content)
            if path.endswith("embeddings"):
                assert body == {"model": "qwen3-embedding-8b", "input": "hello", "dimensions": 32}
                data = {"data": [{"embedding": [0.1] * 32}]}
            else:
                assert body["query"] == "hello" and body["documents"] == ["one", "two"]
                data = {"results": [{"index": 1, "relevance_score": 0.9}]}
            return httpx.Response(200, json={**data, "usage": {"cost_rmb": "0.00001", "cost_currency": "CNY"}})
        if path == "/api/v1/model-runtime/invoke":
            if state["unknown"]: raise httpx.ReadTimeout("response lost")
            body = json.loads(request.content)
            assert body["params"].get("prompt", body["params"].get("input")) == "hello"
            if body["modality"] == "chat":
                assert body["async"] is True and body["params"]["messages"] == [{"role": "user", "content": "hello"}]
            return httpx.Response(200, json={"task_id": "paid-" + body["model_id"]})
        if state.get("query_status"):
            return httpx.Response(state["query_status"], json={"error": "query unavailable"})
        if "query_body" in state:
            return httpx.Response(200, json=state["query_body"])
        name = path.removeprefix("/v1/tasks/paid-")
        kind = next(c["type"] for c in cards if c["name"] == name)
        result = "hello world" if kind == "chat" else {
            {"image": "images", "video": "videos", "audio": "audios"}[kind]: [{"url": "https://outputs.example.test/result"}]}
        return httpx.Response(200, json={"id": "paid-" + name, "is_final": True,
            "status": "failed" if state["failed"] else "completed", "result": result,
            "billing": {"actual_cost_credits": "0.01234"} if state["receipt"] else {}})

    monkeypatch.setattr(engine.httpx, "Client", lambda **kw: HttpClient(transport=httpx.MockTransport(supplier), **kw))
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: GlobalPricingPolicySchema(
        point_value_cny="0.01", target_margin_rate="0.6", usd_cny_rate="7"))
    def upload(*, url, user_id, file_type, suffix, private):
        assert private
        key = f"hidata_ai/users/{user_id}/{file_type}s/{'c' * 32}{suffix}"
        cloud[key] = b"fixture-" + file_type.encode()
        return {"key": key, "file_name": "result" + suffix, "url": None, "file_size": len(cloud[key]),
                "file_ext": suffix, "mime_type": {"image": "image/png", "video": "video/mp4", "audio": "audio/mpeg"}[file_type]}
    monkeypatch.setattr(generation.oss_util, "upload_url", upload)
    runtime.runtime_connection.cache_clear()
    return env, manager, calls, state


def import_supplier(manager):
    response = manager.post("/api/admin/open-platform/suppliers/token6688/import", json={
        "base_url": "https://supplier.example.test", "api_key": "supplier-secret-only", "label": "testALL"})
    assert response.status_code == 200, response.text
    assert "supplier-secret-only" not in response.text
    return response.json()["data"]


def test_import_idempotency_revisions_blocked_cards_and_credentials(supplier_runtime):
    _, manager, calls, state = supplier_runtime
    first = import_supplier(manager)
    assert len(first["published"]) == 6
    assert {m["model"] for m in first["blocked"]} == {"stale-model", "voice-design"}
    assert not any(method == "POST" for method, _, _ in calls)  # importing never runs a model
    assert all(c.encrypted_key != "supplier-secret-only" for c in OpenMediaConnection.objects.all())
    assert len(import_supplier(manager)["unchanged"]) == 6
    assert OpenModelPublicationVersion.objects.count() == 6
    state["price"] = "0.04"
    assert len(import_supplier(manager)["published"]) == 6
    assert OpenModelPublicationVersion.objects.count() == 12
    assert set(OpenModelPublication.objects.exclude(public_id="image-v1").values_list("active_version", flat=True)) == {2}


@pytest.mark.parametrize("kind", ["image", "video", "audio", "chat", "embedding", "rerank"])
def test_customer_runtime_original_price_and_owned_download(supplier_runtime, kind):
    env, manager, calls, state = supplier_runtime
    import_supplier(manager)
    _, key = make_app(env, "customer")
    _, other = make_app(env, "other")
    model = "qwen3-embedding-8b" if kind == "embedding" else "qwen3-reranker-8b" if kind == "rerank" else "test-" + kind
    params = {"voice": "alloy"} if kind == "audio" else {"dimensions": 32} if kind == "embedding" else {"documents": ["one", "two"]} if kind == "rerank" else {}
    body = {"model": model, "prompt": "hello", "parameters": params}
    headers = {**auth(key), "Idempotency-Key": "one-business-request"}
    accepted = env.external.post("/api/open/v1/generations", json=body, headers=headers)
    if kind in {"embedding", "rerank"}:
        assert accepted.status_code == 422 and accepted.json()["error"]["code"] == "text_models_external"
        assert not GenerateTask.objects.exists()
        assert not [c for c in calls if c[0] == "POST" and c[1] != "/v1/pricing-estimate"]
        return
    assert accepted.status_code == 202, accepted.text
    task = GenerateTask.objects.get(task_id=accepted.json()["task_id"])
    assert task.pricing_snapshot["commercial"]["sale"]["multiplier"] == "1.5"
    generation.GenerateService.execute_task(task.pk)
    task.refresh_from_db()
    if task.status != "success": tick(task)
    assert task.status == "success", (task.error_message, task.result_summary)
    result = env.external.get(accepted.json()["status_url"], headers=headers)
    accounting = task.pricing_snapshot["settlement_result"]
    assert Decimal(accounting["provider_cost_cny"]) * Decimal("1.5") == Decimal(accounting["sale_amount_cny"])
    assert set(result.json()["billing"]) == {"settled", "capped_at_quote"}
    assert task.cost_point == (1 if kind in {"embedding", "rerank"} else 2)
    if kind in {"image", "video", "audio"}:
        url = result.json()["outputs"][0]["url"]
        assert env.external.get(url, headers=headers).content == b"fixture-" + kind.encode()
        assert env.external.get(url, headers=auth(other)).status_code == 404
    else:
        assert result.json()["text_outputs"][0]["content"]
    replay = env.external.post("/api/open/v1/generations", json=body, headers=headers)
    assert replay.json()["task_id"] == task.task_id
    paid = [c for c in calls if c[0] == "POST" and c[1] != "/v1/pricing-estimate"]
    assert len(paid) == 1
    assert GenerateTaskOutput.objects.filter(task=task).count() == 1
    # The freeze is task_cost; settlement may add one refund adjustment.
    assert PointTransaction.objects.aggregate(total=Sum("change_amount"))["total"] == -task.cost_point
    assert "supplier-secret-only" not in result.text + str(task.result_summary)


def test_missing_receipt_repolls_same_paid_task_without_resubmission(supplier_runtime):
    env, manager, calls, state = supplier_runtime
    import_supplier(manager)
    _, key = make_app(env, "customer")
    response = env.external.post("/api/open/v1/generations", json={"model": "test-image", "prompt": "hello"}, headers=auth(key))
    task = GenerateTask.objects.get(task_id=response.json()["task_id"])
    generation.GenerateService.execute_task(task.pk)
    state["receipt"] = False
    tick(task)
    assert task.status == "pending" and task.provider_task_id == "paid-test-image"
    env.wallet.refresh_from_db()
    assert env.wallet.frozen_balance == 5 and task.cost_point == 0
    state["receipt"] = True
    tick(task)
    assert task.status == "success"
    assert len([c for c in calls if c[1] == "/api/v1/model-runtime/invoke"]) == 1


def test_unknown_paid_submit_is_never_replayed(supplier_runtime):
    env, manager, calls, state = supplier_runtime
    import_supplier(manager)
    _, key = make_app(env, "customer")
    response = env.external.post("/api/open/v1/generations", json={"model": "test-image", "prompt": "hello"}, headers=auth(key))
    task = GenerateTask.objects.get(task_id=response.json()["task_id"])
    state["unknown"] = True
    generation.GenerateService.execute_task(task.pk)
    tick(task)
    assert task.result_summary["_provider_job"]["phase"] == "unknown"
    assert len([c for c in calls if c[1] == "/api/v1/model-runtime/invoke"]) == 1
    assert task.cost_point == 0
    assert task.status == "pending" and task.result_summary["_provider_job"]["reconciliation_manual_required"] is True
    assert PointTransaction.objects.aggregate(total=Sum("change_amount"))["total"] == -task.quoted_point


def test_local_private_storage_ranges_and_production_gate(tmp_path, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import open_local_storage as local
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("HISPEED_LOCAL_STORAGE_DIR", str(tmp_path))
    info = local.prepare_upload(user_id=2, file_type="image", suffix=".png")
    local.upload_stream(BytesIO(b"abcdef"), info["key"], 6)
    body = local.open_object(info["key"], "bytes=1-3")
    assert b"".join(body.iter_bytes()) == b"bcd"
    body.close()
    with pytest.raises(ValueError): local.open_object("hidata_ai/users/../../../../escape")
    monkeypatch.setenv("APP_ENV", "production")
    assert not local.enabled()
    with pytest.raises(ValueError): local.open_object(info["key"])


def test_multimedia_attachment_order_and_stable_original_tariff():
    card = {"name": "omni-test", "type": "chat", "param_schema": {
        "attachments": {"type": "upload", "max_items": 5}, "videos": {"type": "upload", "max_items": 2}}}
    price = {"channel_groups": [{"user_price_rmb": 1, "avg_response_seconds": 10, "success_rate_24h": 90}]}
    compiled = compile_card(card, price)
    assert {r["type"] for r in compiled["file_inputs"]["roles"]} == {"image", "audio", "video"}
    original = deepcopy(price)
    price["channel_groups"][0]["avg_response_seconds"] = 30
    assert compile_card(card, price) == compiled  # health changes do not create release versions
    assert "avg_response_seconds" in original["channel_groups"][0]
    inputs = [{"role": "supplier_attachments_audio", "public_url": "https://media.test/a.mp3"},
              {"role": "supplier_attachments_image", "public_url": "https://media.test/i.png"},
              {"role": "supplier_videos", "public_url": "https://media.test/v.mp4"}]
    payload = runtime_payload(compiled, "omni-test", "hello", {}, inputs, "business-one")
    assert payload["params"]["attachments"] == [inputs[0]["public_url"], inputs[1]["public_url"]]
    assert payload["params"]["videos"] == [inputs[2]["public_url"]]


def test_local_dns_resolver_outage_keeps_tls_public_fallback(monkeypatch):
    import requests
    from applications.shared import public_dns as dns
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("HISPEED_LOCAL_DOH", "true")
    monkeypatch.setattr(dns.socket, "getaddrinfo", lambda *_a, **_kw: [(0, 0, 0, "", ("198.18.0.1", 443))])
    class Resolver:
        trust_env = False
        answer = "93.184.216.34"
        def __enter__(self): return self
        def __exit__(self, *_): return False
        def get(self, endpoint, **_):
            if "dns.google" in endpoint: raise requests.ConnectTimeout("resolver down")
            return self
        def raise_for_status(self): pass
        def json(self): return {"Answer": [{"type": 1, "data": self.answer}]}
    monkeypatch.setattr(requests, "Session", Resolver)
    dns._resolve.cache_clear()
    assert dns.public_addresses("supplier.test") == ["93.184.216.34"]
    dns._resolve.cache_clear()
    Resolver.answer = "127.0.0.1"
    with pytest.raises(ValueError): dns.public_addresses("supplier.test")
    dns._resolve.cache_clear()


def test_legacy_internal_media_payload_retains_original_shape():
    from applications.hidata_backend.hidata_common_backend.src.service.open_media_connection_service import snapshot
    row = OpenMediaConnection(label="old", protocol="wavespeed_v3", task_type="text_to_audio",
        base_url="https://supplier.example.test", upstream_model="vendor/audio",
        secret_ref="HIDATA_OPEN_MEDIA_KEY_LEGACY_TEST")
    data = snapshot(row)
    assert "catalog" not in data
    assert data["secret_ref"] == "HIDATA_OPEN_MEDIA_KEY_LEGACY_TEST"


def test_missing_chat_card_requires_free_routing_and_original_quote(monkeypatch):
    controller = open_runtime_controller
    calls = []
    def transport(conn, method, path, payload=None):
        calls.append(path)
        if path == "/v1/models": return {"data": [{"id": "legacy-search", "category": "chat"},
            {"id": "stale-chat", "category": "chat"}, {"id": "old-video", "category": "video"}]}
        if method == "GET": return {"models": []}
        if path == "/api/v1/model-runtime/dry-run":
            if payload["model_id"] == "stale-chat":
                raise controller.BusinessException("no route", 503)
            return {"model": payload["model_id"], "would_call_vendor": False}
        assert path == "/v1/pricing-estimate"
        return {"effective_total_rmb": "0.01"}
    monkeypatch.setattr(controller, "_request", transport)
    request = engine.ProbeRequest(connection={"task_type": "text_to_audio", "base_url": "https://supplier.example.test",
        "upstream_model": "music", "protocol": "token6688_v1", "secret_ref": "HIDATA_OPEN_MEDIA_KEY_LEGACY_TEST"})
    result = controller.catalog(request).data
    assert [card["name"] for card in result["cards"]] == ["legacy-search"]
    assert result["cards"][0]["contract_source"] == "standard_chat_api_verified_dry_run"
    assert result["pricing"][0]["mode"] == "live_provider_quote"
    assert "/api/v1/model-runtime/invoke" not in calls


def test_audio_transcription_with_text_output_remains_available(supplier_runtime):
    env, manager, calls, state = supplier_runtime
    state["cards"].append({"name": "whisper-1", "type": "audio", "param_schema": {}})
    import_supplier(manager)
    _, key = make_app(env, "transcription")
    info = env.external.get("/api/open/v1/models/whisper-1", headers=auth(key)).json()
    assert info["modality"] == "text" and info["supplier"]["category"] == "audio"
    body = {"model": "whisper-1", "prompt": "hello"}
    quoted = env.external.post("/api/open/v1/quotes", json=body, headers=auth(key))
    assert quoted.status_code == 200, quoted.text
    accepted = env.external.post("/api/open/v1/generations", json=body, headers=auth(key))
    assert accepted.status_code == 202, accepted.text
    assert GenerateTask.objects.get(task_id=accepted.json()["task_id"]).task_type == "text_to_text"
