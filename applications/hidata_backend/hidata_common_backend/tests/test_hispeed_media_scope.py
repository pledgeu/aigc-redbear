"""HiSpeed serves media; language models remain discoverable external entries."""
from unittest.mock import Mock
import json

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment, make_app, auth
from applications.hidata_backend.hidata_common_backend.tests.test_open_compat import compat, BASE
from applications.hidata_backend.hidata_common_backend.tests.test_hispeed_bug_regressions import native, historical_text_task
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenGeneration
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService


def test_text_is_discoverable_but_never_quoted_or_billed_by_native_or_compat(compat, monkeypatch):
    env, client, key = compat
    row = native(env, "text_to_text", "text")
    path, _ = make_app(env, "browser")
    quote = Mock(side_effect=AssertionError("Text must not reach pricing"))
    monkeypatch.setattr(GenerateService, "_quote_prepared_request", quote)
    assert row.public_id in {m["id"] for m in env.client.get("/api/developers/models").json()["items"]}
    assert "hispeed/" + row.public_id not in {m["model_id"] for m in client.get(BASE + "/models", headers=auth(key)).json()["data"]}
    body = {"model": row.public_id, "prompt": "hello"}
    responses = [env.external.post("/api/open/v1/" + action, json=body, headers=auth(key))
                 for action in ("quotes", "generations")]
    responses += [env.client.post(path + "/" + action, json=body) for action in ("quotes", "generations")]
    responses += [client.post(BASE + "/model/price", json={"model_id": "hispeed/"+row.public_id, "input": {"prompt": "hello"}}, headers=auth(key)),
                  client.post(BASE + "/hispeed/"+row.public_id, json={"prompt": "hello"}, headers=auth(key))]
    for response in responses:
        assert response.status_code == 422, response.text
        assert response.json()["error"]["code"] == "text_models_external"
        assert "https://openhirouter.com" in response.text
    quote.assert_not_called()
    assert not GenerateTask.objects.exists()
    assert not OpenGeneration.objects.exists()
    assert not PointTransaction.objects.exists()
    env.wallet.refresh_from_db()
    assert (env.wallet.balance, env.wallet.frozen_balance) == (50, 0)


def test_previously_accepted_text_task_can_replay_without_creating_a_new_job(environment):
    from applications.hidata_backend.hidata_common_backend.src.service import open_platform_service as platform
    from applications.hidata_backend.hidata_common_backend.src.schema.open_platform_schema import GenerationRequest
    env = environment
    row = native(env, "text_to_text", "text")
    _, key = make_app(env, "legacy-client")
    task = historical_text_task(env, row, key)
    body = GenerationRequest(model=row.public_id, prompt=task.prompt)
    link = OpenGeneration.objects.get(task=task)
    link.idempotency_digest = platform._digest("legacy-request-key")
    link.request_hash = platform._digest(json.dumps(body.model_dump(exclude={"input_files"}),
        sort_keys=True, ensure_ascii=False, separators=(",", ":")))
    link.save(update_fields=["idempotency_digest", "request_hash"])
    response = env.external.post("/api/open/v1/generations", json=body.model_dump(),
        headers={**auth(key), "Idempotency-Key": "legacy-request-key"})
    assert response.status_code == 202, response.text
    assert response.json()["task_id"] == task.task_id
    assert GenerateTask.objects.count() == OpenGeneration.objects.count() == 1
    assert not PointTransaction.objects.exists()
