"""Exercise policy changes through existing native, compatibility and chat contracts."""
from datetime import timedelta
from types import SimpleNamespace
import json

import pytest
from django.utils import timezone
from pydantic import ValidationError
from redis.exceptions import ConnectionError as RedisConnectionError

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment, make_app, auth
from applications.hidata_backend.hidata_common_backend.tests.test_open_compat import compat, submit, finish
from applications.hidata_backend.hidata_common_backend.tests.test_open_chat import chat_env, request_body, tick
from applications.hidata_backend.hidata_common_backend.tests.test_open_upload_tickets import direct_upload, _issue
from applications.hidata_backend.hidata_common_backend.tests.test_seedance_api import (
    seedance, callback_link, _next_callback, callbacks, hooks)
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
    OpenApiKey, OpenGeneration, OpenModelPublication)
from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
from applications.hidata_backend.hidata_common_backend.src.service import (
    open_inference_access as access, open_inference_operations as ops, open_inference_admission as admission,
    open_inference_edge as edge, open_platform_service as service, open_publication_version_service as versions,
    open_chat_service as chat)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

API = "/api/open/v1"
BODY = {"model": "image-v1", "prompt": "private cup"}


def create(env, key, identity="first-paid", body=BODY):
    return env.external.post(API + "/generations", headers={**auth(key), "Idempotency-Key": identity}, json=body)


def scope(key, revision=1, **options):
    return {"application": str(OpenApiKey.objects.get(pk=key["id"]).application_id), "revision": revision,
            "mode": "read", **options}


def test_read_scope_previews_then_follows_rotations_and_public_protocols(environment):
    env = environment
    path, key = make_app(env, "scoped")
    data = scope(key)
    assert not ops.configure_scope(key["id"], data)["applied"]
    first = create(env, key).json()
    ops.configure_scope(key["id"], data, apply=True)
    with pytest.raises(BusinessException):
        ops.configure_scope(key["id"], data, apply=True)
    rotated = env.client.post(f"{path}/keys/{key['id']}/rotate").json()
    assert env.external.get(first["status_url"], headers=auth(key)).status_code == 401
    assert env.external.get(first["status_url"], headers=auth(rotated)).status_code == 200
    assert env.external.post(API + "/quotes", headers=auth(rotated), json=BODY).status_code == 200
    for path in ["/images/generations", "/generations", "/chat/completions"]:
        assert env.external.post(API + path, headers=auth(rotated), json=BODY).status_code == 403
    assert env.external.post("/api/v3/contents/generations/tasks", headers=auth(rotated), json={}).status_code == 403
    assert PointTransaction.objects.count() == 1
    assert not SystemConfig.objects.filter(config_key__startswith=access.FAMILY_PREFIX, is_public=True).exists()
    ops.configure_scope(rotated["id"], scope(rotated, 2, mode="invoke"), apply=True)
    assert create(env, rotated, "second-paid").status_code == 202


def test_release_scope_closes_history_files_replay_and_previously_signed_links(compat, monkeypatch):
    env, client, key = compat
    data = submit(client, key).json()["data"]
    content, output = finish(env, data["id"], monkeypatch)
    url = client.get(data["urls"]["get"], headers=auth(key)).json()["data"]["outputs"][0]
    assert client.get(url).content == content
    second = env.publication
    second.pk, second.public_id = None, "other-image"
    second.save(force_insert=True)
    ops.configure_scope(key["id"], scope(key, mode="invoke", models=["other-image"]), apply=True)
    get = lambda path: env.external.get(API + path, headers=auth(key))
    assert [r["id"] for r in get("/models").json()["items"]] == ["other-image"]
    assert get("/models/image-v1").status_code == 404
    assert get("/generations").json()["items"] == []
    assert get("/files").json()["items"] == []
    assert get(f"/files/{output.pk}/download").status_code == 404
    assert get("/generations/" + data["id"]).status_code == 404
    assert submit(client, key).status_code == client.get(url).status_code == 404
    assert create(env, key).status_code == 404
    assert create(env, key, "allowed-order", {**BODY, "model": "other-image"}).status_code == 202
    assert PointTransaction.objects.count() == 2


