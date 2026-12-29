#!/usr/bin/env bash
# Runs only in a new Unix-socket-only PostgreSQL cluster, outside the application.
set -euo pipefail
cd "$(dirname "$0")/../../.."
source tests/offline.env
python="${PYTHON:-.dev/venv/bin/python}"
work="$(mktemp -d /tmp/app-db.XXXXXXXX)"
cleanup() {
    if [[ -f "$work/data/postmaster.pid" ]]; then
        pg_ctl -D "$work/data" -m fast -w stop
    fi
    "$python" - "$work" <<'PY_CLEAN'
from pathlib import Path
import shutil
import sys
path = Path(sys.argv[1])
assert path.parent == Path("/tmp") and path.name.startswith("app-db.")
assert not (path / "data/postmaster.pid").exists()
shutil.rmtree(path)
PY_CLEAN
}
trap cleanup EXIT
unset PYTHONOPTIMIZE PGHOSTADDR PGSERVICE PGOPTIONS DEV_DATABASE_NAME DEV_DATABASE_USER DEV_DATABASE_HOST DEV_DATABASE_PORT DEV_DATABASE_PASSWORD
export PGHOST="$work" PGPORT=55473 PGUSER=postgres
initdb -D "$work/data" --username=postgres --encoding=UTF8 --locale=C --auth-local=trust --auth-host=reject >/dev/null
pg_ctl -D "$work/data" -l "$work/log" -o "-k $work -c listen_addresses='' -p $PGPORT" -w start
createuser -h "$work" app
createdb -h "$work" -O app app
export DATABASE_HOST="$work" DATABASE_NAME=app DATABASE_PORT="$PGPORT" DATABASE_USER=app DATABASE_PASSWORD=""
export ADMIN_ALLOWED_ACCOUNTS=adm AUTH_SESSIONS_ENABLED=true
export AUTH_SESSION_HASH_SECRET=local-socket-test-session-hash-key-000000
export REFRESH_TOKEN_EXPIRE_DAYS=14 REFRESH_ROTATION_GRACE_SECONDS=10 SMS_AUTH_ENABLED=false
unset APP_ADMIN_ACCOUNT APP_ADMIN_PASSWORD
"$python" - <<'PY'
import os
import secrets
from unittest.mock import patch

from deploy.app.database.bootstrap import align_schema, initialize
from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from django.db import DatabaseError, IntegrityError, connection, transaction
from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
from applications.hidata_backend.hidata_common_backend.src.model.system_model import AdminPermission, SystemConfig
from applications.hidata_backend.shared.providers import hispeed

assert connection.settings_dict["HOST"] == os.environ["PGHOST"]
assert connection.settings_dict["NAME"] == "app"
assert connection.settings_dict["USER"] == "app"
with transaction.atomic(), connection.cursor() as cur:
    cur.execute("CREATE TABLE public.nonempty_guard(id integer)")
    try:
        initialize()
    except RuntimeError as exc:
        assert "empty database" in str(exc)
    else:
        raise AssertionError("accepted a nonempty database")
    transaction.set_rollback(True)

with patch.dict(os.environ, APP_ADMIN_ACCOUNT="not_in_allowlist", APP_ADMIN_PASSWORD=secrets.token_urlsafe(24)):
    try:
        initialize()
    except RuntimeError as exc:
        assert "ADMIN_ALLOWED_ACCOUNTS" in str(exc)
    else:
        raise AssertionError("accepted an unauthorized administrator")

with transaction.atomic(), connection.cursor() as cur:
    initialize()
    provider = AiProvider.objects.get()
    assert provider.code == "hispeed" and provider.config == {"endpoint": hispeed.ENDPOINT}
    assert provider.status == 1 and not AiModel.objects.exists()
    cur.execute("SELECT count(*) FROM hidata_common.users")
    assert cur.fetchone() == (0,)
    cur.execute("SELECT version FROM hidata_common.app_schema_version")
    assert cur.fetchone() == (2,)
    cur.execute("""
        SELECT count(*) FROM pg_catalog.pg_tables
        WHERE schemaname IN ('hidata_ai', 'hidata_common', 'hidata_canvas', 'hidata_manage')
    """)
    assert cur.fetchone() == (52,)
    transaction.set_rollback(True)

