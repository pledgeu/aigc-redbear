"""Offline regression against frontend/dist. Requires Playwright, Chrome and FFmpeg."""
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

DIST = Path(__file__).resolve().parents[1] / "dist"
ORIGIN = "https://hispeed.example"
HISTORY = ORIGIN + "/hispeed/history"
APP = "/api/developers/applications/demo"
MODEL = "doubao-seedance-2-5-260628"
PAIR, SINGLE = "GT" + "1" * 32, "GT" + "2" * 32


def task(key):
    url = f"{APP}/generations/{key}/outputs/"
    outputs = [dict(file_id=1, type="video", url=url + "1")]
    if key == PAIR:
        outputs.append(dict(file_id=2, type="image", url=url + "2"))
    return dict(task_id=key, model=MODEL, status="succeeded", source="api", prompt="测试",
                parameters=dict(return_last_frame=key == PAIR, ratio="9:16"), outputs=outputs,
                created_at="2026-01-01T00:00:00Z", charged_points=5, quoted_points=5)


def exercise(browser, movie, still):
    pair, single = task(PAIR), task(SINGLE)
    videos = {row["outputs"][0]["url"] for row in (pair, single)}
    image = pair["outputs"][1]["url"]
    responses = {
        "/api/auth/me": {"code": 200, "data": {"user": dict(id=7, role="user", account="demo", username="Demo")}},
        "/api/billing/points/overview": dict(balance=120, frozen_balance=0, total_consumed=10),
        "/api/developers/entitlement": dict(name="默认", application_concurrency=2, account_concurrency=10),
        "/api/developers/applications": {"items": [dict(id="demo", name="示例应用")]},
        "/api/developers/models": {"items": [dict(id=MODEL, name=MODEL, modality="video",
                                                 task_type="text_to_video", defaults={}, parameters={})]},
        APP + "/usage": dict(top_models=[], charged_points=10, request_count=2),
        APP + "/generations": dict(items=[pair, single], total=2),
    }
    for row in (pair, single):
        key = row["task_id"]
        responses[f"/api/developers/generations/{key}/context"] = {"application_id": "demo"}
        responses[f"{APP}/generations/{key}"] = row
    errors, video_requests = [], []
    deny_video = False

    def intercept(route):
        req = route.request
        path = urlsplit(req.url).path
        if req.method == "GET" and req.url.startswith(ORIGIN + "/"):
            if not path.startswith("/api/"):
                asset = DIST / (path[1:] if path.startswith("/assets/") else "index.html")
                assert asset.resolve().is_relative_to(DIST)
                return route.fulfill(path=asset)
            if path in responses:
                return route.fulfill(json=responses[path])
            if path == image:
                return route.fulfill(path=still)
            if path in videos:
                video_requests.append(path)
                if deny_video:
                    return route.fulfill(status=403, body="Forbidden")
                return route.fulfill(path=movie)
        if req.method == "POST" and req.url == ORIGIN + APP + "/quotes":
            expiry = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
            return route.fulfill(json=dict(quoted_points=10, expires_at=expiry))
        errors.append((req.method, req.url))
        route.abort()

    context = browser.new_context(locale="zh-CN", service_workers="block", viewport=dict(width=1242, height=812))
    context.set_default_timeout(5000)
    context.route("**/*", intercept)
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append(str(error)))
    video = page.locator(".dev-outputs figure video")
    captions = page.locator(".dev-outputs figcaption")

    def check_preview():
        expect(video).to_be_visible()
        page.wait_for_function(
            """v => v.readyState >= 2 ||
                [...document.querySelectorAll('.dev-outputs img')].some(i => i.naturalWidth && i.src === v.poster)""",
            arg=video.element_handle(),
        )
        assert video.evaluate("v => v.paused && v.currentTime === 0 && !v.error")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert captions.evaluate_all("nodes => nodes.every(n => n.scrollWidth <= n.clientWidth)")

    def positions():
        return captions.evaluate_all("nodes => nodes.map(n => Math.round(n.getBoundingClientRect().top + scrollY))")

    try:
        page.goto(HISTORY + "/" + PAIR)
        page.wait_for_function("() => document.querySelector('.dev-outputs figure img')?.naturalWidth > 0")
        before = positions()
        assert len(before) == 2 and abs(before[0] - before[1]) <= 1, before
        check_preview()
        # A decoded but unpainted frame can report readyState 4 on Chrome.
        page.wait_for_function("v => v.readyState >= 2", arg=video.element_handle())
        expect(video).to_have_attribute("poster", image)
        rgb = subprocess.check_output(
            ["ffmpeg", "-v", "error", "-i", "pipe:0", "-vf", "scale=1:1", "-pix_fmt", "rgb24",
             "-frames:v", "1", "-f", "rawvideo", "pipe:1"], input=video.screenshot()
        )
        assert sum(rgb) > 100, f"blank test-pattern preview: {list(rgb)}"
        page.get_by_role("button", name="播放视频", exact=True).click()
        page.wait_for_function("v => v.currentTime > 0 && !v.paused", arg=video.element_handle())
        assert positions() == before, (before, positions())
        video.evaluate("v => v.pause()")
        print("PASS desktop video and still, aligned captions before and during playback", before)

        for view in ("history", "dashboard"):
            video_requests.clear()
            page.goto(ORIGIN + "/hispeed/" + view)
            preview = page.get_by_role("button", name="预览请求 " + PAIR)
            preview.scroll_into_view_if_needed()
            thumb = preview.locator("img")
            expect(thumb).to_have_attribute("src", image)
            expect(thumb).to_have_js_property("naturalWidth", 180)
            expect(preview.locator("img + svg")).to_be_visible()
            without_frame = page.get_by_role("button", name="预览请求 " + SINGLE)
            expect(without_frame.locator("svg")).to_be_visible()
            expect(without_frame.locator("img")).to_have_count(0)
            assert not video_requests, video_requests
            preview.click()
            check_preview()
            left, right = positions()
            assert abs(left - right) <= 1, (left, right)
            assert set(video_requests) <= {pair["outputs"][0]["url"]}
            page.get_by_role("button", name="关闭输出预览").click()
            expect(video).to_have_count(0)
            print("PASS", view, "thumbnail and preview dialog without preloading the entire list")

        video_requests.clear()
        page.goto(ORIGIN + "/hispeed/video-generator?model=" + MODEL)
        gallery = page.locator(".recent-grid")
        gallery.scroll_into_view_if_needed()
        paired, solo = gallery.locator("video").all()
        expect(paired).to_have_attribute("poster", image)
        page.wait_for_function("v => v.readyState >= 2", arg=solo.element_handle())
        assert set(video_requests) == {single["outputs"][0]["url"]}
        gallery.get_by_role("button", name="在预览区查看").first.click()
        stage = page.locator(".dev-output-stage")
        stage.get_by_role("button", name="播放视频", exact=True).click()
        playing = stage.locator("video").element_handle()
        page.wait_for_function("v => v.currentTime > 0.1", arg=playing)
        page.get_by_role("button", name="全屏预览", exact=True).click()
        page.wait_for_function("v => document.fullscreenElement === v && !v.paused", arg=playing)
        page.evaluate("document.exitFullscreen()")
        print("PASS gallery lazy loading and continuous fullscreen playback on the same video")

        page.set_viewport_size(dict(width=320, height=760))
        deny_video = True
        page.goto(HISTORY + "/" + SINGLE)
        retry = page.get_by_role("button", name="重试")
        expect(retry).to_be_visible()
        deny_video = False
        retry.click()
        expect(retry).to_be_hidden()
        check_preview()
        assert video.evaluate("v => !v.poster && v.videoWidth > 0")
        assert not errors, errors
        print("PASS mobile 403, retry and first frame without a poster")
    finally:
        context.close()


if __name__ == "__main__":
    with TemporaryDirectory() as directory, sync_playwright() as playwright:
        mp4, jpeg = Path(directory) / "video.mp4", Path(directory) / "frame.jpg"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=180x320:r=10:d=4",
                        "-c:v", "libx264", "-movflags", "+faststart", mp4, "-ss", "3.9", "-frames:v", "1", jpeg],
                       check=True)
        chrome = playwright.chromium.launch(channel="chrome", headless=True,
                                            args=["--host-resolver-rules=MAP * ~NOTFOUND", "--no-proxy-server"])
        try:
            exercise(chrome, mp4, jpeg)
        finally:
            chrome.close()
