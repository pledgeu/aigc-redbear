"""One offline customer journey through the browser, admin, Key and AI APIs.

The mailbox, supplier replies, object bytes and queue delivery are local fixtures.
HTTP auth, OTP consumption, application ownership, pricing, wallet and ledger writes
use the application code with disposable Redis and SQLite.
"""
from django.db import connection

from applications.hidata_backend.hidata_common_backend.tests.test_hispeed_email_registration import (
    MAILBOX, PASSWORD, PROOF, browser, delivered_code, environment, harness, inbox,
    login_headers, redis_server, site,  # noqa: F401
)
from applications.hidata_backend.hidata_common_backend.tests.test_hispeed_supplier_runtime import (
    auth, chain, import_supplier, supplier_runtime, tick,  # noqa: F401
)
from applications.hidata_backend.hidata_common_backend.src.controller.billing_controller import billing_router
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import Order, PointTransaction, UserPointAccount
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
from applications.hidata_backend.hidata_common_backend.src.model.system_model import OperationLog
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User, UserProfile
from applications.hidata_backend.hidata_common_backend.src.service import membership_points_service
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService
from applications.hidata_backend.hidata_common_backend.src.utils import admin_access
from applications.hidata_backend.hidata_common_backend.src.utils.encryption_util import generate_password_hash
from applications.hidata_backend.hidata_manage_backend.src.controller import (
    auth_controller as admin_auth, billing_controller as admin_billing, open_platform_controller as admin_platform,
)

REAL_SYNC = membership_points_service.sync_account
API = "/api/open/v1"
LEDGER = "/api/admin/billing/point-transactions"


def check_wallet(customer, user_id, balance, frozen, consumed):
    account = UserPointAccount.objects.get(user_id=user_id)
    assert (account.balance, account.frozen_balance) == (balance, frozen)
    response = customer.get("/api/billing/points/overview")
    assert response.status_code == 200
    assert response.json() == {"balance": balance, "frozen_balance": frozen, "total_consumed": consumed}


