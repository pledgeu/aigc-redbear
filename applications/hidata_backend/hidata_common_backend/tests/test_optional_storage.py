from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import alibabacloud_oss_v2 as oss
import pytest

from applications.hidata_backend.hidata_common_backend.src.config import oss_client as storage
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.hidata_common_backend.src.utils.oss_util import OssUtil


@pytest.mark.parametrize("key", [
    "ALIYUN_OSS_ACCESS_KEY_ID",
    "ALIYUN_OSS_ACCESS_KEY_SECRET",
    "ALIYUN_OSS_REGION",
    "ALIYUN_OSS_BUCKET",
])
def test_incomplete_oss_configuration_never_constructs_a_client(monkeypatch, key):
    client = Mock()
    monkeypatch.setattr(storage.oss, "Client", client)
    monkeypatch.setattr(storage.settings, key, " ")
    for options in ({}, {"public_endpoint": True}, {"public_endpoint": True, "direct_upload": True}):
        with pytest.raises(BusinessException) as error:
            storage.create_oss_client(**options)
        assert error.value.status_code == 503
    client.assert_not_called()


def test_public_storage_without_domain_is_unavailable(monkeypatch):
    monkeypatch.setattr(storage.settings, "ALIYUN_OSS_DOMAIN", "")
    with pytest.raises(BusinessException) as error:
        OssUtil._get_domain()
    assert error.value.status_code == 503


@pytest.fixture
def bucket(monkeypatch):
    for name, value in {
        "ACCESS_KEY_ID": "test-key",
        "ACCESS_KEY_SECRET": "offline-only",
        "REGION": "cn-hangzhou",
        "BUCKET": "fixture-bucket",
        "ENDPOINT": "https://oss-cn-hangzhou-internal.aliyuncs.com",
    }.items():
        monkeypatch.setattr(storage.settings, f"ALIYUN_OSS_{name}", value)
    storage.model_input_signer.cache_clear()
    storage.direct_upload_signer.cache_clear()
    try:
        yield {"bucket": "fixture-bucket", "key": "hidata_ai/users/1/images/" + "a" * 32 + ".jpg"}
    finally:
        storage.model_input_signer.cache_clear()
        storage.direct_upload_signer.cache_clear()


@pytest.mark.parametrize("endpoint, host", [
    ("", "fixture-bucket.oss-cn-hangzhou.aliyuncs.com"),
    ("https://media.example.invalid/", "media.example.invalid"),
])
def test_browser_get_and_put_use_public_host_and_server_operations_keep_vpc(monkeypatch, bucket, endpoint, host):
    monkeypatch.setattr(storage.settings, "ALIYUN_OSS_PUBLIC_ENDPOINT", endpoint)
    original = oss.models.GetObjectRequest(**bucket)
    internal = urlsplit(storage.create_oss_client().presign(original).url)
    assert internal.hostname == "fixture-bucket.oss-cn-hangzhou-internal.aliyuncs.com"
    put = storage.direct_upload_signer().presign(oss.models.PutObjectRequest(
        **bucket, content_length=12, acl="private", forbid_overwrite=True,
    ))
    assert "content-length" in parse_qs(urlsplit(put.url).query)["x-oss-additional-headers"][0]
    for ticket in (storage.oss_client.presign(original), put):
        url = urlsplit(ticket.url)
        assert url.scheme == "https" and url.netloc == host and url.path == "/" + bucket["key"]
        assert "x-oss-signature" in parse_qs(url.query)


@pytest.mark.parametrize("endpoint", [
    "http://assets.example.invalid", "https://x.example.invalid/path", "https://x.example.invalid?k=1",
    "https://user@x.example.invalid", "https://127.0.0.1", "https://oss-cn-hangzhou-internal.aliyuncs.com",
])
def test_invalid_public_endpoint_fails_closed(monkeypatch, bucket, endpoint):
    monkeypatch.setattr(storage.settings, "ALIYUN_OSS_PUBLIC_ENDPOINT", endpoint)
    with pytest.raises(BusinessException) as exc:
        storage.model_input_signer()
    assert exc.value.status_code == 503


def test_shared_custom_endpoint_signs_server_put_and_browser_get_without_bucket_prefix(monkeypatch, bucket):
    monkeypatch.setattr(storage.settings, "ALIYUN_OSS_REGION", "cn-shenzhen")
    monkeypatch.setattr(storage.settings, "ALIYUN_OSS_ENDPOINT", "https://media.example.invalid/")
    monkeypatch.setattr(storage.settings, "ALIYUN_OSS_PUBLIC_ENDPOINT", "https://media.example.invalid")
    for ticket in (
        storage.create_oss_client().presign(oss.models.PutObjectRequest(**bucket, content_length=5)),
        storage.model_input_signer().presign(oss.models.GetObjectRequest(**bucket)),
    ):
        url = urlsplit(ticket.url)
        assert url.netloc == "media.example.invalid" and url.path == "/" + bucket["key"]
        assert "/cn-shenzhen/" in parse_qs(url.query)["x-oss-credential"][0]
