"""Per-account limits through admin HTTP, playground sessions and API Keys."""
import pytest
from django.db import connection
from fastapi import FastAPI
from fastapi.testclient import TestClient

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import (
    auth, environment, make_app,  # noqa: F401
)
from applications.hidata_backend.hidata_common_backend.src.middleware.security import SecurityMiddleware
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
from applications.hidata_backend.hidata_common_backend.src.model.system_model import OperationLog, SystemConfig
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.service import open_platform_operations as ops
from applications.hidata_backend.hidata_common_backend.src.utils import admin_access
from applications.hidata_backend.hidata_common_backend.src.utils.auth_cookie import ACCESS_COOKIE, CSRF_COOKIE
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException, business_exception_handler
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import create_access_token
from applications.hidata_backend.hidata_manage_backend.src.controller import open_platform_controller as admin
from applications.hidata_backend.hidata_manage_backend.src.service.system_service import SystemManageService


USER = "/api/admin/open-platform/users"
PUBLIC = "/api/open/v1/generations"
BODY = {"model": "image-v1", "prompt": "clouds"}


def limits(app, account, rpm=60):
    return {"application_concurrency": app, "account_concurrency": account, "submissions_per_minute": rpm}


def login(client, user):
    client.cookies.set(ACCESS_COOKIE, create_access_token(user.id, user.account))
    client.cookies.set(CSRF_COOKIE, "test-csrf")
    client.headers["X-CSRF-Token"] = "test-csrf"


@pytest.fixture
def operator(environment, monkeypatch):
    with connection.schema_editor() as editor:
        editor.create_model(OperationLog)
    manager = User.objects.create(account="manager", role="admin")
    monkeypatch.setattr(admin_access, "ADMIN_ACCOUNTS", {manager.account})
    app = FastAPI()
    app.add_middleware(SecurityMiddleware)
    app.add_exception_handler(BusinessException, business_exception_handler)
    app.include_router(admin.router)
    login(environment.client, environment.user)
    with TestClient(app) as client:
        login(client, manager)
        yield client


def test_independent_limits_share_playground_key_and_account_windows(environment, operator):
    env = environment
    path = f"{USER}/{env.user.id}/limits"
    first, key = make_app(env, "first")
    _, sibling = make_app(env, "sibling")
    start = operator.get(path).json()["data"]
    assert start["override"] is None and start["revision"] == 0
    other = User.objects.create(account="unrelated")
    original = ops.entitlement(other.id)

    def save(revision, value):
        response = operator.put(path, json={"revision": revision, "override": value})
        assert response.status_code == 200, response.text
        return response.json()["data"]

    def submit(secret, token):
        return env.external.post(PUBLIC, json=BODY, headers={**auth(secret), "Idempotency-Key": token})

    custom = limits(1, 2)
    state = save(0, custom)
    assert state == {**start, "revision": 1, "override": custom, "effective": custom}
    assert ops.entitlement(other.id) == original
    assert operator.get(path).json()["data"] == state
    console = env.client.get("/api/developers/entitlement").json()
    assert all(console[k] == v for k, v in custom.items()) and console["custom_limits"]

    web = env.client.post(first + "/generations", json=BODY, headers={"Idempotency-Key": "web-browser"})
    assert web.status_code == 202 and web.json()["source"] == "playground", web.text
    rejected = submit(key, "api-first")
    assert rejected.status_code == 429 and rejected.headers["Retry-After"] == "5"
    assert submit(sibling, "api-second").status_code == 202
    save(1, limits(2, 2))
    # The new application cap allows the request but the owner's two slots are occupied.
    assert submit(key, "api-first").status_code == 429
    assert PointTransaction.objects.count() == len(env.sent) == 2
    save(2, limits(2, 3))
    accepted = submit(key, "api-first")
    assert accepted.status_code == 202
    save(3, limits(1, 1, 1))
    assert submit(key, "api-first").json()["task_id"] == accepted.json()["task_id"]
    assert GenerateTask.objects.filter(status="pending").count() == 3
    assert PointTransaction.objects.count() == len(env.sent) == 3
    GenerateTask.objects.update(status="success")
    assert submit(key, "after-completion").status_code == 429  # per-minute limit, no active tasks
    assert save(4, None) == {**start, "revision": 5}
    assert submit(key, "after-completion").status_code == 202
    assert PointTransaction.objects.count() == len(env.sent) == 4
    assert ops.entitlement(other.id) == original
    assert [row.metadata["after"]["revision"] for row in OperationLog.objects.filter(
        action="open_platform.user.limits", resource_id=str(env.user.id)).order_by("id")] == [1, 2, 3, 4, 5]


