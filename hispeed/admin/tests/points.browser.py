"""Exercise both built admin forms against isolated FastAPI, PostgreSQL and Redis.

Run with PYTHONPATH set to the HiSpeed backend checkout, and the production
/admin/ build in admin/dist. The legacy switches test one old side at a time.
"""
import argparse
from pathlib import Path
import runpy
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[2]
fixture = runpy.run_path(str(ROOT / "applications/hidata_backend/hidata_common_backend/tests/check_registration_postgres.py"))
ORIGIN = fixture["ORIGIN"]
ADJUST = "/api/admin/billing/point-transactions/adjust"


def exercise(api, _app, args):
    # The test session is held by TestClient. Only expose its CSRF value to the SPA.
    csrf = api.cookies["hispeed_csrf_token"]
    account = "browser_customer"
    receipts, errors = [], []
    simulate_loss = not (args.legacy_page or args.legacy_api)

    def route_request(route):
        req = route.request
        url = urlsplit(req.url)
        if not req.url.startswith(ORIGIN + "/"):
            errors.append("external request")
            return route.abort()
        if url.path.startswith("/admin/"):
            name = url.path.removeprefix("/admin/")
            asset = args.dist / (name if name.startswith("assets/") else "index.html")
            assert asset.resolve().is_relative_to(args.dist.resolve())
            return route.fulfill(path=asset)
        assert url.path.startswith("/api/admin/")
        headers = {k: v for k, v in req.headers.items() if k in ("content-type", "x-csrf-token", "idempotency-key")}
        if req.method != "GET":
            assert req.method == "POST" and url.path in (ADJUST, "/api/admin/users/invite")
            assert headers["x-csrf-token"] == csrf
        result = api.request(req.method, req.url, headers=headers, content=req.post_data_buffer)
        assert result.status_code == 200, (url.path, result.status_code)
        if url.path == ADJUST:
            key = headers.get("idempotency-key")
            assert bool(key) != args.legacy_page
            receipts.append((key, result.json()["data"]["transaction_no"]))
            if simulate_loss and len(receipts) in (1, 3):
                return route.abort("failed")  # Commit has succeeded. Only the response is lost.
        route.fulfill(status=result.status_code, content_type="application/json", body=result.content)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        context = browser.new_context(locale="zh-CN", service_workers="block")
        context.add_cookies([{"url": ORIGIN, "name": "hispeed_csrf_token", "value": csrf}])
        context.route("**/*", route_request)
        page = context.new_page()
        page.set_default_timeout(6500)
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(ORIGIN + "/admin/users")
        page.get_by_role("button", name="邀请用户").click()
        name = page.get_by_placeholder("请输入唯一登录账号")
        create = page.get_by_role("button", name="创建并邀请")
        page.get_by_role("button", name="生成", exact=True).click()
        if not args.legacy_page:
            name.fill("ab")
            expect(create).to_be_disabled()
        name.fill(account)
        create.click()
        page.get_by_role("button", name=account).click()
        dialog = page.get_by_role("dialog", name="用户详情")
        dialog.get_by_placeholder("调整原因（必填）").fill("首次充值")
        submit = page.get_by_role("button", name="确认调整")
        submit.click()
        if simulate_loss:
            expect(dialog.locator(".points-adjust-card [role=alert]")).to_be_visible()
            submit.click()
            expect(dialog.get_by_placeholder("调整原因（必填）")).to_have_value("")
            assert receipts[0] == receipts[1]
        expect(dialog.locator(".user-detail-balance strong")).to_have_text("100")
        page.goto(ORIGIN + "/admin/biz/points")
        page.get_by_role("button", name="手动调整积分").click()
        page.get_by_placeholder("用户账号").fill(account)
        page.get_by_placeholder("如 +500 或 -200").fill("-25")
        submit.click()
        if simulate_loss:
            expect(page.locator(".admin-modal [role=alert]")).to_be_visible()
            submit.click()
        expect(page.locator(".admin-modal")).to_have_count(0)
        expect(page.locator("tbody tr").filter(has_text=account)).to_have_count(2)
        if simulate_loss:
            assert receipts[2] == receipts[3] and receipts[0][0] != receipts[2][0]
        assert not errors, errors
        browser.close()
    txns = api.get("/api/admin/billing/point-transactions", params={"keyword": account}).json()["data"]["items"]
    assert [(row["change"], row["balance"]) for row in txns] == [(-25, 75), (100, 100)]
    print(f"PASS invitation and both adjustment forms, {len(receipts)} requests, 2 ledger entries, balance 75")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=ROOT / "admin/dist")
    versions = parser.add_mutually_exclusive_group()
    versions.add_argument("--legacy-page", action="store_true")
    versions.add_argument("--legacy-api", action="store_true")
    args = parser.parse_args()
    fixture["run"](lambda management, app: exercise(management, app, args))
