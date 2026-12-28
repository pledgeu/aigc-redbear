"""Offline end-to-end tests of the AIEND boundary, with fake upstream responses."""
import json
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient

from applications.hidata_aiend.src.factory.model_registry import ModelRegistry
from applications.hidata_aiend.src.provider.hispeed import client
from applications.hidata_backend.shared.providers import hispeed

CATALOG = "/internal/hispeed/catalog"
QUOTE = "/internal/hispeed/quote"
JOBS = "/internal/provider-jobs"
MEDIA = "https://hispeed.hidata.art/api/compat/wavespeed/v3/media/GT123/"
HEADERS = {"X-Service-Secret": "test-internal"}
BODY = {"model": "test-1.9", "prompt": "海边的小船", "parameters": {"size": "1K"}}
ROUTE = {"family": "image", "model": "hispeed/test-1.9"}
QUOTED = {**BODY, "input_files": [], "max_points": 123}
SUBMIT = {**ROUTE, "action": "submit", "payload": {"task_no": "GTlocal", "request": QUOTED}}
POLL = {**ROUTE, "action": "poll", "provider_task_id": "GT123", "provider_state": {"max_points": 123}}
DONE = {"task_id": "GT123", "model": BODY["model"], "status": "succeeded", "task_type": "text_to_image",
        "charged_points": 98, "billing": {"settled": True}}
DETAIL = {"id": "GT123", "model": ROUTE["model"], "status": "completed", "charged_points": 98}


@pytest.fixture
def api(app_mode, monkeypatch):
    from applications.hidata_aiend.src.main import app

    monkeypatch.setenv("AIEND_INTERNAL_SERVICE_SECRET", "test-internal")
    monkeypatch.setenv("HISPEED_API_KEY", "test-hispeed")
    monkeypatch.setenv("DREAMKEY_API_KEY", "test-disabled")
    monkeypatch.setenv("HISPEED_ENDPOINT", "https://disabled.invalid/api/open/v1")
    http = Mock()
    monkeypatch.setattr(httpx, "request", http)
    with TestClient(app) as server:
        yield server, http


def test_production_has_no_static_routes_or_unquoted_charges(api):
    server, http = api
    registry = ModelRegistry()
    assert all(not registry.get_modality_models(name) for name in registry.MODALITIES)
    for path, payload in ((CATALOG, {}), (QUOTE, BODY), (JOBS, SUBMIT)):
        assert server.post(path, json=payload).status_code == 403
    for model in ("dreamkey/dreamkey-seedance-2-5", "test-1.9", "hispeed/../x", "hispeed/test/2"):
        assert server.post(JOBS, json={**SUBMIT, "model": model}, headers=HEADERS).status_code == 422
    for path in ("/hidata_aiend_video/generate", "/hidata_aiend_ark_assets/create"):
        assert server.post(path, json=BODY).status_code == 503
    for path in ("/internal/open-media/job", "/internal/open-image/generate"):
        assert server.post(path, json=BODY, headers=HEADERS).status_code == 404
    polish = server.post("/prompt_api/polish", json={"data": BODY}).json()["data"]
    assert polish["provider"] == "local"
    http.assert_not_called()


def test_no_key_means_no_catalog_no_quote_and_no_submit(api, monkeypatch):
    server, http = api
    monkeypatch.setenv("HISPEED_API_KEY", "")
    assert server.post(CATALOG, headers=HEADERS).json()["data"] == {"items": []}
    for path, body in ((QUOTE, BODY), (JOBS, SUBMIT), (JOBS, {**ROUTE, "action": "check_config"})):
        response = server.post(path, headers=HEADERS, json=body)
        assert response.status_code == (422 if body == SUBMIT else 503)
        assert "HISPEED_API_KEY" in response.text
    http.assert_not_called()


def test_catalog_uses_full_authorized_items_and_distinguishes_revocation_from_outage(api):
    server, http = api
    rows = [{"id": "model-1", "modality": "video"}, {"id": "model-2", "modality": "text"}]
    http.side_effect = [
        httpx.Response(200, json={"items": rows, "data": []}),
        httpx.Response(401), httpx.Response(403), httpx.Response(500), httpx.Response(200, json={"data": []}),
    ]
    assert server.post(CATALOG, headers=HEADERS).json()["data"] == {"items": rows}
    assert http.call_args.args == ("GET", hispeed.ENDPOINT + "/models")
    for _ in range(2):
        assert server.post(CATALOG, headers=HEADERS).json()["data"] == {"items": []}
    for _ in range(2):
        assert server.post(CATALOG, headers=HEADERS).status_code == 502