admin = dict(account=os.environ["ADMIN_ALLOWED_ACCOUNTS"], password=secrets.token_urlsafe(24))
os.environ.update(APP_ADMIN_ACCOUNT=admin["account"], APP_ADMIN_PASSWORD=admin["password"])
# Start with an existing v1 database, including its original administrator and permissions.
with patch("deploy.app.database.bootstrap.align_schema"), \
        patch("deploy.app.database.bootstrap.initialize_catalog"), patch("builtins.print"):
    initialize()
permission = AdminPermission.objects.create(code="test_v1", name="Test")
old_provider = AiProvider.objects.create(code="legacy", name="旧服务商")
old_model = AiModel.objects.create(provider=old_provider, code="legacy-img", name="旧模型", model_type="image")
unbound = AiModel.objects.create(code="unbound", name="未绑定", model_type="image")
old_route = SystemConfig.objects.create(config_key="model_provider_route.seedance2.0", config_value={"legacy": True})
with transaction.atomic(), connection.cursor() as cur:
    # A DDL conflict partway through the upgrade must roll back the entire migration.
    cur.execute("CREATE TABLE hidata_ai.generation_outbox (id integer)")
    try:
        initialize()
    except DatabaseError as exc:
        assert "generation_outbox" in str(exc) and "already exists" in str(exc)
    else:
        raise AssertionError("ignored a conflicting v1 table")
    cur.execute("SELECT version, to_regclass('hidata_manage.admin_permissions') FROM hidata_common.app_schema_version")
    assert cur.fetchone() == (1, None)
    assert AdminPermission.objects.get(code="test_v1").pk == permission.pk
    assert AiProvider.objects.get(status=1).pk == old_provider.pk
    transaction.set_rollback(True)

os.environ["APP_ADMIN_PASSWORD"] = secrets.token_urlsafe(24)
initialize()
initialize()
assert AiProvider.objects.get(status=1).code == "hispeed" and not AiModel.objects.filter(status=1).exists()
assert AiProvider.objects.get(pk=old_provider.pk).status == 3
assert AiModel.objects.get(pk=old_model.pk, status=3).provider_id == old_provider.pk
assert AiModel.objects.get(pk=unbound.pk).status == 3
assert SystemConfig.objects.get(pk=old_route.pk, status=0).config_value == {"legacy": True}
with transaction.atomic(), connection.cursor() as cur:
    align_schema(cur)
    cur.execute("SELECT version FROM hidata_common.app_schema_version")
    assert cur.fetchone() == (2,)
    assert AdminPermission.objects.get(code="test_v1").pk == permission.pk
    new_permission = AdminPermission.objects.create(code="test_v2", name="Test")
    cur.execute("SELECT id FROM hidata_manage.admin_permissions ORDER BY id")
    assert cur.fetchall() == [(permission.pk,), (new_permission.pk,)]
    cur.execute("SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal")
    assert cur.fetchone() == (9,)
    cur.execute("""
        INSERT INTO hidata_common.showcase_projects
            (owner_user_id, project_type, source_project_key, title, updated_at)
        SELECT id, 'canvas', 'local', 'local', '2001-01-01' FROM hidata_common.users
        RETURNING id, owner_user_id
    """)
    project_id, owner_id = cur.fetchone()
    cur.execute("""
        UPDATE hidata_common.showcase_projects SET title = 'changed'
        WHERE id = %s RETURNING updated_at > '2001-01-01'
    """, [project_id])
    assert cur.fetchone() == (True,)
    cur.execute("""
        INSERT INTO hidata_common.showcase_project_snapshots
            (showcase_project_id, version_no, created_by, snapshot_payload, snapshot_sha256)
        VALUES (%s, 1, %s, '{}', repeat('a', 64)) RETURNING id
    """, [project_id, owner_id])
    snapshot_id, = cur.fetchone()
    try:
        with transaction.atomic():
            cur.execute("UPDATE hidata_common.showcase_project_snapshots SET version_no = 2 WHERE id = %s", [snapshot_id])
    except IntegrityError as exc:
        assert "cannot be modified" in str(exc)
    else:
        raise AssertionError("accepted a change to an immutable snapshot")
    transaction.set_rollback(True)
