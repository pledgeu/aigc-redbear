from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_common_backend.src.controller import project_review_controller as review
from applications.hidata_backend.hidata_common_backend.src.service import provider_url_service as urls
from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import ShowcaseStorage
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


@pytest.mark.parametrize("url", ["http://oss.test/a", "https://other.test/a", "https://["])
def test_production_requires_https_and_configured_storage_host(monkeypatch, url):
    monkeypatch.setattr(urls.settings, "APP_ENV", "production")
    monkeypatch.setattr(urls.settings, "ALIYUN_OSS_DOMAIN", "https://oss.test/")
    with pytest.raises(BusinessException, match="文件访问地址不可用") as error:
        urls.provider_url(SimpleNamespace(metadata={}, public_url=url))
    assert error.value.status_code == 404


def test_development_may_build_http_urls_from_storage_path(monkeypatch):
    monkeypatch.setattr(urls.settings, "APP_ENV", "development")
    monkeypatch.setattr(urls.settings, "ALIYUN_OSS_DOMAIN", "http://oss.test/")
    record = SimpleNamespace(metadata=None, public_url=None, storage_path="/image.png")
    assert urls.provider_url(record) == "http://oss.test/image.png"


def test_review_redirect_checks_ownership_then_uses_public_open_platform_signature(monkeypatch):
    record = SimpleNamespace(metadata={"source": "open_platform"}, storage_path="owned/video")
    authorize = Mock()
    owned = Mock(return_value=record)
    sign = Mock(return_value="https://oss.test/signed")
    monkeypatch.setattr(review, "authorize", authorize)
    monkeypatch.setattr(review.FileMapper, "get_user_file_by_id", owned)
    monkeypatch.setattr(ShowcaseStorage, "build_access_url", sign)

    response = review.read_review_media.__wrapped__(owner_id=7, file_id=19, user_id=12)

    authorize.assert_called_once_with(12)
    owned.assert_called_once_with(user_id=7, file_id=19)
    sign.assert_called_once_with("owned/video", public_endpoint=True)
    assert response.status_code == 307
    assert response.headers["location"] == "https://oss.test/signed"
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
