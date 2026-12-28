"""Check the actual outbound OSS request for each generated-media persistence path."""
import base64
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_common_backend.src.service import generation_service as generation
from applications.hidata_backend.hidata_common_backend.src.utils import oss_util as storage


@pytest.mark.parametrize("source,type_,ext", [
    ("remote", "audio", ".mp3"), ("base64", "image", ".png"), ("verified", "video", ".mp4"),
])
@pytest.mark.parametrize("execution", ["registered", "connected", "legacy_open", "ordinary"])
def test_persistence_sets_object_acl_and_database_visibility_for_public_jobs(monkeypatch, tmp_path, source, type_, ext, execution):
    route = {"registered": {"open_published_route": True}, "connected": {"open_image_connection_id": str(uuid4())},
             "legacy_open": {}, "ordinary": {}}[execution]
    task = SimpleNamespace(id=11, task_id="test-generation", user_id=15,
                           idempotency_key="open:" + str(uuid4()) if execution == "legacy_open" else "browser-legacy",
                           result_summary={"_provider_job": {"route": route}})
    monkeypatch.setattr(generation.FileMapper, "create_file", lambda record: record)
    private = execution != "ordinary"
    monkeypatch.setattr(storage.OssUtil, "_get_domain", Mock(side_effect=AssertionError("private writes do not need a public CDN"))
                        if private else lambda: "https://assets.example.test")
    payload = b"synthetic result"
    put = Mock()
    monkeypatch.setattr(storage.oss_client, "put_object", put)
    if source == "remote":
        monkeypatch.setattr(storage.OssUtil, "_validate_remote_url", lambda url: url)
        reply = Mock(status_code=200, headers={"Content-Type": "audio/mpeg", "Content-Length": str(len(payload))})
        reply.iter_content.return_value = [payload]
        monkeypatch.setattr(storage.requests, "get", Mock(return_value=reply))
        args = {"source_url": "https://provider.example.test/demo.mp3"}
    elif source == "base64":
        args = {"base64_content": base64.b64encode(payload).decode()}
    else:
        verified = tmp_path / "verified-video.mp4"
        verified.write_bytes(payload)
        args = {"verified_local_path": verified}
    file = generation.GenerateService._create_generated_file(task, type_, ext, **args)
    request, = put.call_args.args
    assert request.key == file.storage_path and request.key.startswith("hidata_ai/users/15/")
    assert file.file_size == len(payload)
    assert request.acl == ("private" if private else None)
    assert file.public_url == (None if private else "https://assets.example.test/" + file.storage_path)
    assert file.metadata["source"] == ("open_platform" if private else "ai_generation")
