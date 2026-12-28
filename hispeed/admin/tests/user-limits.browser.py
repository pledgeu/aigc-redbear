"""Run against the /admin/ production build with hispeed_ cookies. All requests are local fixtures."""
import os
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

DIST = Path(__file__).resolve().parents[1] / "dist"
ORIGIN = "https://admin.example.test"
LIMITS = "/api/admin/open-platform/users/42/limits"
BASE = dict(account_concurrency=10, application_concurrency=2, submissions_per_minute=60)
CUSTOM = dict(account_concurrency=30, application_concurrency=15, submissions_per_minute=90)


def exercise(browser):
    ctx = browser.new_context(locale="zh-CN", service_workers="block", viewport={"width": 1440, "height": 1000})
    ctx.set_default_timeout(5000)
    ctx.add_cookies([{"url": ORIGIN, "name": "hispeed_csrf_token", "value": "test-csrf"}])
    page = ctx.new_page()
    errors, writes, reads = [], [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    users = [
        dict(id=uid, account=f"hispeed+test{uid}@example.test", username=f"Test {uid}", role="user",
             disabled=uid == 44, points_balance=100, recent_transactions=[])
        for uid in (42, 43, 44)
    ]
    state = dict(revision=3, tier=dict(id="free", name="基础版", **BASE), override=None, effective=BASE)

    def handle(route):
        req = route.request
        path = urlsplit(req.url).path
        if not req.url.startswith(ORIGIN + "/"):
            errors.append("unexpected origin")
            return route.abort()
        if path.startswith("/admin/"):
            relative = path.removeprefix("/admin/")
            asset = DIST / relative if relative.startswith("assets/") else DIST / "index.html"
            assert asset.resolve().is_relative_to(DIST)
            return route.fulfill(path=asset)
        if path == "/api/admin/users":
            data = {"items": users, "total": len(users)}
        elif path in [f"/api/admin/users/{user['id']}" for user in users]:
            data = next(user for user in users if path.endswith(f"/{user['id']}"))
        elif path == LIMITS:
            if req.method == "PUT":
                assert req.headers["x-csrf-token"] == "test-csrf"
                body = req.post_data_json
                writes.append(body)
                if body["revision"] != state["revision"]:
                    return route.fulfill(status=409, json={"success": False, "message": "额度已变更，请重新读取"})
                state.update(revision=state["revision"] + 1, override=body["override"], effective=body["override"] or BASE)
            else:
                assert req.method == "GET"
                reads.append(path)
            data = state
        elif path == "/api/admin/open-platform/users/43/limits" and req.method == "GET":
            return route.fulfill(status=404, json={"success": False})
        else:
            errors.append(path)
            return route.abort()
        route.fulfill(json={"success": True, "data": data})

    page.route("**/*", handle)
    page.goto(ORIGIN + "/admin/users")
    dialog = page.get_by_role("dialog", name="用户详情")
    box = dialog.get_by_role("region", name="并发限制")
    account, app, minute = [box.get_by_label(name, exact=True) for name in ("账号总并发", "每应用并发", "每应用每分钟提交数")]
    save = box.get_by_role("button", name="保存并发限制")
    reset = box.get_by_role("button", name="恢复等级默认")
    close = dialog.get_by_role("button", name="关闭", exact=True)
    page.get_by_role("button", name=users[0]["account"]).click()
    expect(account).to_have_value("10")
    expect(save).to_be_disabled()
    expect(reset).to_have_count(0)
    for value in ("0", "-1", "", "1.5", "10001"):
        account.fill(value)
        expect(save).to_be_disabled()
        expect(box.get_by_role("alert")).to_contain_text("整数")
    account.fill("10")
    app.fill("15")
    expect(save).to_be_disabled()
    expect(box.get_by_role("alert")).to_contain_text("不能超过")
    account.fill("30")
    expect(box).to_contain_text("单个应用最多同时运行 15 个任务，所有应用合计最多 30 个")
    minute.fill("90")
    save.click()
    expect(box.get_by_role("status")).to_contain_text("已保存")
    assert writes == [{"revision": 3, "override": CUSTOM}]
    expect(save).to_be_disabled()
    for width in (1440, 768, 390, 320):
        page.set_viewport_size({"width": width, "height": 900})
        assert box.evaluate("el => el.scrollWidth <= el.clientWidth")
        assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
        if target := os.getenv("HS_TEST_SCREENSHOTS"):
            page.screenshot(path=str(Path(target) / f"admin-limits-{width}.png"))
    page.set_viewport_size({"width": 1440, "height": 1000})
    close.click()
    page.get_by_role("button", name="查看详情").first.click()
    expect(app).to_have_value("15")
    expect(box).to_contain_text("自定义")
    reset.click()
    box.get_by_role("button", name="取消").click()
    assert len(writes) == 1
    state["revision"] += 1
    minute.fill("100")
    save.click()
    expect(box.get_by_role("alert")).to_contain_text("额度已变更")
    expect(save).to_have_count(0)
    box.get_by_role("button", name="重新读取").click()
    expect(minute).to_have_value("90")
    reset.click()
    box.get_by_role("button", name="确认恢复").click()
    expect(box.get_by_role("status")).to_contain_text("已恢复")
    assert writes[-1] == {"revision": 5, "override": None}
    expect(account).to_have_value("10")
    expect(reset).to_have_count(0)
    close.click()
    page.get_by_role("button", name=users[1]["account"]).click()
    expect(box.get_by_role("alert")).to_contain_text("暂不支持")
    expect(save).to_have_count(0)
    close.click()
    page.get_by_role("button", name=users[2]["account"]).click()
    expect(dialog).to_contain_text("已禁用")
    expect(box).to_have_count(0)
    assert len(writes) == len(reads) == 3
    assert not errors, errors
    ctx.close()


with sync_playwright() as pw:
    chrome = pw.chromium.launch(channel="chrome", headless=True)
    exercise(chrome)
    chrome.close()
print("PASS per-user limits, validation, save, conflict, reset, disabled and legacy accounts")
