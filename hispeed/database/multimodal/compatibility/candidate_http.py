"""Run against media-only.patch in a disposable copy. Reuse repository offline HTTP fixtures."""
import pytest

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment as environment, make_app, auth
from applications.hidata_backend.hidata_common_backend.tests.test_open_compat import compat as compat, BASE
from applications.hidata_backend.hidata_common_backend.tests.test_open_media_connections import chain as chain
from applications.hidata_backend.hidata_common_backend.tests.test_hispeed_supplier_runtime import supplier_runtime as supplier_runtime, import_supplier
from applications.hidata_backend.hidata_common_backend.tests.test_hispeed_bug_regressions import owned_file
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenGeneration
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
from applications.hidata_backend.hidata_common_backend.src.service import open_platform_service as api

BASE_API = "/api/open/v1"


def test_media_pilot_settings(monkeypatch):
    assert api._MEDIA_PILOT_UIDS == "all"
    for raw in (" ", ",", "all,1", "ALL", "-1", "1,", "+2", "0,0", "2,,3", "1.0", "03", "３", str(2**63)):
        with pytest.raises(ValueError, match="HISPEED_MEDIA_PILOT_UIDS"):
            api._parse_media_pilot(raw)
    for bad in (True, False, 1.0, "1", -1, 2**63, None):
        with pytest.raises(ValueError):
            api._media_pilot(bad)
    for raw in (None, ""):
        monkeypatch.setattr(api, "_MEDIA_PILOT_UIDS", api._parse_media_pilot(raw))
        assert not api._media_pilot(0) and not api._media_pilot(1)
    monkeypatch.setattr(api, "_MEDIA_PILOT_UIDS", api._parse_media_pilot("0, 2,5"))
    assert api._media_pilot(0) and api._media_pilot(2) and api._media_pilot(5) and not api._media_pilot(1)


@pytest.fixture
def boundary(supplier_runtime, compat):  # noqa: F811 - pytest resolves the imported fixtures by name
    env, manager, calls, state = supplier_runtime
    _, wave, key = compat
    state["cards"].extend([
        {"name": "mixed", "type": "chat", "param_schema": {"attachments": {"type": "upload"}}},
        {"name": "whisper-1", "type": "audio", "param_schema": {"audio": {"type": "upload", "required": True}}},
    ])
    import_supplier(manager)
    calls.clear()
    return env, wave, key, calls


def test_catalog_and_direct_paths(boundary):
    env, wave, key, calls = boundary
    headers = auth(key)
    info = env.external.get(BASE_API + "/models", headers=headers).json()
    ids = {row["id"] for row in info["items"]}
    assert {"mixed", "whisper-1", "test-image", "test-video", "test-audio"} <= ids
    assert not {"mixed", "test-chat"} & {row["id"] for row in info["data"]}
    wave_ids = {row["model_id"] for row in wave.get(BASE + "/models", headers=headers).json()["data"]}
    assert "hispeed/mixed" in wave_ids
    for model in ("test-chat", "qwen3-embedding-8b", "qwen3-reranker-8b"):
        assert model not in ids and "hispeed/" + model not in wave_ids
        assert env.external.get(BASE_API + "/models/" + model, headers=headers).status_code == 404
    path, _ = make_app(env, "web")
    for model, status, wave_status in (("test-chat", 404, 404), ("mixed", 422, 422), ("whisper-1", 422, 422),
                                       ("qwen3-embedding-8b", 422, 404), ("qwen3-reranker-8b", 422, 404)):
        for method in ("/quotes", "/generations"):
            body = {"model": model, "prompt": "hello"}
            assert env.external.post(BASE_API + method, json=body, headers=headers).status_code == status
            assert env.client.post(path + method, json=body).status_code == status
        assert wave.post(BASE + "/hispeed/" + model, json={"prompt": "hello"}, headers=headers).status_code == wave_status
        assert wave.post(BASE + "/model/price", json={"model_id": "hispeed/" + model, "input": {"prompt": "hello"}},
                         headers=headers).status_code == wave_status
        for stream in (True, False):
            result = env.external.post(BASE_API + "/chat/completions", headers=headers, json={
                "model": model, "messages": [{"role": "user", "content": "hello"}], "stream": stream})
            assert result.status_code == 422
    env.wallet.refresh_from_db()
    assert (env.wallet.balance, env.wallet.frozen_balance) == (50, 0)
    assert GenerateTask.objects.count() == PointTransaction.objects.count() == OpenGeneration.objects.count() == 0
    assert not calls