@pytest.mark.parametrize("suffix,mime", [(".jpg", "image/jpeg"), (".JPEG", "image/jpeg"), (".png", "image/png")])
def test_upload_quote_and_submit_the_same_files_and_price_once(api, monkeypatch, suffix, mime):
    server, http = api
    url = f"https://media.example.invalid/reference{suffix}?token=private-ticket"
    seen = []
    raw = b"image-bytes"

    def download(source, *, destination, **kwargs):
        assert source == url
        destination.write(raw)

    def transport(method, target, **kwargs):
        assert method == "POST" and target.startswith(hispeed.ENDPOINT)
        assert kwargs["headers"]["Authorization"] == "Bearer test-hispeed"
        assert kwargs["follow_redirects"] is False and kwargs["trust_env"] is False
        assert "private-ticket" not in str(kwargs)
        seen.append(target.removeprefix(hispeed.ENDPOINT))
        if target.endswith("/files"):
            name, stream, content_type = kwargs["files"]["file"]
            assert (name, stream.read(), content_type) == ("input" + suffix.lower(), raw, mime)
            return httpx.Response(201, json={"file_id": 250, "type": "image", "mime_type": mime, "size_bytes": len(raw)})
        assert kwargs["json"]["input_files"] == [{"file_id": 250, "role": "supplier_images"}]
        if target.endswith("/quotes"):
            assert "max_points" not in kwargs["json"]
            return httpx.Response(200, json={"quoted_points": 123})
        assert kwargs["headers"]["Idempotency-Key"] == "app:GTlocal"
        assert kwargs["json"]["max_points"] == 123
        return httpx.Response(202, json={"task_id": "GT123", "status": "queued"})

    monkeypatch.setattr(client, "download_public_media", download)
    http.side_effect = transport
    body = {**BODY, "inputs": [{"url": url, "type": "image", "role": "supplier_images"}]}
    quote = server.post(QUOTE, headers=HEADERS, json=body)
    assert quote.status_code == 200 and "private-ticket" not in quote.text
    data = quote.json()["data"]
    assert data["quoted_points"] == data["request"]["max_points"] == 123
    response = server.post(JOBS, headers=HEADERS, json={
        **SUBMIT, "payload": {**SUBMIT["payload"], "model": ROUTE["model"], "request": data["request"]},
    })
    assert response.json()["data"]["provider_task_id"] == "GT123"
    assert seen == ["/files", "/quotes", "/generations"]


@pytest.mark.parametrize("wrong", [{"size_bytes": 1}, {"mime_type": "audio/mpeg"}, {"type": "image"}])
def test_mismatched_reference_receipt_never_reaches_quote(api, monkeypatch, wrong):
    server, http = api
    url = "https://media.example.invalid/private.MOV?token=private-ticket"

    def download(source, *, destination, max_bytes, **kwargs):
        assert source == url and max_bytes == 200 * 1024 * 1024
        destination.write(b"video")

    monkeypatch.setattr(client, "download_public_media", download)
    receipt = {"file_id": 1, "type": "video", "mime_type": "video/quicktime", "size_bytes": 5, **wrong}
    http.return_value = httpx.Response(201, json=receipt)
    body = {**BODY, "inputs": [{"url": url, "role": "input_video", "type": "video"}]}
    reply = server.post(QUOTE, headers=HEADERS, json=body)
    assert reply.status_code == 502 and "private-ticket" not in reply.text
    assert http.call_count == 1 and http.call_args.args[1].endswith("/files")


@pytest.mark.parametrize("status, code, detail", [
    (413, "file_too_large", "大小"), (415, "unsupported_media_type", "格式"),
    (422, "invalid_file_type", "素材类型"), (404, "model_not_found", "模型不可用"),
    (402, "key_spend_limit_exceeded", "密钥"),
])
def test_quote_reports_known_rejections_without_relaying_raw_messages(api, status, code, detail):
    server, http = api
    http.return_value = httpx.Response(status, json={"error": {"code": code, "message": "private"}})
    reply = server.post(QUOTE, headers=HEADERS, json=BODY)
    assert reply.status_code == (422 if status == 404 else status)
    assert detail in reply.json()["message"] and "private" not in reply.text