print("Local v1 upgrade, rollback, idempotence, permission view and trigger checks passed.")

from fastapi import FastAPI
from fastapi.testclient import TestClient
from applications.hidata_backend.hidata_common_backend.src.controller.ai_controller import ai_router
from applications.hidata_backend.hidata_common_backend.src.controller.auth_controller import auth_router
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import UserPointAccount
from applications.hidata_backend.hidata_common_backend.src.service.ai_service import AiService
from applications.hidata_backend.hidata_common_backend.src.service.hispeed_catalog_sync import sync_catalog
from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import access_key
from applications.hidata_backend.hidata_manage_backend.src.controller.users_controller import router as users_router
from applications.hidata_backend.hidata_canvas_backend.src.schema.canvas_schema import CanvasCreateSchema
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_service import CanvasService
from applications.hidata_backend.hidata_canvas_backend.src.model.canvas_model import CanvasRevision
from applications.hidata_backend.hidata_common_backend.src.model.users_model import PhoneIdentity
from applications.hidata_backend.hidata_common_backend.src.schema.phone_auth_schema import PhoneLoginRequest
from applications.hidata_backend.hidata_common_backend.src.service.phone_auth_service import PhoneAuthService

# Exercise the PostgreSQL advisory lock and the upgraded identity/points constraints.
# The verified payload is local to this transaction. No SMS provider is involved.
with transaction.atomic():
    payload = PhoneLoginRequest(phone="13800000001", agreed_to_terms=True, code="123456")
    first = PhoneAuthService.authenticate(payload, client_ip="192.0.2.1")
    assert PhoneAuthService.authenticate(payload, client_ip="192.0.2.2").pk == first.pk
    assert PhoneIdentity.objects.get(phone=payload.phone).user_id == first.pk
    assert first.role == "user" and UserPointAccount.objects.get(user=first).balance == 0
    transaction.set_rollback(True)
assert not PhoneIdentity.objects.filter(phone=payload.phone).exists()
print("Phone identity, repeat login and rollback checks passed.")

from applications.hidata_backend.hidata_common_backend.src.controller.orders_controller import orders_router
from applications.hidata_backend.hidata_common_backend.src.controller.jeepay_controller import jeepay_router
from applications.hidata_backend.hidata_common_backend.src.provider.payment.jeepay import JeepayConfig, sign_fields
from applications.hidata_backend.hidata_common_backend.src.utils.redis_util import redis_util
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
from time import time_ns
import httpx


def local_gateway(endpoint, *, json, **_):
    assert endpoint == "https://gateway.test/api/pay/unifiedOrder" and json["amount"] == 123
    data = dict(mchOrderNo=json["mchOrderNo"], payOrderId="LocalPG", orderState=1,
                payDataType="codeUrl", payData="weixin://wxpay/bizpayurl?pr=offline")
    return httpx.Response(200, request=httpx.Request("POST", endpoint),
                          json={"code": 0, "data": data, "sign": sign_fields(data, checkout.app_secret)})


checkout = JeepayConfig(True, "https://gateway.test", "LocalMerchant", "LocalApp", secrets.token_hex(32),
                         ("WX_NATIVE",), "https://offline.test")
app = FastAPI()
for router in (auth_router, users_router, ai_router, jeepay_router, orders_router):
    app.include_router(router)
