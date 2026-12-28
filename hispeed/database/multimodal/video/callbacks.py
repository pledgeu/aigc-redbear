"""Offline recipient and broker for the real Django application + per-task delivery code."""

import asyncio
import base64
import hmac
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
from threading import Barrier
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from billiard.exceptions import SoftTimeLimitExceeded
from django.db import connection
from django.utils.timezone import now

from applications.hidata_backend.hidata_common_backend.src.config.oss_client import (
    oss_client,
)
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
    OpenApiKey,
    OpenGeneration,
)
from applications.hidata_backend.hidata_common_backend.src.model.open_webhook_model import (
    OpenWebhookDelivery,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    open_compat_service,
    seedance_callbacks,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    open_webhook_service as hooks,
)
from applications.hidata_backend.hidata_common_backend.src.service.open_platform_errors import (
    OpenError,
)
from applications.hidata_backend.shared.providers import dreamkey

raises = TestCase().assertRaises


class Receiver:
    """Verify the wire bytes independently of the platform signer."""

    def __init__(self, order, secret, app_url, task_url, inbox):
        self.order, self.secret = order, secret
        self.app_url, self.task_url = app_url, task_url
        self.start = now()
        self.app = []
        self.ark = []
        self.inbox = inbox
        self.inbox.mkdir(mode=0o700)
        self.file_id = None

    def validate(self, raw, headers, timestamp):
        event = headers["webhook-id"]
        issued = headers["webhook-timestamp"]
        if abs(timestamp - int(issued)) > 300:
            raise ValueError("Expired")
        signed = (event + "." + issued + ".").encode("ascii") + raw
        tag = "v1," + base64.b64encode(hmac.digest(self.secret, signed, sha256)).decode()
        if not hmac.compare_digest(tag, headers["webhook-signature"]):
            raise ValueError("Signature mismatch")
        if event != json.loads(raw)["event_id"]:
            raise ValueError("Unexpected event")

    def receive(self, url, raw, headers, **_kwargs):
        assert not connection.in_atomic_block
        if url == self.task_url:
            # The legacy Ark contract is distinct from the signed application webhook.
            item = json.loads(raw)
            assert item["id"] == self.order.task_number and item["model"] == dreamkey.MODEL_ID
            assert not {"charged_points", "quoted_points", "provider_task_id", "status_url"} & item.keys()
            self.ark.append(item["status"])
            if item["status"] == "succeeded":
                url = urlsplit(item["content"]["video_url"])
                assert url.scheme == "https" and url.netloc == "origin.invalid"
                assert url.path.endswith(f"/media/{self.order.task_number}/{self.file_id}")
                self.ticket = parse_qs(url.query)["token"][0]
                return 503 if self.ark.count("succeeded") == 1 else 204
            assert item["content"] == {}
            return 200

        assert url == self.app_url
        assert set(headers) == {"webhook-id", "webhook-timestamp", "webhook-signature"}
        self.validate(raw, headers, self.timestamp)
        with raises(ValueError):
            self.validate(raw + b" ", headers, self.timestamp)
        with raises(ValueError):
            self.validate(raw, headers, self.timestamp + 301)
        event = headers["webhook-id"]
        item = json.loads(raw)
        assert item["type"] == "generation.succeeded"
        data = item["data"]
        assert (data["model"], data["task_id"]) == (dreamkey.MODEL_ID, self.order.task_number)
        assert (data["quoted_points"], data["charged_points"]) == (289, 263)
        assert data["outputs"] == [
            dict(
                file_id=self.file_id,
                type="video",
                url=f"/api/open/v1/generations/{self.order.task_number}/outputs/{self.file_id}",
            )
        ]
        self.app.append((event, sha256(raw).digest()))
        if len(self.app) == 1:
            return 503
        path = self.inbox / sha256(event.encode()).hexdigest()
        try:
            with path.open("xb") as accepted:
                accepted.write(raw)
        except FileExistsError:
            assert path.read_bytes() == raw
            return 204
        # The customer saved the event. The sender never saw the response.
        raise SoftTimeLimitExceeded()

    @staticmethod
    def dispatch(message):
        gate = Barrier(4, timeout=10)

        def consume(_):
            try:
                with connection.cursor() as cur:
                    cur.execute("SELECT current_user")
                    assert cur.fetchone() == ("hs_login_webhook",)
                gate.wait()
                hooks.deliver(*message)
            finally:
                connection.close()

        with ThreadPoolExecutor(4) as pool:
            list(pool.map(consume, range(4)))

    def advance(self, seconds, switch):
        instant = self.start + timedelta(seconds=seconds)
        self.timestamp = int(instant.timestamp())
        messages = []
        with (
            patch.object(hooks, "timezone", SimpleNamespace(now=lambda: instant)),
            patch.object(hooks, "unix_time", return_value=self.timestamp),
            patch.object(seedance_callbacks, "time", SimpleNamespace(time=lambda: self.timestamp)),
            patch.object(hooks.transport, "post", self.receive),
        ):
            switch("maintenance")
            hooks.sweep(lambda event, token: messages.append((event, token)))
            switch("webhook")
            for message in messages:
                self.dispatch(message)
                counts = (len(self.ark), len(self.app))
                hooks.deliver(*message)  # same expired broker lease
                assert (len(self.ark), len(self.app)) == counts
        return OpenWebhookDelivery.objects.get(generation_id=self.order.request_id)

    def terminal(self, file_id, switch):
        self.file_id = file_id
        event = self.advance(2700, switch)
        assert (event.status, event.http_status, event.attempts) == ("retrying", 503, 1)
        assert event.next_attempt_at == self.start + timedelta(seconds=2760)
        assert len(self.app) == 1 and self.ark == ["queued", "running", "succeeded"]
        self.advance(2705, switch)
        assert self.ark == ["queued", "running", "succeeded", "succeeded"]
        self.advance(2759, switch)
        assert len(self.app) == 1
        event = self.advance(2760, switch)
        assert event.status == "retrying" and event.last_error == "network_timeout"
        assert event.next_attempt_at == self.start + timedelta(seconds=3060)
        assert len(self.app) == 2 and len(list(self.inbox.iterdir())) == 1
        event = self.advance(3060, switch)
        assert (event.status, event.http_status, event.attempts) == ("delivered", 204, 3)
        assert self.advance(4000, switch).attempts == 3
        assert len(self.app) == 3 and len(set(self.app)) == 1 and len(list(self.inbox.iterdir())) == 1
        assert len(self.ark) == 4
        link = OpenGeneration.objects.get(pk=self.order.request_id)
        assert seedance_callbacks.FIELD not in link.snapshot
        print(
            "PASS four competing consumers, one signed application event, 503, lost ACK, 204, one receiver commit, invalid/stale signatures refused"
        )
        print("PASS Ark queued, running, succeeded 503 then 204, stale lease redelivery ignored")

    def download(self, movie, switch):
        switch("api")

        def get(req):
            path = movie.parent / "objects" / req.key
            assert path.resolve().is_relative_to((movie.parent / "objects").resolve())
            assert req.range_header == "bytes=0-127"
            with path.open("rb") as stream:
                block = stream.read(128)
            return SimpleNamespace(
                content_range=f"bytes 0-127/{movie.stat().st_size}",
                body=SimpleNamespace(iter_bytes=lambda: iter([block]), close=lambda: None),
            )

        async def read(response):
            return b"".join([part async for part in response.body_iterator])

        with patch.object(oss_client, "get_object", side_effect=get) as fetch:
            task = self.order.task_number
            download = open_compat_service.ticket_download
            with raises(OpenError):
                download(self.ticket, task, self.file_id + 1, None)
            with raises(OpenError):
                download(self.ticket + "x", task, self.file_id, None)
            result = download(self.ticket, task, self.file_id, "bytes=0-127")
            assert result.status_code == 206 and result.headers["Referrer-Policy"] == "no-referrer"
            assert asyncio.run(read(result)) == movie.read_bytes()[:128]
            OpenApiKey.objects.filter(pk=OpenGeneration.objects.get(pk=self.order.request_id).key_id).update(
                active=False
            )
            with raises(OpenError) as denied:
                download(self.ticket, task, self.file_id, "bytes=0-127")
            assert denied.exception.status == 401 and fetch.call_count == 1
        print(
            "PASS signed ticket, 206 range bytes, wrong file and tampered token denied, revoked key blocked"
        )