def test_restore_follows_latest_tier_without_modifying_it(environment, operator):
    uid = environment.user.id
    path = f"{USER}/{uid}"
    payload = {"revision": 0, "override": limits(4, 8, 100)}
    assert operator.put(path + "/limits", json=payload).status_code == 200
    assert operator.put(path + "/limits", json=payload).status_code == 409
    new = {"id": "pro", "name": "Pro", **limits(5, 9, 150)}
    original = ops.policy()
    original.tiers.append(ops.Tier(**new))
    ops.save_policy(original)
    assigned = operator.put(path + "/tier", json={"tier": "pro"}).json()["data"]
    assert assigned == operator.get(path + "/tier").json()["data"]
    assert assigned["id"] == "pro" and assigned["account_concurrency"] == 8 and assigned["custom_limits"]
    restored = operator.put(path + "/limits", json={"revision": 1, "override": None}).json()["data"]
    assert restored["effective"] == limits(5, 9, 150) and restored["tier"] == new
    assert not ops.entitlement(uid)["custom_limits"]
    assert operator.put(path + "/limits", json=payload).status_code == 409
    assert not SystemConfig.objects.filter(config_key__startswith=ops.USER_LIMITS_PREFIX, is_public=True).exists()
    assert not any(c["key"].startswith(ops.USER_LIMITS_PREFIX) for c in SystemManageService.list_configs())
    with pytest.raises(BusinessException):
        SystemManageService.save_config(f"{ops.USER_LIMITS_PREFIX}{uid}", "invalid")


def test_limits_require_active_user_admin_csrf_and_strict_bounds(environment, operator):
    path = f"{USER}/{environment.user.id}/limits"
    payload = {"revision": 0, "override": limits(1, 1)}
    with TestClient(operator.app) as other:
        assert other.get(path).status_code == other.put(path, json=payload).status_code == 401
        login(other, environment.user)
        assert other.get(path).status_code == other.put(path, json=payload).status_code == 403
    assert operator.put(path, json=payload, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    disabled = User.objects.create(account="disabled", status=2)
    for uid in (disabled.id, disabled.id + 1):
        endpoint = f"{USER}/{uid}/limits"
        assert operator.get(endpoint).status_code == operator.put(endpoint, json=payload).status_code == 404
    for bad in ({"revision": 0}, {"override": None}, {**payload, "revision": True}, {**payload, "tier": "silver"}):
        assert operator.put(path, json=bad).status_code == 422
    for bad in (limits(1, 0), limits(3, 2), limits(1, 10001), limits(True, 1), limits(1, 1, 1.1),
                {"account_concurrency": 2}, {**limits(1, 1), "extra": True}):
        assert operator.put(path, json={**payload, "override": bad}).status_code == 422
    assert not OperationLog.objects.exists() and not SystemConfig.objects.exists()
    assert operator.put(path, json={**payload, "override": limits(10000, 10000, 10000)}).status_code == 200


def test_limit_audit_failure_rolls_back(environment, operator, monkeypatch):
    def fail(*args, **kwargs):
        raise BusinessException("audit unavailable", 503)

    monkeypatch.setattr(admin, "record_admin_audit", fail)
    path = f"{USER}/{environment.user.id}/limits"
    assert operator.put(path, json={"revision": 0, "override": limits(2, 2)}).status_code == 503
    assert operator.get(path).json()["data"]["revision"] == 0
    assert not SystemConfig.objects.exists()