def test_existing_caller_rechecked_after_new_grant_or_revocation(environment):
    env = environment
    _, key = make_app(env, "race")
    caller = service.authenticate(key["secret"])
    ops.configure_scope(key["id"], scope(key), apply=True)
    with pytest.raises(BusinessException) as error:
        service.create(caller, service.GenerationRequest(**BODY), "prechange-request")
    assert error.value.status_code == 403
    assert not OpenGeneration.objects.exists() and not PointTransaction.objects.exists()


@pytest.mark.parametrize("dimension", ["family", "organizations", "providers", "models"])
def test_budget_rejects_without_rollback_of_first_charge_and_replay(environment, dimension):
    env = environment
    path, key = make_app(env, "quota")
    rule = {"rpm": 1}
    config = {"family": rule, "organizations": {"team": {**rule, "members": [env.user.pk]}},
              "providers": {env.model.provider.code: rule}, "models": {"image-v1": rule}}
    ops.configure_quotas({"revision": 1, dimension: config[dimension]}, apply=True)
    first = create(env, key)
    assert first.status_code == 202
    rotated = env.client.post(f"{path}/keys/{key['id']}/rotate").json()
    denied = create(env, rotated, "different-order")
    assert denied.status_code == 429 and 1 <= int(denied.headers["Retry-After"]) <= 60
    assert create(env, rotated).json()["task_id"] == first.json()["task_id"]
    env.wallet.refresh_from_db()
    assert (env.wallet.balance, env.wallet.frozen_balance) == (43, 7)
    assert len(env.sent) == OpenGeneration.objects.count() == PointTransaction.objects.count() == 1
    snap = OpenGeneration.objects.get().snapshot
    assert snap["admission"]["revision"] == 1 and len(snap["release"]["effective_price_digest"]) == 64
    assert "release" not in first.json() and "private cup" not in json.dumps(snap["release"])
    ops.configure_quotas({"revision": 2}, apply=True)
    assert create(env, rotated, "different-order").status_code == 202


def test_mismatched_release_cannot_change_the_price_or_input_contract(environment):
    env = environment
    _, key = make_app(env, "release")
    versions.record_initial(env.publication, retail_multiplier="1.25")
    original = ops.release("image-v1")
    first = create(env, key)
    assert first.status_code == 202
    OpenModelPublication.objects.update(defaults={"size": "changed"})
    assert create(env, key, "another-request").status_code == 503
    assert create(env, key).json()["task_id"] == first.json()["task_id"]
    assert OpenGeneration.objects.get().snapshot["release"]["price_rule_digest"] == original["price_rule_digest"]
    assert PointTransaction.objects.count() == 1


def test_invalid_quotas_reject_new_tasks_without_losing_authorized_results(environment):
    env = environment
    _, key = make_app(env, "isolation")
    first = create(env, key)
    malformed = {"revision": 1, "organizations": {"one": {"rpm": 1, "members": [1, 1]}}}
    with pytest.raises(ValidationError):
        ops.configure_quotas(malformed, apply=True)
    with pytest.raises(BusinessException):
        ops.configure_quotas({"revision": 1, "models": {"typo": {"rpm": 1}}}, apply=True)
    SystemConfig.objects.create(config_key=admission.CONFIG_KEY, config_value=malformed)
    assert create(env, key, "another-request").status_code == 503
    assert create(env, key).json()["task_id"] == first.json()["task_id"]
    assert env.external.get(first.json()["status_url"], headers=auth(key)).status_code == 200
    assert not env.external.get(first.json()["status_url"]).is_success
    assert PointTransaction.objects.count() == 1


