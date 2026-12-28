"""Physical OSS separation with the real SDK serializer and local-only signatures."""
from io import BytesIO
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import alibabacloud_oss_v2 as oss
import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_common_backend.src.config import oss_client as storage
from applications.hidata_backend.hidata_common_backend.src.controller.upload_controller import _provider_url
from applications.hidata_backend.hidata_common_backend.src.service.files_service import FileService
from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import ShowcaseStorage
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.hidata_common_backend.src.utils.oss_util import OssUtil


KEY = f"hidata_ai/users/8/images/{'a' * 32}.png"
COPY = f"hidata_ai/showcase/snapshots/3/images/{'b' * 32}.png"
CHECKPOINT = f"hidata_ai/provider-checkpoints/8/24/{'c' * 64}.json"
DOMAIN = "https://files.example.test"
BUCKET = "offline-fixture"


@pytest.fixture(autouse=True)
def config(monkeypatch):
    monkeypatch.setenv("HISPEED_OSS_PREFIX", "hispeed")
    for key, value in {
        "ACCESS_KEY_ID": "test-key", "ACCESS_KEY_SECRET": "test-secret",
        "REGION": "cn-hangzhou", "BUCKET": BUCKET, "DOMAIN": DOMAIN + "/hispeed",
        "ENDPOINT": "https://oss-cn-hangzhou-internal.aliyuncs.com",
    }.items():
        monkeypatch.setattr(storage.settings, "ALIYUN_OSS_" + key, value)
    storage.direct_upload_signer.cache_clear()
    storage.model_input_signer.cache_clear()
    yield
    storage.direct_upload_signer.cache_clear()
    storage.model_input_signer.cache_clear()


@pytest.mark.parametrize("prefix", ["", "hispeed"])
def test_serialized_operations_preserve_logical_keys(monkeypatch, prefix):
    if not prefix:
        monkeypatch.delenv("HISPEED_OSS_PREFIX")
        monkeypatch.setattr(storage.settings, "ALIYUN_OSS_DOMAIN", DOMAIN)
    client = storage.create_oss_client()
    sdk = client._client if prefix else client
    calls = []

    class Captured(Exception):
        pass

    def capture(operation, **kwargs):
        calls.append(operation)
        raise Captured

    monkeypatch.setattr(sdk._client, "invoke_operation", capture)
    root = f"{prefix}/" if prefix else ""
    for method, request in (
        (client.put_object, oss.models.PutObjectRequest(bucket=BUCKET, key=KEY, body=BytesIO(b"data"), acl="private")),
        (client.get_object, oss.models.GetObjectRequest(bucket=BUCKET, key=KEY, range_header="bytes=1-2")),
        (client.head_object, oss.models.HeadObjectRequest(bucket=BUCKET, key=KEY)),
        (client.delete_object, oss.models.DeleteObjectRequest(bucket=BUCKET, key=KEY)),
        (client.copy_object, oss.models.CopyObjectRequest(bucket=BUCKET, key=COPY, source_bucket=BUCKET, source_key=KEY)),
        (client.get_object, oss.models.GetObjectRequest(bucket=BUCKET, key=CHECKPOINT)),
    ):
        logical = request.key
        with pytest.raises(Captured):
            method(request)
        assert request.key == logical
        assert calls[-1].bucket == BUCKET and calls[-1].key == root + logical
    assert calls[0].headers["x-oss-object-acl"] == "private"
    assert calls[1].headers["Range"] == "bytes=1-2"
    assert calls[4].headers["x-oss-copy-source"] == f"/{BUCKET}/{root}{KEY}"


def test_supplier_get_and_direct_put_sign_the_same_physical_object():
    get = urlsplit(ShowcaseStorage.build_access_url(KEY, public_endpoint=True))
    request = oss.models.PutObjectRequest(bucket=BUCKET, key=KEY, content_length=43, acl="private",
                                          content_type="image/png", forbid_overwrite=True)
    signed = storage.direct_upload_signer().presign(request)
    put = urlsplit(signed.url)
    assert request.key == KEY
    assert get.path == put.path == "/hispeed/" + KEY
    assert get.hostname == put.hostname == f"{BUCKET}.oss-cn-hangzhou.aliyuncs.com"
    assert "x-oss-signature" in parse_qs(get.query)
    assert "x-oss-signature" in parse_qs(put.query)
    assert parse_qs(put.query)["x-oss-additional-headers"] == ["content-length"]
    assert signed.signed_headers["Content-Length"] == "43"
    assert signed.signed_headers["x-oss-object-acl"] == "private"
    assert signed.signed_headers["x-oss-forbid-overwrite"] == "true"


def test_public_paths_round_trip_only_within_the_configured_prefix():
    prepared = OssUtil.prepare_upload(8, "image", "png")
    assert prepared["key"].startswith("hidata_ai/users/8/images/")
    assert prepared["url"] == f"{DOMAIN}/hispeed/{prepared['key']}"
    for store in (OssUtil, ShowcaseStorage):
        assert store.extract_managed_object_key(prepared["url"]) == prepared["key"]
        assert store.extract_managed_object_key(f"{DOMAIN}/{KEY}") is None
        assert store.extract_managed_object_key(f"{DOMAIN}/hispeed-old/{KEY}") is None
        assert store.extract_managed_object_key(f"{DOMAIN}/hispeed/../{KEY}") is None
    assert ShowcaseStorage.extract_managed_object_key(KEY) == KEY
    assert ShowcaseStorage.extract_managed_object_key(f"{DOMAIN}/hispeed/{COPY}") == COPY
    record = SimpleNamespace(storage_path=KEY, metadata={}, public_url=None)
    assert _provider_url(record) == FileService.build_access_url(record) == f"{DOMAIN}/hispeed/{KEY}"
    record.public_url = f"{DOMAIN}/{KEY}"
    for resolve in (_provider_url, FileService.build_access_url):
        with pytest.raises(BusinessException):
            resolve(record)


def test_invalid_configuration_and_out_of_scope_keys_fail_before_network(monkeypatch):
    client = storage.create_oss_client()
    for bad in ("../outside", "hidata_ai/../x", "hispeed/" + KEY, "/x", "hidata_ai/%2e%2e/x"):
        with pytest.raises(ValueError):
            client.delete_object(oss.models.DeleteObjectRequest(bucket=BUCKET, key=bad))
    with pytest.raises(ValueError):
        client.copy_object(oss.models.CopyObjectRequest(bucket=BUCKET, key=COPY, source_bucket="other", source_key=KEY))
    with pytest.raises(ValueError):
        client.copy_object(oss.models.CopyObjectRequest(bucket=BUCKET, key=COPY, source_key="../other"))
    monkeypatch.setattr(storage.settings, "ALIYUN_OSS_DOMAIN", DOMAIN)
    with pytest.raises(RuntimeError, match="ALIYUN_OSS_DOMAIN"):
        storage.create_oss_client()
    for bad in ("/", "../other", "/hispeed", "hispeed//tenant"):
        monkeypatch.setenv("HISPEED_OSS_PREFIX", bad)
        with pytest.raises(RuntimeError, match="HISPEED_OSS_PREFIX"):
            storage.create_oss_client()
