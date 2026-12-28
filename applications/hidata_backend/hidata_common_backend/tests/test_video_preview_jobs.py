"""Offline preview dispatch against an isolated file table and a fake OSS body."""
import hashlib
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from django.db import transaction

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment  # noqa: F401
from applications.hidata_backend.hidata_common_backend.src.config.oss_client import oss_client
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.service import (
    video_playback_service as playback,
    video_preview_jobs as jobs,
)
from applications.hidata_backend.hidata_common_backend.src.utils.oss_util import oss_util


@pytest.fixture
def video(environment, monkeypatch):
    # Worker-local Django database wrappers belong to one temporary database.
    with ThreadPoolExecutor(max_workers=1) as pool:
        monkeypatch.setattr(jobs, "_pool", pool)
        yield make_video(environment)


def make_video(environment):
    return File.objects.create(
        user_id=environment.user.id, file_type="video", file_name="clip.mov", status=1,
        checksum=hashlib.sha256(b"clip").hexdigest(), storage_type="oss", file_size=4,
        storage_path=f"hidata_ai/users/{environment.user.id}/videos/" + "a" * 32 + ".mov",
        metadata={"playback_job": {"attempts": 0}},
    )


def test_rollback_and_queue_pressure_defer_to_playback(video, monkeypatch):
    enqueue = Mock()
    monkeypatch.setattr(jobs._pool, "submit", enqueue)
    with transaction.atomic():
        jobs.schedule_preview(video)
        transaction.set_rollback(True)
    with monkeypatch.context() as scoped:
        scoped.setattr(jobs, "_CAPACITY", 0)
        assert jobs.browser_media(video) is video
    enqueue.assert_not_called()
    enqueue.side_effect = RuntimeError("queue offline")
    assert jobs.browser_media(video) is video
    assert not jobs._pending
    assert enqueue.call_count == 1


@pytest.mark.parametrize("portable", [True, False])
def test_upload_releases_request_before_encoding_and_duplicate_reads_coalesce(video, monkeypatch, portable):
    body = Mock()
    body.iter_bytes.return_value = [b"cl", b"ip"]
    get = Mock(return_value=SimpleNamespace(body=body))
    monkeypatch.setattr(oss_client, "get_object", get)
    put = Mock()
    monkeypatch.setattr(oss_util, "upload_prepared_stream", put)
    entered, release = Event(), Event()

    def encode(source, target):
        assert source.read_bytes() == b"clip"
        entered.set()
        assert release.wait(timeout=10)
        if not portable:
            target.write_bytes(b"mp4")
            return {"codec": "h264", "pixel_format": "yuv420p", "size": 3}

    monkeypatch.setattr(playback, "encode_preview", encode)
    jobs.schedule_preview(video)
    try:
        assert entered.wait(timeout=5)
        assert jobs.browser_media(video) is video
        video.refresh_from_db()
        assert video.metadata["playback_job"]["attempts"] == 1
        assert jobs._claim(video.user_id, video.id) is None
        video.metadata["folder"] = 5
        video.save(update_fields=["metadata"])
    finally:
        release.set()
        jobs._pool.submit(lambda: None).result(timeout=10)
    get.assert_called_once()
    body.close.assert_called_once()
    video.refresh_from_db()
    assert "playback_job" not in video.metadata and video.metadata["folder"] == 5
    assert jobs.browser_media(video).storage_path.endswith(".mov" if portable else ".mp4")
    assert put.call_count == int(not portable)
    assert video.storage_path.endswith(".mov")


def test_checksum_failure_backoff_and_abandoned_claim_recovery(video, monkeypatch):
    body = Mock()
    body.iter_bytes.return_value = [b"fake"]
    get = Mock(return_value=SimpleNamespace(body=body))
    monkeypatch.setattr(oss_client, "get_object", get)
    monkeypatch.setattr(playback, "encode_preview", Mock(side_effect=AssertionError("changed object")))
    now = 1000
    monkeypatch.setattr(jobs, "time", lambda: now)
    for attempt in range(1, 4):
        jobs._run((video.user_id, video.id))
        video.refresh_from_db()
        assert video.metadata["playback_job"]["attempts"] == attempt
        assert not jobs._due(video)
        now += jobs._LEASE_SECONDS + 1
    assert not jobs._due(video)
    playback.encode_preview.assert_not_called()
    assert body.close.call_count == 3
    assert jobs.browser_media(video) is video