def test_edge_rejects_before_auth_and_ignores_forwarded_headers(environment, monkeypatch):
    env = environment
    monkeypatch.setenv("HISPEED_EDGE_LIMITS", '{"peer":{"rpm":1,"burst":1}}')
    keys = []
    def deny(_script, _count, name, *_args):
        keys.append(name)
        return 7
    monkeypatch.setattr(edge, "redis_util", SimpleNamespace(client=SimpleNamespace(eval=deny),
                                                           namespaced_key=lambda name: name))
    for ip in ("192.0.2.1", "192.0.2.2"):
        response = env.external.post(API + "/generations", content=b"{", headers={"X-Forwarded-For": ip})
        assert response.status_code == 429 and response.headers["Retry-After"] == "7"
    assert len(set(keys)) == 1 and "192.0." not in keys[0]


@pytest.mark.parametrize("dimension", ["family", "peer"])
def test_cache_failure_preserves_only_authenticated_replay(environment, monkeypatch, dimension):
    env = environment
    _, key = make_app(env, "outage")
    first = create(env, key).json()
    monkeypatch.setenv("HISPEED_EDGE_LIMITS", json.dumps({dimension: {"rpm": 10, "burst": 1}}))
    def disconnected(*args):
        raise RedisConnectionError("offline")
    monkeypatch.setattr(edge, "redis_util", SimpleNamespace(client=SimpleNamespace(eval=disconnected),
                                                           namespaced_key=lambda name: name))
    assert create(env, key, "second-order").status_code == 503
    assert create(env, key).json()["task_id"] == first["task_id"]
    assert env.external.get(first["status_url"], headers=auth(key)).status_code == 200
    assert env.external.get(first["status_url"]).status_code == 401
    assert PointTransaction.objects.count() == 1


def test_chat_limit_is_versioned_and_usage_is_metered_only_from_the_receipt(chat_env):
    env, key, _, _ = chat_env
    now = timezone.now()
    profile = ops.release("chat-fixture")
    rule = {"capability_digest": profile["capability_digest"], "tokens_per_request": 128, "tpm": 128}
    ops.configure_quotas({"revision": 1, "chat": {"chat-fixture": rule}}, apply=True)
    caller = service.authenticate(key["secret"])
    request = chat.ChatRequest(**request_body())
    task = chat.create(caller, request, "chat-paid")
    tick(OpenGeneration.objects.get().task)
    with pytest.raises(BusinessException) as error:
        chat.create(caller, request, "chat-next")
    assert error.value.status_code == 429
    assert chat.create(caller, request, "chat-paid")["task_id"] == task["task_id"]
    rows = list(ops.usage_minutes(now - timedelta(hours=1), now + timedelta(hours=1)))
    assert len(rows) == 1
    report = rows[0]
    assert report["requests"] == report["metered"] == 1
    assert report["total_tokens"] == 6 and report["reserved_tokens"] == 128
    assert "Hello" not in str(report) and key["secret"] not in str(report)
    OpenModelPublication.objects.filter(public_id="chat-fixture").update(active_version=2)
    with pytest.raises(BusinessException) as error:
        chat.create(caller, request, "chat-third")
    assert error.value.status_code == 503
    assert OpenGeneration.objects.count() == 1


def test_stream_revocation_stops_next_cached_page_even_after_settlement(chat_env, monkeypatch):
    env, key, _, frames = chat_env
    caller = service.authenticate(key["secret"])
    chat.create(caller, chat.ChatRequest(**request_body()), "chat-revoke")
    tick(OpenGeneration.objects.get().task)
    reads = []

    def events(task_id, offset):
        reads.append(offset)
        if not offset:
            ops.configure_scope(key["id"], scope(key, mode="invoke", models=["image-v1"]), apply=True)
            return [frames[task_id][0]] * 100
        return [{"choices": [{"index": 0, "delta": {"content": "forbidden-page"}, "finish_reason": "stop"}]}]

    monkeypatch.setattr(chat, "events", events)
    response = env.external.post(API + "/chat/completions", json=request_body(stream=True),
                                 headers={**auth(key), "Idempotency-Key": "chat-revoke"})
    assert reads == [0]
    assert "chat_delivery_unavailable" in response.text
    assert "forbidden-page" not in response.text and "[DONE]" not in response.text


