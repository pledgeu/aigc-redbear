"""Exercise the bundled SDK with an offline HiSpeed HTTP transport."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx

from scripts import hispeed_media_probe as probe


class TestMediaProbe(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "results"
        self.env = {"HISPEED_BASE_URL": "https://mock.invalid/api/open/v1", "HISPEED_API_KEY": "demo-private-key"}
        self.seen, self.tasks = [], {}
        self.fail = None
        self.log = StringIO()

    def execute(self, *args):
        http = httpx.AsyncClient
        def offline(**kwargs):
            self.assertIs(kwargs["follow_redirects"], False)
            self.assertIs(kwargs["trust_env"], False)
            return http(transport=httpx.MockTransport(self.reply), **kwargs)

        with patch.dict(probe.os.environ, self.env, clear=True), patch("httpx.AsyncClient", side_effect=offline), \
                redirect_stderr(self.log), redirect_stdout(self.log):
            return probe.main(["--out", str(self.out), *args])

    def reply(self, request):
        self.assertEqual(request.url.host, "mock.invalid")
        self.assertEqual(request.headers["Authorization"], "Bearer demo-private-key")
        self.assertTrue(request.url.path.startswith("/api/open/v1/"))
        path = request.url.path.removeprefix("/api/open/v1/")
        self.seen.append((path, request))
        if path == "files":
            self.assertIn("multipart/form-data", request.headers["Content-Type"])
            self.assertIn(b"demo-reference", request.content)
            return httpx.Response(201, json={"file_id": 7, "type": "image"})
        if path == "quotes":
            return httpx.Response(200, json={"quoted_points": 12})
        if path == "generations":
            identity = request.headers["Idempotency-Key"]
            body = json.loads(request.content)
            self.assertEqual(body["max_points"], 12)
            tid = self.tasks.setdefault(identity, "GT-" + body["model"])
            if self.fail == "unknown":
                return httpx.Response(202, json={})  # accepted but acknowledgement lost
            return httpx.Response(202, json={"task_id": tid, "status": "queued", "outputs": []})
        if "/outputs/" in path:
            content = b"\xff\xd8\xff" if "seedream" in path else b"0000ftypisom" if "muse-video" in path else b"ID3"
            return httpx.Response(200, stream=httpx.ByteStream(content + b"demo-file"))
        tid = path.split("/")[1]
        model = tid.removeprefix("GT-")
        kind = {"music": "audio", "muse-video": "video", "doubao-seedream-5-5": "image"}[model]
        result = dict(task_id=tid, model=model, status="succeeded", charged_points=8, quoted_points=12)
        url = f"/api/open/v1/{path}/outputs/"
        if self.fail == "redirect":
            url = "https://foreign.invalid" + url
        outputs = [{"file_id": i, "type": kind, "url": url + str(i)} for i in ([1, 2] if kind == "audio" else [1])]
        if self.fail == "failed":
            result.update(status="failed", charged_points=0, error={"message": "private detail"})
            outputs = []
        return httpx.Response(200, json=dict(result, outputs=outputs))

    def test_quote_all_then_submit_with_reference_and_override(self):
        source = self.root / "reference.jpg"
        source.write_bytes(b"demo-reference")
        config = self.root / "override.json"
        config.write_text(json.dumps({"music": {"prompt": "private words", "parameters": {"duration": None}},
                                      "video": {"parameters": {"duration": "3"}}}))
        args = ["--reference", str(source), "--config", str(config)]
        self.assertEqual(self.execute(*args), 0)
        self.assertEqual([x for x, _ in self.seen], ["files", "quotes", "quotes", "quotes"])
        self.assertEqual(self.execute(*args, "--submit", "--max-points", "35"), 1)
        self.assertEqual(len(self.tasks), 0)
        with patch.object(probe.Client, "_sleep", return_value=None):
            self.assertEqual(self.execute(*args, "--submit", "--max-points", "36"), 0, self.log.getvalue())
        self.assertEqual(len(self.tasks), 3)
        self.assertEqual(sum(p == "files" for p, _ in self.seen), 1)
        image, video, music = [json.loads(r.content) for path, r in self.seen if path == "generations"]
        self.assertEqual(image["input_files"], [{"role": "supplier_images", "file_id": 7}])
        self.assertEqual(video["input_files"], image["input_files"])
        self.assertEqual(image["parameters"]["mode"], "image-edit")
        self.assertEqual(len(image["parameters"]), 5)
        self.assertEqual(video["parameters"]["mode"], "first-frame")
        self.assertEqual(video["parameters"]["duration"], "3")
        self.assertEqual(len(video["parameters"]), 8)
        self.assertEqual(video["parameters"]["skill_preset"], ["rack_focus_mood"])
        self.assertEqual(music["model"], "music")
        self.assertNotIn("input_files", music)
        self.assertNotIn("duration", music["parameters"])
        self.assertEqual(music["prompt"], "private words")
        report = json.loads((self.out / "report.json").read_text())
        self.assertEqual(report["charged_points"], 24)
        self.assertEqual(len(report["jobs"]["music"]["files"]), 2)
        for filename in ("image-1.jpg", "video-1.mp4", "music-1.mp3", "music-2.mp3"):
            self.assertTrue((self.out / filename).is_file())
        text = self.log.getvalue() + "".join(p.read_text() for p in self.out.glob("*.json"))
        for value in ["private words", "demo-private-key", "mock.invalid", str(self.root)]:
            self.assertNotIn(value, text)
        for value in self.tasks:
            self.assertNotIn(value, json.dumps(report))
        source.write_bytes(b"changed")
        self.assertEqual(self.execute(*args, "--submit", "--max-points", "36"), 1)
        self.assertEqual(len(self.tasks), 3)

    def test_lost_submit_response_and_wait_timeout_never_create_second_task(self):
        args = ["--jobs", "video", "--submit", "--max-points", "12"]
        self.fail = "unknown"
        self.assertEqual(self.execute(*args), 1)
        self.fail = None
        self.assertEqual(self.execute(*args, "--timeout", "0.2"), 1)
        self.assertEqual(self.execute(*args), 0)
        posts = [r for p, r in self.seen if p == "generations"]
        self.assertEqual(len(posts), 2)
        self.assertEqual(posts[0].headers["Idempotency-Key"], posts[1].headers["Idempotency-Key"])
        self.assertEqual(posts[0].content, posts[1].content)
        self.assertEqual(len(self.tasks), 1)
        self.env["HISPEED_API_KEY"] = "another-key"
        self.assertEqual(self.execute(*args), 1)

    def test_cross_origin_output_refused_and_failures_do_not_echo_details(self):
        args = ["--jobs", "music", "--submit", "--max-points", "12"]
        self.fail = "redirect"
        with patch.object(probe.Client, "_sleep", return_value=None):
            self.assertEqual(self.execute(*args), 1)
        self.assertFalse(any("/outputs/" in path for path, _ in self.seen))
        self.fail = "failed"
        self.assertEqual(self.execute(*args), 1)
        report = (self.out / "report.json").read_text()
        self.assertEqual(json.loads(report)["jobs"]["music"]["status"], "failed")
        self.assertNotIn("private detail", report + self.log.getvalue())
        self.assertEqual(len(self.tasks), 1)

    def test_requires_budget_and_rejects_unknown_options(self):
        with self.assertRaises(SystemExit):
            self.execute("--submit")
        path = self.root / "bad.json"
        path.write_text('{"image":{"parameters":{"unknown":true}}}')
        self.assertEqual(self.execute("--jobs", "image", "--config", str(path)), 1)
        self.assertFalse(self.seen)

    def test_both_documented_environment_pairs_work(self):
        legacy = {k.replace("HISPEED_", "HIDATA_"): v for k, v in self.env.items()}
        self.env.update(legacy)
        self.assertEqual(self.execute("--jobs", "image"), 0)
        self.env = legacy
        self.assertEqual(self.execute("--jobs", "image"), 0)
        self.assertEqual([p for p, _ in self.seen], ["quotes", "quotes"])

    def test_partial_mixed_or_ambiguous_credentials_fail_before_network(self):
        speed = self.env
        legacy = {k.replace("HISPEED_", "HIDATA_"): v for k, v in speed.items()}
        for values in ({}, {"HIDATA_API_KEY": "demo-private-key", "HISPEED_BASE_URL": "https://mock.invalid"},
                       {**speed, "HIDATA_API_KEY": "extra-secret"}, {**legacy, "HISPEED_BASE_URL": ""},
                       {**speed, **legacy, "HIDATA_BASE_URL": "https://another.invalid"},
                       {**speed, **legacy, "HIDATA_API_KEY": "extra-secret"}):
            self.env = values
            self.assertEqual(self.execute("--jobs", "image"), 2)
        self.assertFalse(self.seen)
        for secret in ["demo-private-key", "extra-secret", "another.invalid"]:
            self.assertNotIn(secret, self.log.getvalue())


if __name__ == "__main__":
    unittest.main()