def test_two_owners_in_one_process(boundary, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import UserPointAccount
    from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import create_access_token

    env, wave, pilot_key, calls = boundary
    pilot_id = env.user.pk
    other = User.objects.create(account="other-owner")
    other_wallet = UserPointAccount.objects.create(user=other, balance=50)
    env.client.cookies.set("access_token", create_access_token(other.pk, other.account))
    other_path, other_key = make_app(env, "unlisted-owner")
    monkeypatch.setattr(api, "_MEDIA_PILOT_UIDS", api._parse_media_pilot(f"0,{pilot_id}"))
    assert not api._media_pilot(other.pk)
    body = {"model": "test-chat", "prompt": "hello"}
    for key, limited in ((pilot_key, True), (other_key, False), (pilot_key, True)):
        headers = auth(key)
        r = env.external.get(BASE_API + "/models", headers=headers)
        models = {row["id"]: row for row in r.json()["items"]}
        assert ("test-chat" not in models) == limited
        assert models["mixed"]["file_inputs"]["min_files"] == int(limited)
        assert models["mixed"]["protocols"]["openai_chat"]["available"] != limited
        assert env.external.get(BASE_API + "/models/test-chat", headers=headers).status_code == (404 if limited else 200)
        ids = {m["model_id"] for m in wave.get(BASE + "/models", headers=headers).json()["data"]}
        assert ("hispeed/test-chat" not in ids) == limited
        assert env.external.post(BASE_API + "/quotes", headers=headers, json=body).status_code == (404 if limited else 200)
    assert env.client.post(other_path + "/quotes", json=body).status_code == 200
    spoof = {"user_id": other.pk, "HISPEED_MEDIA_PILOT_UIDS": str(other.pk)}
    assert env.external.post(BASE_API + "/generations", json={**body, "parameters": spoof},
                             headers=auth(pilot_key)).status_code == 404
    assert env.external.post(BASE_API + "/generations", json={**body, **spoof},
                             headers=auth(pilot_key)).status_code == 422
    assert not GenerateTask.objects.exists() and not PointTransaction.objects.exists()
    initial = {**auth(other_key), "Idempotency-Key": "legacy-before-enrollment"}
    old = env.external.post(BASE_API + "/generations", json=body, headers=initial)
    assert old.status_code == 202
    count = len(calls)
    monkeypatch.setattr(api, "_MEDIA_PILOT_UIDS", api._parse_media_pilot("all"))
    replay = env.external.post(BASE_API + "/generations", json=body, headers=initial)
    assert replay.status_code == 202 and replay.json()["task_id"] == old.json()["task_id"]
    assert env.external.post(BASE_API + "/generations", json=body, headers=auth(other_key)).status_code == 404
    assert len(calls) == count and GenerateTask.objects.count() == PointTransaction.objects.count() == 1
    env.wallet.refresh_from_db()
    other_wallet.refresh_from_db()
    assert (env.wallet.balance, env.wallet.frozen_balance) == (50, 0)
    assert (other_wallet.balance, other_wallet.frozen_balance) == (45, 5)


@pytest.mark.parametrize("model,role,kind", [
    ("mixed", "supplier_attachments_image", "image"), ("whisper-1", "supplier_audio", "audio"),
])
def test_media_ownership_and_replay(boundary, model, role, kind):
    env, wave, other_key, calls = boundary
    if model == "mixed":
        from applications.hidata_backend.hidata_common_backend.src.service import open_inference_operations as ops
        pin = ops.release(model)
        rule = {"capability_digest": pin["capability_digest"], "tokens_per_request": 1024, "tpm": 2048}
        ops.configure_quotas({"revision": 1, "chat": {model: rule}}, apply=True)
    path, key = make_app(env, "media-owner")
    record = owned_file(env, path, kind)
    headers = {**auth(key), "Idempotency-Key": "media-only-replay"}
    body = dict(model=model, prompt="hello", input_files=[{"file_id": record.pk, "role": role}])
    assert env.external.post(BASE_API + "/generations", json=body, headers=auth(other_key)).status_code == 404
    assert not calls
    first = env.external.post(BASE_API + "/generations", json=body, headers=headers)
    assert first.status_code == 202, first.text
    second = env.external.post(BASE_API + "/generations", json=body, headers=headers)
    assert first.json()["task_id"] == second.json()["task_id"]
    assert GenerateTask.objects.count() == PointTransaction.objects.count() == OpenGeneration.objects.count() == 1
    if model == "mixed":
        link = OpenGeneration.objects.get()
        assert link.snapshot["release"]["capability_digest"] == pin["capability_digest"]
        assert link.snapshot["admission"]["reserved_tokens"] == 1024
    assert sum(path == "/v1/pricing-estimate" for _, path, _ in calls) == 1