def test_read_only_ticket_cannot_promote_unverified_upload(direct_upload):
    from applications.hidata_backend.hidata_common_backend.src.service import open_upload_service as uploads
    import base64
    env, objects, _ = direct_upload
    _, key = make_app(env, "signed-input")
    data = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")
    ticket = _issue(env, key, data).json()
    row = uploads.File.objects.get(pk=ticket["file_id"])
    objects[row.storage_path] = data
    ops.configure_scope(key["id"], scope(key), apply=True)
    assert env.external.get(ticket["download_url"]).status_code == 403
    with pytest.raises(BusinessException):
        uploads.resolve_input_url(service.authenticate(key["secret"]), ticket["download_url"])
    row.refresh_from_db()
    assert row.status == 0
    ops.configure_scope(key["id"], scope(key, 2, mode="invoke"), apply=True)
    assert env.external.get(ticket["download_url"]).content == data
    ops.configure_scope(key["id"], scope(key, 3), apply=True)
    assert env.external.get(ticket["download_url"]).content == data


def test_per_task_callback_rechecks_model_access_before_delivery(callback_link):
    message = _next_callback(callback_link)
    ops.configure_scope(callback_link.key_id, {"revision": 1, "mode": "invoke", "models": ["image-v1"],
                                             "application": str(callback_link.application_id)}, apply=True)
    hooks.deliver(*message)  # Fixture fails immediately on any outbound attempt.
    callback_link.refresh_from_db()
    assert callbacks.FIELD not in callback_link.snapshot


def test_organization_can_restrict_new_work_without_losing_paid_history(environment):
    env = environment
    path, key = make_app(env, "team")
    accepted = create(env, key).json()
    second = env.publication
    second.pk, second.public_id = None, "allowed-model"
    second.save(force_insert=True)
    ops.configure_quotas({"revision": 1, "organizations": {"team": {
        "members": [env.user.id], "rpm": 10, "allowed_submission_models": ["allowed-model"]}}}, apply=True)
    assert create(env, key, "other-request").status_code == 403
    assert env.client.post(path + "/generations", json=BODY).status_code == 403
    assert create(env, key).json()["task_id"] == accepted["task_id"]
    assert env.external.get(accepted["status_url"], headers=auth(key)).status_code == 200
    assert create(env, key, "allowed-model", {**BODY, "model": "allowed-model"}).status_code == 202


def test_quota_lock_outage_rolls_back_and_suppresses_blind_retries(environment, monkeypatch):
    from django.db import OperationalError
    env = environment
    _, key = make_app(env, "quota-outage")
    def stopped(*args, **kwargs):
        raise OperationalError("artificial database outage")
    monkeypatch.setattr(admission, "_lock", stopped)
    result = env.external.post(API + "/generations", headers=auth(key), json=BODY)
    assert result.status_code == 503 and result.headers["x-should-retry"] == "false"
    assert not result.json()["error"]["retryable"] and "artificial" not in result.text
    assert not OpenGeneration.objects.exists() and not PointTransaction.objects.exists() and not env.sent


def test_misbound_budget_fails_authorization_without_changing_prior_funds(environment):
    env = environment
    _, key = make_app(env, "first")
    _, other = make_app(env, "other")
    accepted = create(env, key)
    OpenApiKey.objects.filter(pk=key["id"]).update(budget=OpenApiKey.objects.get(pk=other["id"]).budget)
    assert env.external.get(accepted.json()["status_url"], headers=auth(key)).status_code == 403
    assert create(env, key).status_code == 403
    assert PointTransaction.objects.count() == 1