@pytest.mark.parametrize("fields", [
    {"request": {**QUOTED, "model": "other"}}, {"request": {**QUOTED, "max_points": False}},
    {"task_no": "bad\nvalue"}, {"request": BODY}, {"extra": "unsupported"},
])
def test_local_submission_validation_precedes_any_paid_call(api, fields):
    server, http = api
    response = server.post(JOBS, headers=HEADERS, json={**SUBMIT, "payload": {**SUBMIT["payload"], **fields}})
    assert response.status_code == 422 and response.json()["data"]["submission_rejected"]
    http.assert_not_called()


@pytest.mark.parametrize("family,kinds", [
    ("video", ["video", "image"]), ("audio", ["audio", "audio"]), ("image", ["image", "image"]),
])
def test_poll_returns_scoped_signed_media_without_bearer(api, family, kinds):
    server, http = api
    outputs = [{"file_id": i, "type": kind, "url": f"/api/open/v1/generations/GT123/outputs/{i}"}
               for i, kind in enumerate(kinds, 1)]
    links = [MEDIA + str(o["file_id"]) + "?token=signed:a-b" for o in outputs]
    task = {**DONE, "task_type": "text_to_" + family, "outputs": outputs}
    http.side_effect = [httpx.Response(200, json=task), httpx.Response(200, json={"data": {**DETAIL, "outputs": links}})]
    reply = server.post(JOBS, headers=HEADERS, json={**POLL, "family": family})
    assert reply.status_code == 200 and "test-hispeed" not in reply.text
    result = reply.json()["data"]["result"]
    assert result["usage"] == {"charged_points": 98, "provider_cost_cny": "0.98"}
    if family == "video":
        assert result["videos"] == [{"url": links[0], "last_frame_url": links[1]}]
    else:
        assert result[family + "s"] == [{"url": url} for url in links]
    assert [call.args for call in http.call_args_list] == [
        ("GET", hispeed.ENDPOINT + "/generations/GT123"),
        ("GET", "https://hispeed.hidata.art/api/compat/wavespeed/v3/predictions/GT123/result")]


def test_ticket_from_plain_http_reverse_proxy_is_only_delivered_over_https(api):
    server, http = api
    task = {**DONE, "outputs": [{"file_id": 1, "type": "image", "url": "/api/open/v1/generations/GT123/outputs/1"}]}
    url = MEDIA + "1?token=signed:ticket"
    receipt = {**DETAIL, "outputs": [url.replace("https://", "http://")]}
    http.side_effect = [httpx.Response(200, json=task), httpx.Response(200, json={"data": receipt})]
    response = server.post(JOBS, headers=HEADERS, json=POLL)
    assert response.json()["data"]["result"]["images"] == [{"url": url}]
    assert all(entry.args[1].startswith("https://hispeed.hidata.art/") for entry in http.call_args_list)


@pytest.mark.parametrize("url", ["https://evil.invalid/a?token=a", MEDIA + "1", MEDIA + "2?token=wrong",
                                  MEDIA.replace("https://", "http://evil.invalid@") + "1?token=wrong",
                                  MEDIA.replace(".art/", ".art.evil.invalid/") + "1?token=wrong"])
def test_reject_unbound_tickets(api, url):
    server, http = api
    task = {**DONE, "outputs": [{"file_id": 1, "type": "image", "url": "/api/open/v1/generations/GT123/outputs/1"}]}
    http.side_effect = [httpx.Response(200, json=task), httpx.Response(200, json={"data": {**DETAIL, "outputs": [url]}})]
    response = server.post(JOBS, headers=HEADERS, json=POLL)
    assert response.status_code == 502 and url not in response.text


def test_chat_and_plain_text_receipts(api):
    server, http = api
    chat = {"object": "chat.completion", "id": "chatcmpl-GT123",
            "choices": [{"message": {"role": "assistant", "content": "海风"}, "finish_reason": "stop"}],
            "usage": {"total_tokens": 5, "private": "secret"}}
    for value in (json.dumps(chat), "海风"):
        http.return_value = httpx.Response(200, json={
            **DONE, "task_type": "text_to_text", "text_outputs": [{"content": value}]})
        response = server.post(JOBS, headers=HEADERS, json={**POLL, "family": "text"})
        assert response.status_code == 200 and "secret" not in response.text
        assert response.json()["data"]["result"]["content"] == "海风"