with TestClient(app) as client:
    credentials = dict(account="local_member", password=secrets.token_urlsafe(24))
    response = client.post("/api/auth/register", json=credentials)
    assert response.status_code == 200, response.text
    user_id = response.json()["data"]["user"]["id"]
    assert client.get("/api/auth/me").json()["data"]["user"]["id"] == user_id
    assert client.get("/api/admin/users").status_code == 403
    assert UserPointAccount.objects.get(user_id=user_id).balance == 0
    with patch.object(JeepayConfig, "load", return_value=checkout), \
            patch.object(redis_util, "acquire_lock", return_value="offline"), patch.object(redis_util, "release_lock"), \
            patch.object(httpx, "post", side_effect=local_gateway):
        orders = "/api/orders"
        order = client.post(orders, headers={"Idempotency-Key": "pg-verify-payment"},
                            json={"order_type": "point_recharge", "recharge_amount": "1.23"}).json()
        detail = orders + "/" + order["order_no"]
        assert client.get(orders).json()["total"] == 1
        assert client.get(detail).json()["status"] == "pending"
        number = client.post(detail + "/payments", json={"channel": "wechat_pay"}).json()["payment"]["payment_no"]
        now = time_ns() // 1_000_000
        fields = dict(mchNo=checkout.mch_no, appId=checkout.app_id, mchOrderNo=number, payOrderId="LocalPG",
                      wayCode="WX_NATIVE", ifCode="wxpay", amount="123", currency="cny",
                      state="2", reqTime=now, createdAt=now, successTime=now)
        fields["sign"] = sign_fields(fields, checkout.app_secret)
        for _ in range(2):
            assert client.post(orders + "/payments/notify/jeepay", data=fields).content == b"success"
        assert client.get(detail).json()["status"] == "paid"
        assert UserPointAccount.objects.get(user_id=user_id).balance == 123
        assert PointTransaction.objects.filter(user_id=user_id, transaction_type="order_grant").count() == 1
        print("PostgreSQL checkout, read-only history and duplicate payment notification checks passed.")
    assert not AiModel.objects.filter(status=1).exists()
    snapshot = {"items": [{
        "id": "offline-image", "name": "演示模型", "description": "",
        "modality": "image", "task_type": "text_to_image", "defaults": {}, "parameters": {},
        "file_inputs": {"min_files": 0, "max_files": 0, "roles": []},
        "protocols": {"native": {"available": True, "model": "offline-image",
                                 "base_path": "/api/open/v1", "submit_path": "/generations"}},
    }]}
    with patch.object(AiService, "_read_cache", return_value=None), patch.object(AiService, "_write_cache"), \
            patch.object(AiService, "clear_catalog_cache"):
        assert sync_catalog(snapshot) == 1
        current = AiModel.objects.get(status=1)
        assert current.provider.code == "hispeed" and current.model_type == "image"
        assert [p["code"] for p in client.get("/api/ai/providers").json()] == ["hispeed"]
        page = client.get("/api/ai/models", params={"pricing_module": "canvas"}).json()
        assert page["total"] == 1 and page["items"][0]["code"] == current.code
        assert "pricing_config" not in page["items"][0]
        acl = SystemConfig.objects.create(config_key=access_key(current.code), config_value={"is_hidden": True})
        assert sync_catalog({"items": []}) == 0 and not AiModel.objects.filter(status=1).exists()
        assert sync_catalog(snapshot) == 1 and AiModel.objects.get(status=1).pk == current.pk
        assert client.get("/api/ai/models").json()["total"] == 0
        acl.delete()
        assert client.get("/api/ai/models").json()["total"] == 1
    print("Local HiSpeed-only catalog, module visibility, revocation and ACL checks passed.")
    assert client.post("/api/auth/login", json=credentials).status_code == 200
    admin_login = client.post("/api/auth/login", json=admin)
    assert admin_login.status_code == 200
    assert admin_login.json()["data"]["user"]["role"] == "super_admin"
    assert client.get("/api/admin/users").json()["data"]["total"] == 2
    invite = {"account": "inv", "temporary_password": secrets.token_urlsafe(16)}
    created = client.post("/api/admin/users/invite", json=invite)
    assert created.status_code == 200, created.status_code
    invited_id = created.json()["data"]["id"]
    assert UserPointAccount.objects.get(user_id=invited_id).balance == 0
    member = client.post("/api/auth/login", json={"account": "inv", "password": invite["temporary_password"]})
    assert member.status_code == 200 and member.json()["data"]["user"]["role"] == "user"
    assert client.get("/api/admin/users").status_code == 403

with patch.object(CanvasService, "_invalidate_user_list_cache"):
    canvas = CanvasService.create_canvas(user_id=user_id, request_data=CanvasCreateSchema(title="空画布"))
    assert CanvasRevision.objects.get(canvas_id=canvas.id).revision_no == 1
print("Local login, session, role and canvas checks passed.")
PY
