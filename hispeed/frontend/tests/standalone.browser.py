"""Exercise the built standalone apps with an isolated, same-origin synthetic API.

Build frontend and admin with VITE_HISPEED_COOKIE_PREFIX=hispeed_ and admin
with VITE_HISPEED_ADMIN_BASE=/admin/ first. Requires Playwright and Chrome.
No request is forwarded to the network.
"""
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
ORIGIN = "https://hispeed.example"
USER = {"id": 7, "role": "user", "account": "guest01", "username": "Guest", "status": 1}
TIER = {"id": "base", "name": "默认", "application_concurrency": 2,
        "account_concurrency": 10, "submissions_per_minute": 60}


def exercise(browser, sms, email=False, choose_sms=False):
    context = browser.new_context(locale="zh-CN", service_workers="block")
    context.set_default_timeout(5000)
    context.add_cookies([{"url": ORIGIN, "name": name, "value": value} for name, value in
                         (("csrf_token", "shared"), ("hispeed_csrf_token", "standalone"))])
    page = context.new_page()
    errors, actions = [], []
    user = USER.copy()
    limits = TIER.copy()
    page.on("pageerror", lambda error: errors.append(str(error)))

    def route_request(route):
        req = route.request
        path = urlsplit(req.url).path
        if not req.url.startswith(ORIGIN + "/"):
            errors.append("unexpected origin")
            return route.abort()
        if not path.startswith("/api/"):
            admin = path.startswith("/admin/")
            base = ROOT / ("admin" if admin else "frontend") / "dist"
            relative = path.removeprefix("/admin/" if admin else "/")
            asset = base / relative if relative.startswith(("assets/", "legal/")) else base / "index.html"
            assert asset.resolve().is_relative_to(base.resolve())
            return route.fulfill(path=asset)
        if req.method != "GET":
            assert req.headers.get("x-csrf-token") == "standalone"
            actions.append((path, req.post_data_json))
        if path == "/api/auth/register" or path == "/api/auth/login":
            return route.fulfill(json={"code": 200, "success": True,
                                       "data": {"authenticated": True, "user": user}})
        if path.startswith("/api/admin/"):
            policy = {"revision": 1, "default_tier": "base", "tiers": [TIER]}
            return route.fulfill(json={"success": True, "code": 200,
                                       "data": policy if path.endswith("/operations") else {"items": [], "total": 0}})
        responses = {
            "/api/auth/sms/config": {"success": True, "data": {"enabled": sms, "email_registration": email,
                                                             "account_registration": not (sms or email)}},
            "/api/auth/email/code": {"success": True, "data": {"retry_after": 60, "expires_in": 600}},
            "/api/auth/sms/challenge": {"success": True, "data": {"challenge_id": "a" * 32, "left": 1,
                                                                   "right": 3, "operator": "+", "expires_in": 60}},
            "/api/auth/sms/code": {"success": True, "data": {"retry_after": 60, "expires_in": 300}},
            "/api/auth/me": {"success": True, "code": 200, "data": {"user": user}},
            "/api/billing/points/overview": {"balance": 120, "frozen_balance": 0, "total_consumed": 55},
            "/api/developers/entitlement": limits,
            "/api/developers/applications": {"items": [{"id": "app1", "name": "默认应用"}]},
            "/api/developers/models": {"items": []},
            "/api/developers/applications/app1/keys": ({"items": [], "capabilities": {"spend_limits": True}}
                                                      if req.method == "GET" else {"secret": "fixture-secret"}),
            "/api/developers/applications/app1/usage": {"top_models": [], "charged_points": 1, "request_count": 1},
            "/api/developers/applications/app1/webhook": {"enabled": False, "url": None},
            "/api/orders": {"items": [], "total": 0},
            "/api/billing/plans": [],
            "/api/referral/personal/coupons": {"success": True, "data": {"items": []}},
            "/api/orders/payments/channels": {"items": ["alipay", "wechat_pay"]},
            "/api/orders/payments/config/status": {"environment": "production", "mock_enabled": False,
                                                   "sandbox_enabled": False},
        }
        if path not in responses:
            errors.append(path)
            return route.abort()
        return route.fulfill(json=responses[path])

    context.route("**/*", route_request)
    try:
        page.goto(ORIGIN + "/register?redirect=/hispeed/accesskey")
        expect(page.locator("h1")).to_have_text("创建 HiSpeed 账号")
        expect(page.locator(".subtitle")).to_contain_text("主站用户请重新注册，积分余额和 API Key 不通用")
        assert page.get_by_text("《用户协议》").get_attribute("href") == "/legal/terms.html"
        assert page.get_by_text("《隐私政策》").get_attribute("href") == "/legal/privacy.html"
        for doc in ("terms", "privacy"):
            assert (ROOT / "frontend/dist/legal" / (doc + ".html")).is_file()
        use_email = email and not choose_sms
        if email:
            expect(page.locator('[type="email"]')).to_be_visible()
            expect(page.locator('[type="tel"]')).to_have_count(0)
            if choose_sms:
                page.get_by_role("button", name="手机号注册").click()
        if use_email:
            user["account"] = "guest+demo@example.org"
            page.locator('[type="email"]').fill("Guest+Demo@Example.org")
            page.get_by_role("button", name="获取验证码").click()
            expect(page.get_by_role("alert")).to_contain_text("请先阅读")
            assert not actions
        else:
            page.locator('[autocomplete="username"]').fill(user["account"])
        for field in page.locator('[type="password"]').all():
            field.fill("synthetic password")
        page.locator("#agree").check()
        expected = {"account": user["account"], "password": "synthetic password"}
        if use_email:
            page.get_by_role("button", name="获取验证码").click()
            expect(page.get_by_role("status")).to_contain_text("10 分钟内有效")
            assert actions == [("/api/auth/email/code", {"email": user["account"], "agreed_to_terms": True})]
            expect(page.locator(".code button")).to_be_disabled()
            for width in (320, 390, 1440):
                page.set_viewport_size({"width": width, "height": 900})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            if sms:
                page.get_by_role("button", name="手机号注册").click()
                expect(page.locator(".code button")).to_be_enabled()
                page.get_by_role("button", name="邮箱注册").click()
                expect(page.locator(".code button")).to_be_disabled()
                page.locator('[type="email"]').fill(user["account"])
            page.locator("#email-code").fill("012345")
            page.locator('[type="password"]').first.fill("synthetic password")
            page.locator('[type="password"]').last.fill("different")
            page.get_by_role("button", name="注册并登录").click()
            expect(page.get_by_role("alert")).to_contain_text("两次输入的密码不一致")
            assert len(actions) == 1
            page.locator('[type="password"]').last.fill("synthetic password")
            expected = {"email": user["account"], "code": "012345",
                        "password": "synthetic password", "agreed_to_terms": True}
        elif sms:
            page.locator('[type="tel"]').fill("13800000000")
            page.get_by_role("button", name="获取验证码").click()
            page.locator("dialog input").fill("4")
            page.get_by_role("button", name="验证并发送").click()
            page.locator("#sms-code").fill("012345")
            expected.update(phone="13800000000", code="012345", agreed_to_terms=True)
        else:
            expect(page.locator('[type="tel"]')).to_have_count(0)
        page.get_by_role("button", name="注册并登录").click()
        page.wait_for_url(ORIGIN + "/hispeed/accesskey")
        assert actions[-1] == ("/api/auth/register", expected)
        if use_email:
            page.goto(ORIGIN + "/login?redirect=/hispeed/accesskey")
            expect(page.get_by_label("邮箱或账号" if not sms else "邮箱、账号或手机号", exact=True)).to_be_visible()
            page.locator('[autocomplete="username"]').fill(user["account"])
            page.locator('[autocomplete="current-password"]').fill("synthetic password")
            page.get_by_role("button", name="登录", exact=True).click()
            page.wait_for_url(ORIGIN + "/hispeed/accesskey")
            assert actions[-1] == ("/api/auth/login", {"account": user["account"], "password": "synthetic password"})
        expect(page.locator('[href*="/admin/"]')).to_have_count(0)
        page.get_by_role("button", name="创建 API 密钥").first.click()
        page.get_by_placeholder("例如 production-service").fill("test")
        page.get_by_role("dialog").get_by_role("button", name="创建 API 密钥").click()
        expect(page.get_by_label("一次性完整密钥")).to_have_value("fixture-secret")
        assert actions[-1] == ("/api/developers/applications/app1/keys", {"name": "test", "spend_limit_cny": None})
        page.get_by_role("button", name="已保存，关闭").click()
        assert "fixture-secret" not in page.evaluate("JSON.stringify([localStorage,sessionStorage])")
        page.locator(".dev-accordion-trigger").filter(has_text="Base URL").click()
        expect(page.get_by_label("接入 Base URL")).to_have_value(ORIGIN + "/api/open/v1")
        # Admin limits can change while this console remains open.
        menu = page.get_by_label("账户与空间菜单")
        panel = page.locator(".dev-ws-account-menu")
        menu.click()
        expect(panel).to_contain_text("账号并发 10 · 应用并发 2")
        menu.click()
        limits.update(custom_limits=True, account_concurrency=7, application_concurrency=3)
        menu.click()
        expect(panel).to_contain_text("当前使用单独设置的额度")
        expect(panel).to_contain_text("账号并发 7 · 应用并发 3")
        menu.click()
        page.goto(ORIGIN + "/payment?tab=recharge")
        expect(page.get_by_role("button", name="确认并充值")).to_be_enabled()
        for method in ("支付宝", "微信支付"):
            expect(page.get_by_role("button", name=method, exact=True)).to_be_enabled()
        user["role"] = "admin"
        page.goto(ORIGIN + "/login?redirect=/admin/ai/open-platform")
        page.locator('[autocomplete="username"]').fill("guest01")
        page.locator('[autocomplete="current-password"]').fill("synthetic password")
        page.get_by_role("button", name="登录", exact=True).click()
        page.wait_for_url(ORIGIN + "/admin/ai/open-platform")
        expect(page.locator(".open-management")).to_be_visible()
        page.get_by_role("button", name="保存等级额度").click()
        expect(page.get_by_text("等级额度已保存")).to_be_visible()
        assert actions[-1][0] == "/api/admin/open-platform/operations"
        page.goto(ORIGIN + "/hispeed/accesskey")
        expect(page.locator('.dev-footer-col a[href$="/admin/ai/open-platform"]')).to_have_count(1)
        assert not errors, errors
        print("PASS", "email" if use_email else "SMS" if sms else "password",
              "registration, key, checkout, admin, isolated CSRF", {"sms": sms, "email": email})
    finally:
        context.close()


if __name__ == "__main__":
    with sync_playwright() as playwright:
        chrome = playwright.chromium.launch(channel="chrome", headless=True)
        for active in (True, False):
            exercise(chrome, active)
            exercise(chrome, active, email=True)
        exercise(chrome, True, email=True, choose_sms=True)
        chrome.close()