def test_email_to_image_and_video_settlement(site, inbox, supplier_runtime, monkeypatch):
    env, _, calls, _ = supplier_runtime
    with connection.schema_editor() as editor:
        editor.create_model(OperationLog)
        editor.create_model(Order)
    monkeypatch.setattr(membership_points_service, "sync_account", REAL_SYNC)
    monkeypatch.setattr(admin_access, "ADMIN_ACCOUNTS", frozenset({"site_admin"}))
    operator = User.objects.create(account="site_admin", role="admin", password_hash=generate_password_hash("offline-admin"))
    UserProfile.objects.create(user=operator)
    # Use a real login and the normal admin dependencies, not the fixture's privileged test client.
    for router in (billing_router, admin_auth.router, admin_billing.router, admin_platform.router):
        site.include_router(router)
    assert not site.dependency_overrides
    with browser(site) as customer, browser(site) as manager:
        sent = customer.post("/api/auth/email/code", json=PROOF)
        assert sent.status_code == 200 and len(inbox) == 1 and inbox[0].to == [MAILBOX]
        code = delivered_code(inbox)
        assert code not in sent.text
        registration = dict(PROOF, code=code, password=PASSWORD)
        session = customer.post("/api/auth/register", json=registration)
        assert session.status_code == 200
        user = session.json()["data"]["user"]
        assert user["account"] == MAILBOX and user["role"] == "user"
        uid = user["id"]
        assert customer.post("/api/auth/register", json=registration).status_code == 400
        assert customer.post("/api/auth/logout", headers=login_headers(customer)).status_code == 200
        assert customer.get("/api/auth/me").status_code == 401
        login = customer.post("/api/auth/login", json={"account": MAILBOX.upper(), "password": PASSWORD})
        assert login.status_code == 200 and login.json()["data"]["user"]["id"] == uid
        customer.headers.update(login_headers(customer))
        check_wallet(customer, uid, 0, 0, 0)

        adjust = {"account": MAILBOX, "change_amount": 20, "reason": "离线图片与视频计费测试"}
        assert customer.post(LEDGER + "/adjust", json=adjust).status_code == 403
        assert manager.post(LEDGER + "/adjust", json=adjust).status_code == 401
        assert not PointTransaction.objects.filter(user_id=uid).exists()
        admin = manager.post("/api/auth/login", json={"account": operator.account, "password": "offline-admin"})
        assert admin.status_code == 200
        assert manager.get("/api/admin/auth/me").json()["data"]["id"] == operator.id
        manager.headers.update(login_headers(manager))
        credit = manager.post(LEDGER + "/adjust", json=adjust)
        assert credit.status_code == 200 and credit.json()["data"]["balance"] == 20
        audit = OperationLog.objects.get(user=operator, action="points.adjust")
        assert audit.metadata["account"] == MAILBOX and audit.metadata["balance_after"] == 20
        check_wallet(customer, uid, 20, 0, 0)

        import_supplier(manager)
        [app] = customer.get("/api/developers/applications").json()["items"]
        keys = f"/api/developers/applications/{app['id']}/keys"
        issued = customer.post(keys, json={"name": "media-client"})
        assert issued.status_code == 201
        key = issued.json()
        assert key["secret"] not in customer.get(keys).text
        client = env.external
        assert not client.cookies
        models = client.get(API + "/models", headers=auth(key)).json()["items"]
        assert {"test-image", "test-video"} <= {model["id"] for model in models}
        tasks = []
        for index, kind in enumerate(("image", "video")):
            body = {"model": f"test-{kind}", "prompt": "hello", "parameters": {}}
            headers = {**auth(key), "Idempotency-Key": f"email-media-{kind}"}
            quote = client.post(API + "/quotes", json=body, headers=headers)
            assert quote.status_code == 200 and quote.json()["quoted_points"] == 5
            accepted = client.post(API + "/generations", json=body, headers=headers)
            assert accepted.status_code == 202
            task_id = accepted.json()["task_id"]
            tasks.append(task_id)
            task = GenerateTask.objects.get(user_id=uid, task_id=task_id)
            assert task.pk in env.sent
            check_wallet(customer, uid, 15 - 2 * index, 5, 2 * index)
            hold = PointTransaction.objects.get(user_id=uid, related_id=task.pk, transaction_type="task_cost")
            assert hold.change_amount == -5 and hold.metadata["status"] == "frozen"

            GenerateService.execute_task(task.pk)
            task.refresh_from_db()
            if task.status != "success":
                tick(task)
            assert (task.status, task.cost_point) == ("success", 2)
            hold.refresh_from_db()
            assert hold.metadata["status"] == "settled" and hold.metadata["charged_point"] == 2
            check_wallet(customer, uid, 18 - 2 * index, 0, 2 * (index + 1))
            result = client.get(accepted.json()["status_url"], headers=headers).json()
            assert result["status"] == "succeeded" and result["charged_points"] == 2 and result["billing"]["settled"]
            [output] = result["outputs"]
            assert client.get(output["url"], headers=headers).content == b"fixture-" + kind.encode()
            replay = client.post(API + "/generations", json=body, headers=headers)
            assert replay.json()["task_id"] == task_id

        assert len([c for c in calls if c[1] == "/api/v1/model-runtime/invoke"]) == 2
        usage = client.get(API + "/usage", headers=auth(key)).json()
        assert (usage["request_count"], usage["charged_points"]) == (2, 4)
        user_rows = customer.get("/api/billing/point-transactions").json()
        admin_rows = manager.get(LEDGER, params={"keyword": MAILBOX}).json()["data"]
        assert user_rows["total"] == admin_rows["total"] == 5
        assert admin_rows["summary"]["total_consumed"] == 4
        assert {row["task_no"] for row in admin_rows["items"] if row["task_no"]} == set(tasks)
        customer_ledger = {r["transaction_no"]: (r["transaction_type"], r["change_amount"], r["balance_after"])
                           for r in user_rows["items"]}
        assert customer_ledger == {r["transaction_no"]: (r["transaction_type"], r["change"], r["balance"])
                                   for r in admin_rows["items"]}
        assert sorted(customer_ledger.values()) == sorted([
            ("admin_adjust", 20, 20), ("task_cost", -5, 15), ("task_adjustment", 3, 18),
            ("task_cost", -5, 13), ("task_adjustment", 3, 16),
        ])
        assert customer.post(f"{keys}/{key['id']}/revoke").status_code == 200
        assert client.get(API + "/models", headers=auth(key)).status_code == 401
        assert client.post(API + "/generations", json=body, headers=auth(key)).status_code == 401
        check_wallet(customer, uid, 16, 0, 4)
        assert PointTransaction.objects.filter(user_id=uid).count() == 5
