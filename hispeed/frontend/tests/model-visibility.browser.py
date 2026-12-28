"""Run against the standalone frontend/dist using Chrome and a local synthetic API."""
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect, sync_playwright

DIST = Path(__file__).resolve().parents[1] / "dist"
ORIGIN = "https://hispeed.example"
APP = "/api/developers/applications/demo"
VIDEO, IMAGE, AUDIO = "doubao-seedance-2-5-260628", "doubao-seedream-5-5", "doubao-tts-2.0"
MEDIA = {VIDEO, IMAGE, AUDIO, "happywan", "viduq3"}
HIDDEN = re.compile(r"gpt[- ]image|veo[- ]3|gemini|claude|GT Image|overseas|海外版", re.I)
GT = "GT-12345"
PREF = "hidata.developers.ui.v1.7"


def model(name, kind):
    item = dict(id=name, name=name, modality=kind, task_type="text_to_" + kind, defaults={}, parameters={})
    if kind == "text":
        item["protocols"] = {"openai_chat": dict(model=name, available=True, stream=True,
                                                  base_path="/api/open/v1", submit_path="/chat/completions")}
    return item


CATALOG = [
    model("gpt-image-2", "image"), model("veo-3.1", "video"), model("gemini-2.5-pro-tts", "audio"),
    model("claude-sonnet-5", "text"), model("deepseek-v4-pro", "text"), model("viduq3", "video"),
    model("seedance-2-5-overseas", "video"), dict(model("wan-3-0", "video"), name="Wan 海外版"),
    model("happywan", "video"), model(VIDEO, "video"), model(IMAGE, "image"), model(AUDIO, "audio"),
]
TASK = dict(task_id=GT, model="gpt-image-2", status="succeeded", source="api", prompt="日落", parameters={},
            created_at="2026-01-01T00:00:00Z", charged_points=37, quoted_points=40,
            outputs=[dict(file_id=3, type="image", url="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg'/>")])
USAGE = [dict(model="gpt-image-2", request_count=3, charged_points=37),
         dict(model=VIDEO, request_count=1, charged_points=5)]
RESPONSES = {
    "/api/auth/me": {"code": 200, "data": {"user": dict(id=7, role="user", account="demo", username="Demo")}},
    "/api/billing/points/overview": dict(balance=120, frozen_balance=0, total_consumed=42),
    "/api/developers/entitlement": dict(name="默认", application_concurrency=2, account_concurrency=10),
    "/api/developers/applications": {"items": [dict(id="demo", name="示例应用")]},
    "/api/developers/models": {"items": CATALOG},
    APP + "/usage": dict(top_models=USAGE, models=USAGE, charged_points=42, request_count=4, model_count=2),
    APP + "/generations/" + GT: TASK,
    "/api/developers/generations/" + GT + "/context": {"application_id": "demo"},
    "/api/billing/points/consumption": dict(total=1, items=[
        dict(task_id=GT, title="日落", model_name="GT Image 2", status="success", cost_point=37,
             quoted_point=40, created_at=TASK["created_at"]),
    ]),
    "/api/orders": {"items": [], "total": 0},
    "/api/billing/plans": [],
    "/api/referral/personal/coupons": {"success": True, "data": {"items": []}},
    "/api/orders/payments/channels": {"items": ["alipay"]},
    "/api/orders/payments/config/status": {"environment": "production", "mock_enabled": False},
}


