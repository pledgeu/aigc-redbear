"""Submission quotas use accepted public tasks and preserve safe idempotent retries."""
from datetime import timedelta

from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment, make_app, auth
from applications.hidata_backend.hidata_common_backend.src.config.settings import settings
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenGeneration
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction


URL = "/api/open/v1/generations"
BODY = {"model": "image-v1", "prompt": "a cup"}


def submit(env, key, token, body=None):
    return env.external.post(URL, headers={**auth(key), "Idempotency-Key": token}, json=body or BODY)


def test_app_concurrency_is_shared_by_keys_and_replay_is_free(environment, monkeypatch):
    env = environment
    monkeypatch.setattr(settings, "OPEN_PLATFORM_APPLICATION_CONCURRENCY", 1)
    path, key = make_app(env, "first")
    accepted = submit(env, key, "request-first")
    assert accepted.status_code == 202, accepted.text
    second_key = env.client.post(path + "/keys", json={"name": "second"}).json()
    rejected = submit(env, second_key, "request-second")
    assert rejected.status_code == 429, rejected.text
    assert rejected.headers["Retry-After"] == "5"
    assert OpenGeneration.objects.count() == PointTransaction.objects.count() == len(env.sent) == 1
    env.publication.enabled = False
    env.publication.save()
    replay = submit(env, second_key, "request-first")
    assert replay.status_code == 202, replay.text
    assert replay.json()["task_id"] == accepted.json()["task_id"]
    assert PointTransaction.objects.count() == 1


def test_account_concurrency_cannot_be_bypassed_with_new_application(environment, monkeypatch):
    env = environment
    monkeypatch.setattr(settings, "OPEN_PLATFORM_ACCOUNT_CONCURRENCY", 1)
    _, first = make_app(env, "first")
    _, second = make_app(env, "second")
    accepted = submit(env, first, "request-first")
    assert accepted.status_code == 202, accepted.text
    rejected = submit(env, second, "request-second")
    assert rejected.status_code == 429, rejected.text
    assert OpenGeneration.objects.count() == 1
    GenerateTask.objects.update(status="success")
    retry = submit(env, second, "request-second")
    assert retry.status_code == 202, retry.text
    assert OpenGeneration.objects.count() == 2


def test_request_window_counts_only_accepted_tasks(environment, monkeypatch):
    env = environment
    monkeypatch.setattr(settings, "OPEN_PLATFORM_SUBMISSIONS_PER_MINUTE", 1)
    monkeypatch.setattr(settings, "OPEN_PLATFORM_APPLICATION_CONCURRENCY", 10)
    _, key = make_app(env, "first")
    budget = submit(env, key, "request-first", {**BODY, "max_points": 0})
    assert budget.status_code == 409, budget.text
    assert OpenGeneration.objects.count() == 0
    accepted = submit(env, key, "request-first")
    assert accepted.status_code == 202, accepted.text
    GenerateTask.objects.update(status="success")
    rejected = submit(env, key, "request-second")
    assert rejected.status_code == 429, rejected.text
    assert 1 <= int(rejected.headers["Retry-After"]) <= 60
    assert PointTransaction.objects.count() == 1
    GenerateTask.objects.update(created_at=timezone.now() - timedelta(seconds=61))
    assert submit(env, key, "request-second").status_code == 202
    assert PointTransaction.objects.count() == 2


def test_invalid_limit_fails_before_freezing(environment, monkeypatch):
    env = environment
    monkeypatch.setattr(settings, "OPEN_PLATFORM_APPLICATION_CONCURRENCY", 0)
    _, key = make_app(env, "first")
    rejected = submit(env, key, "request-first")
    assert rejected.status_code == 503, rejected.text
    assert rejected.json()["error"]["retryable"] is True
    assert not OpenGeneration.objects.exists()
    assert not GenerateTask.objects.exists()
    assert not PointTransaction.objects.exists()
