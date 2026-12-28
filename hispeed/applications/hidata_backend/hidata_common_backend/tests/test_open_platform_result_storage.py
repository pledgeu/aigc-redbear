"""Check the actual outbound OSS request for each generated-media persistence path."""
import base64
import gzip
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock, call
from uuid import uuid4

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_common_backend.src.service import generation_service as generation
from applications.hidata_backend.hidata_common_backend.src.utils import oss_util as storage
from applications.shared import public_dns, public_media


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
        monkeypatch.setattr(public_media, "resolve_public_address", Mock(return_value="93.184.216.34"))
        reply = Mock(status=200, headers={"Content-Type": "audio/mpeg", "Content-Length": str(len(payload))})
        reply.stream.return_value = [payload]
        pool = Mock()
        pool.return_value.request.return_value = reply
        monkeypatch.setattr(public_media.urllib3, "HTTPSConnectionPool", pool)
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


def test_remote_result_pins_each_hop_and_preserves_the_signed_path(monkeypatch):
    lookup = Mock(side_effect=[[(0, 0, 0, "", (ip, 443))] for ip in ("93.184.216.34", "1.1.1.1")])
    monkeypatch.setattr(public_dns.socket, "getaddrinfo", lookup)
    redirect = Mock(status=302, headers={"Location": "https://cdn.example.test/file%2Fpart?token=a+b%2Fc"})
    media = Mock(status=200, headers={"Content-Type": "audio/mpeg", "Content-Length": "6"})
    media.stream.return_value = [b"abc", b"def"]
    pool = Mock()
    pool.return_value.request.side_effect = [redirect, media]
    monkeypatch.setattr(public_media.urllib3, "HTTPSConnectionPool", pool)
    put = Mock()
    monkeypatch.setattr(storage.oss_client, "put_object", put)
    result = storage.OssUtil.upload_url("http://source.example.test/start", 15, "audio", ".mp3", private=True)
    assert result["file_size"] == 6 and put.call_count == 1
    assert lookup.call_args_list == [
        call(host, 443, type=public_dns.socket.SOCK_STREAM) for host in ("source.example.test", "cdn.example.test")
    ]
    for index, (ip, host, path) in enumerate((
        ("93.184.216.34", "source.example.test", "/start"),
        ("1.1.1.1", "cdn.example.test", "/file%2Fpart?token=a+b%2Fc"),
    )):
        args, options = pool.call_args_list[index]
        assert args == (ip,) and options["assert_hostname"] == options["server_hostname"] == host
        assert options["cert_reqs"] == "CERT_REQUIRED" and options["timeout"].total <= 600
        args, options = pool.return_value.request.call_args_list[index]
        assert args == ("GET", path) and options["headers"]["Host"] == host
        assert not options["redirect"] and not options["retries"] and not options["preload_content"]
        assert "Authorization" not in options["headers"] and "Cookie" not in options["headers"]
    redirect.close.assert_called_once()
    media.close.assert_called_once()
    assert pool.return_value.close.call_count == 2


def test_only_opted_in_development_media_uses_doh_for_synthetic_addresses(monkeypatch):
    lookup = Mock(return_value=["198.18.1.10", "198.19.0.2"])
    doh = Mock(return_value=["93.184.216.34"])
    monkeypatch.setattr(public_dns, "_lookup", lookup)
    monkeypatch.setattr(public_dns, "_resolve_doh", doh)
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("HISPEED_LOCAL_DOH", "true")
    host = "media.example.test"
    with pytest.raises(ValueError):
        public_dns.resolve_public_address(host)  # Webhooks.
    assert public_dns.resolve_public_address(host, media_deadline=100) == "93.184.216.34"
    for env, flag, ips in [
        ("production", "true", ["198.18.0.2"]),
        ("development", "false", ["198.18.0.2"]),
        ("development", "true", ["127.0.0.1"]),
        ("development", "true", ["198.18.0.2", "10.0.0.2"]),
    ]:
        lookup.return_value = ips
        monkeypatch.setenv("APP_ENV", env)
        monkeypatch.setenv("HISPEED_LOCAL_DOH", flag)
        with pytest.raises(ValueError):
            public_dns.resolve_public_address(host, media_deadline=100)
    doh.assert_called_once_with(host, deadline=100)


def test_remote_result_rejects_non_public_hop_before_connect(monkeypatch):
    def answers(*ips):
        return [(0, 0, 0, "", (ip, 443)) for ip in ips]
    lookup = Mock(side_effect=[answers("93.184.216.34"), answers("93.184.216.34", "127.0.0.1")])
    monkeypatch.setattr(public_dns.socket, "getaddrinfo", lookup)
    pool = Mock()
    pool.return_value.request.return_value = Mock(status=302, headers={"Location": "/result"})
    monkeypatch.setattr(public_media.urllib3, "HTTPSConnectionPool", pool)
    with pytest.raises(ValueError, match="not public"):
        storage.OssUtil.upload_url("https://source.example.test/start", 15, "audio", ".mp3", private=True)
    assert lookup.call_count == 2 and pool.call_count == 1
    pool.return_value.close.assert_called_once()


@pytest.mark.parametrize("status,headers", [
    (206, {}), (503, {}), (200, {"Content-Length": "5"}), (200, {"Content-Encoding": "unrecognized"}),
])
def test_incomplete_or_unexpected_result_never_written(monkeypatch, status, headers):
    monkeypatch.setattr(public_media, "resolve_public_address", Mock(return_value="93.184.216.34"))
    reply = Mock(status=status, headers={"Content-Type": "audio/mpeg", **headers})
    reply.stream.return_value = [b"abc"]
    pool = Mock()
    pool.return_value.request.return_value = reply
    monkeypatch.setattr(public_media.urllib3, "HTTPSConnectionPool", pool)
    put = Mock()
    monkeypatch.setattr(storage.oss_client, "put_object", put)
    with pytest.raises(ValueError) as error:
        storage.OssUtil.upload_url("https://source.example.test/start?token=private", 15, "audio", ".mp3", private=True)
    assert "private" not in str(error.value)
    put.assert_not_called()
    reply.close.assert_called_once()
    pool.return_value.close.assert_called_once()


def test_streaming_media_keeps_gzip_compatibility_and_checks_wire_length():
    raw = b"audio" * 100
    transport = gzip.compress(raw)
    response = public_media.urllib3.HTTPResponse(
        body=BytesIO(transport), preload_content=False,
        headers={"Content-Encoding": "gzip", "Content-Length": str(len(transport))},
    )
    try:
        assert b"".join(public_media.media_chunks(response, 64)) == raw
    finally:
        response.close()


def test_read_timeout_after_headers_is_not_retried(monkeypatch):
    monkeypatch.setattr(public_media, "resolve_public_address", Mock(return_value="93.184.216.34"))
    pool = Mock()
    response = pool.return_value.request.return_value
    response.status, response.headers = 200, {}
    response.stream.side_effect = public_media.urllib3.exceptions.HTTPError("private upstream URL")
    monkeypatch.setattr(public_media.urllib3, "HTTPSConnectionPool", pool)
    with pytest.raises(OSError) as error:
        with public_media.media_response("GET", "https://media.example.test/file", deadline=float("inf"),
                connect_timeout=10, read_timeout=10, retry_delays=(0, 0)) as reply:
            list(public_media.media_chunks(reply, 65536))
    assert "private" not in str(error.value) and pool.call_count == 1
    response.close.assert_called_once()
    pool.return_value.close.assert_called_once()