def exercise(browser, width):
    favorites = ["gpt-image-2", IMAGE]
    storage = {"origin": ORIGIN, "localStorage": [{"name": PREF, "value": json.dumps({"favorites": favorites})}]}
    context = browser.new_context(locale="zh-CN", service_workers="block", viewport=dict(width=width, height=900),
                                  storage_state={"cookies": [], "origins": [storage]})
    context.set_default_timeout(5000)
    errors = []

    def intercept(route):
        req = route.request
        url = urlsplit(req.url)
        path = url.path
        if req.url.startswith(ORIGIN + "/"):
            if req.method == "GET":
                if not path.startswith("/api/"):
                    asset = DIST / (path[1:] if path.startswith("/assets/") else "index.html")
                    assert asset.resolve().is_relative_to(DIST)
                    return route.fulfill(path=asset)
                if path == APP + "/generations":
                    query = parse_qs(url.query)
                    rows = [TASK] if query.get("model", [TASK["model"]]) == [TASK["model"]] else []
                    return route.fulfill(json={"items": rows, "total": len(rows)})
                if path in RESPONSES:
                    return route.fulfill(json=RESPONSES[path])
            elif req.method == "POST" and path == APP + "/quotes" and req.post_data_json["model"] in MEDIA:
                expiry = datetime.now(UTC) + timedelta(minutes=5)
                return route.fulfill(json={"quoted_points": 9, "expires_at": expiry.isoformat()})
        errors.append((req.method, req.url))
        route.abort()

    context.route("**/*", intercept)
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))

    def check_display():
        assert not errors, errors
        body = page.locator("body")
        labels = body.locator("[title], [alt], [aria-label]").evaluate_all(
            "nodes => nodes.map(n => [n.title, n.alt, n.ariaLabel].join(' ')).join(' ')")
        leak = HIDDEN.search(body.text_content() + labels)
        assert not leak, (page.url, leak.group())

    try:
        page.goto(ORIGIN + "/hispeed/models")
        cards = page.locator(".dev-catalog-card")
        expect(cards.first).to_be_visible()
        check_display()
        expect(cards).to_have_count(len(MEDIA))
        expect(page.locator(".dev-sidebar-check")).to_contain_text("(1)")
        favorites_only = page.get_by_role("checkbox", name=re.compile("仅看已收藏"))
        favorites_only.check()
        expect(cards).to_have_count(1)
        expect(cards).to_contain_text("hispeed/seedream-5.5")
        assert page.evaluate("key => JSON.parse(localStorage.getItem(key)).favorites", PREF) == favorites
        favorites_only.uncheck()
        page.get_by_label("筛选模型").fill("gpt")
        expect(cards).to_have_count(0)
        page.get_by_label("筛选模型").fill("happywan")
        expect(cards).to_have_count(1)

        for path, expected in [("video-generator", VIDEO), ("image-generator?model=gpt-image-2", IMAGE),
                               ("audio-generator", AUDIO), ("video-generator?model=happywan", "happywan")]:
            page.goto(ORIGIN + "/hispeed/" + path)
            expect(page.get_by_label("生成模型", exact=True)).to_have_value(expected)
            expect(page.get_by_text("生成 · 9 积分", exact=True)).to_be_visible()
            check_display()
        page.goto(ORIGIN + "/hispeed/models/gpt-image-2?tab=api")
        expect(page.get_by_text("当前账号无法使用此模型。")).to_be_visible()
        check_display()
        page.goto(ORIGIN + "/hispeed/models/" + VIDEO + "?tab=api")
        expect(page.locator("h1")).to_have_text("hispeed/seedance-2.5")
        expect(page.locator("body")).to_contain_text(VIDEO)
        check_display()

        page.goto(ORIGIN + "/hispeed/docs")
        choices = page.get_by_label("选择接入模型")
        expect(choices).to_be_visible()
        assert set(choices.evaluate("s => [...s.options].map(o => o.value)")) == MEDIA
        check_display()
        page.get_by_label("选择接入协议").select_option("openai_chat")
        expect(choices).to_have_value("deepseek-v4-pro")
        check_display()

        for path, contents in [
            ("/hispeed/dashboard", [GT, "实扣 42 积分", "hispeed/seedance-2.5"]),
            ("/hispeed/history?model=gpt-image-2", [GT, "37"]),
            ("/hispeed/history/" + GT, [GT, "实扣 37 积分"]),
            ("/hispeed/billing", ["42 积分", "4 次预测", VIDEO]),
            ("/payment?tab=consumption", [GT, "37 积分"]),
        ]:
            page.goto(ORIGIN + path)
            for content in contents:
                expect(page.locator("body")).to_contain_text(content)
            expect(page.locator("body")).to_contain_text("其他模型")
            check_display()
            expect(page.locator('a[href*="reuse="]')).to_have_count(0)
        print("PASS", width, "catalog, favorites, search, generators, docs, history and billing")
    finally:
        context.close()


if __name__ == "__main__":
    with sync_playwright() as playwright:
        chrome = playwright.chromium.launch(channel="chrome", headless=True)
        for viewport in (1440, 390):
            exercise(chrome, viewport)
        chrome.close()