@pytest.mark.parametrize("reason", ["length", "content_filter"])
def test_finished_chat_without_an_answer_does_not_poll_forever(api, reason):
    server, http = api
    message = {"role": "assistant", "content": None, "reasoning_content": "private reasoning"}
    chat = {"object": "chat.completion", "id": "chatcmpl-GT123",
            "choices": [{"index": 0, "message": message, "finish_reason": reason}]}
    http.return_value = httpx.Response(200, json={
        **DONE, "task_type": "text_to_text", "text_outputs": [{"content": json.dumps(chat)}]})
    reply = server.post(JOBS, headers=HEADERS, json={**POLL, "family": "text"})
    assert reply.status_code == 424 and "private reasoning" not in reply.text
    assert reply.json()["data"] == {"error_code": "INVALID_PROVIDER_OUTPUT", "terminal_output_task_id": "GT123"}
    assert http.call_count == 1


@pytest.mark.parametrize("chat_id,settled", [("GTother", True), ("GT123", False)])
def test_empty_chat_needs_a_matching_settled_receipt_before_failing(api, chat_id, settled):
    server, http = api
    chat = {"object": "chat.completion", "id": "chatcmpl-" + chat_id, "choices": [
        {"index": 0, "message": {"role": "assistant", "content": None}, "finish_reason": "length"}]}
    http.return_value = httpx.Response(200, json={
        **DONE, "billing": {"settled": settled}, "task_type": "text_to_text",
        "text_outputs": [{"content": json.dumps(chat)}]})
    reply = server.post(JOBS, headers=HEADERS, json={**POLL, "family": "text"})
    assert reply.status_code == 502 and "terminal_output_task_id" not in reply.text


def test_tool_only_chat_is_returned_as_data_without_executing_it(api):
    server, http = api
    call = {"id": "call_1", "type": "function", "function": {"name": "weather", "arguments": '{"city":"杭州"}'}}
    message = {"role": "assistant", "content": None, "reasoning_content": "private reasoning",
               "tool_calls": [{**call, "private": "not-in-result"}]}
    chat = {"object": "chat.completion", "id": "chatcmpl-GT123",
            "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls"}]}
    http.return_value = httpx.Response(200, json={
        **DONE, "task_type": "text_to_text", "text_outputs": [{"content": json.dumps(chat)}]})
    reply = server.post(JOBS, headers=HEADERS, json={**POLL, "family": "text"})
    assert reply.status_code == 200 and "private reasoning" not in reply.text
    result = reply.json()["data"]["result"]
    assert result["finish_reason"] == "tool_calls"
    assert json.loads(result["content"]) == {"tool_calls": [call]}
    assert http.call_count == 1


def test_lost_submission_never_replays_or_switches_provider(api):
    server, http = api
    http.side_effect = [httpx.ReadTimeout("private"), httpx.Response(503, text="private"),
                        httpx.Response(503, json={"task_id": "GT123"}),
                        httpx.Response(402, json={"message": "private"})]
    for _ in range(2):
        unknown = server.post(JOBS, headers=HEADERS, json=SUBMIT)
        assert unknown.status_code == 424 and "failover" not in unknown.text and "private" not in unknown.text
    accepted = server.post(JOBS, headers=HEADERS, json=SUBMIT)
    assert accepted.json()["data"]["provider_task_id"] == "GT123"
    rejected = server.post(JOBS, headers=HEADERS, json=SUBMIT)
    assert rejected.status_code == 422 and rejected.json()["data"]["submission_rejected"]
    assert "private" not in rejected.text and http.call_count == 4


def test_poll_preserves_unsettled_task_and_rejects_wrong_identity(api):
    server, http = api
    for override in ({"task_id": "wrong"}, {"model": "unknown"}, {"billing": {"settled": False}},
                     {"charged_points": True}, {"charged_points": 124}):
        http.return_value = httpx.Response(200, json={**DONE, **override})
        assert server.post(JOBS, headers=HEADERS, json=POLL).status_code == 502
    for override in ({"reconciliation_required": True}, {"status": "running"}):
        http.return_value = httpx.Response(200, json={**DONE, **override})
        assert server.post(JOBS, headers=HEADERS, json=POLL).json()["data"]["state"] == "processing"
    http.return_value = httpx.Response(200, json={**DONE, "status": "failed", "error": {"message": "secret"}})
    response = server.post(JOBS, headers=HEADERS, json=POLL)
    assert response.status_code == 422 and "secret" not in response.text


@pytest.mark.parametrize("error,code", [
    ("InvalidParameter", "INVALID_PARAMETER"),
    ("INPUT_PRIVACY_POLICY_VIOLATION", "INPUT_PRIVACY_POLICY_VIOLATION"),
    ("PROVIDER_BALANCE_INSUFFICIENT", "PROVIDER_BALANCE_INSUFFICIENT"),
    ("unknown-private-code", None),
])
def test_poll_forwards_only_known_terminal_error_codes(api, error, code):
    server, http = api
    http.return_value = httpx.Response(200, json={
        **DONE, "status": "failed", "error": {"code": error, "message": "private message"}})
    response = server.post(JOBS, headers=HEADERS, json=POLL)
    assert response.status_code == 422 and "private" not in response.text
    assert (response.json().get("data") or {}).get("error_code") == code


def test_changed_budget_is_not_an_ambiguous_idempotency_conflict(api):
    server, http = api
    http.side_effect = [httpx.Response(409, json={"error": {"code": code}})
                        for code in ("budget_exceeded", "idempotency_conflict")]
    rejected = server.post(JOBS, headers=HEADERS, json=SUBMIT)
    assert rejected.status_code == 422 and rejected.json()["data"]["submission_rejected"]
    ambiguous = server.post(JOBS, headers=HEADERS, json=SUBMIT)
    assert ambiguous.status_code == 424 and "submission_rejected" not in ambiguous.text


@pytest.mark.parametrize("override", [{"id": "GTother"}, {"model": "hispeed/other"}, {"charged_points": 10},
                                      {"billing": {"settled": False}}, {"error": "failed"}])
def test_media_and_billing_receipts_must_agree(api, override):
    server, http = api
    task = {**DONE, "outputs": [{"file_id": 1, "type": "image", "url": "/api/open/v1/generations/GT123/outputs/1"}]}
    receipt = {**DETAIL, "outputs": [MEDIA + "1?token=signed"], **override}
    http.side_effect = [httpx.Response(200, json=task), httpx.Response(200, json={"data": receipt})]
    assert server.post(JOBS, headers=HEADERS, json=POLL).status_code == 502


def test_owned_media_receipts_bound_to_user_bytes_and_key(monkeypatch):
    from collections import OrderedDict
    from types import SimpleNamespace

    clock = SimpleNamespace(now=0)
    monkeypatch.setattr(client, "time", SimpleNamespace(monotonic=lambda: clock.now))
    monkeypatch.setattr(client, "_RECEIPTS", OrderedDict())
    monkeypatch.setenv("HISPEED_API_KEY", "test-a")
    content = b"original"
    seen = []

    def download(url, *, destination, **options):
        seen.append(url)
        destination.write(content)

    upload = Mock(side_effect=[{"file_id": n, "type": "image"} for n in range(1, 6)])
    monkeypatch.setattr(client, "download_public_media", download)
    monkeypatch.setattr(client, "request", upload)
    path = "https://assets.example/hidata_ai/users/31/images/" + "a" * 32 + ".jpg"
    original = client.InputMedia(url=path + "?signature=old", role="reference_image")
    other = client.InputMedia(url=path + "?signature=new", role="first_frame")
    assert client._upload(original)["file_id"] == 1
    assert client._upload(other) == {"file_id": 1, "role": "first_frame"}
    assert len(seen) == 2 and upload.call_count == 1
    assert client._upload(other.model_copy(update={"url": path.replace("/31/", "/32/")}))["file_id"] == 2
    content = b"replacement"
    assert client._upload(other)["file_id"] == 3
    monkeypatch.setenv("HISPEED_API_KEY", "test-b")
    assert client._upload(other)["file_id"] == 4
    clock.now = 301
    assert client._upload(original)["file_id"] == 5
    assert all(type(key) is bytes and len(key) == 32 for key in client._RECEIPTS)
