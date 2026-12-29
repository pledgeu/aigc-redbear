"""Run the official SMS SDK against a local transport stub. No SMS is sent."""
import json
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from applications.hidata_backend.hidata_common_backend.src.provider.sms import SmsConfig, send_sms
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


@pytest.fixture
def aliyun(monkeypatch):
    for key, value in {
        "SMS_AUTH_ENABLED": "true", "SMS_PROVIDER": "aliyun",
        "SMS_CODE_HASH_SECRET": "test-secret" * 4,
        "SMS_DAILY_LIMIT": "99", "SMS_CODE_TTL_SECONDS": "300",
        "ALIYUN_SMS_ACCESS_KEY_ID": "test-id", "ALIYUN_SMS_ACCESS_KEY_SECRET": "fake-sms-key",
        "ALIYUN_SMS_SIGN_NAME": "本地测试", "ALIYUN_SMS_LOGIN_TEMPLATE_CODE": "SMS_123456789",
        "ALIYUN_SMS_CODE_VARIABLE": "otp",
    }.items():
        monkeypatch.setenv(key, value)
    return SmsConfig.load()


@pytest.mark.parametrize(("name", "invalid"), [
    ("SMS_AUTH_ENABLED", "false"), ("SMS_PROVIDER", ""), ("SMS_PROVIDER", "unapproved"),
    ("ALIYUN_SMS_SIGN_NAME", ""), ("ALIYUN_SMS_LOGIN_TEMPLATE_CODE", ""),
    ("ALIYUN_SMS_ACCESS_KEY_ID", ""), ("ALIYUN_SMS_ACCESS_KEY_SECRET", ""),
    ("ALIYUN_SMS_CODE_VARIABLE", "${code}"), ("SMS_CODE_TTL_SECONDS", "-1"),
    ("SMS_CODE_TTL_SECONDS", "601"), ("SMS_CODE_HASH_SECRET", "weak"), ("SMS_DAILY_LIMIT", "oops"),
])
def test_incomplete_config_never_activates_sms_or_uses_storage_credentials(aliyun, monkeypatch, name, invalid):
    assert aliyun.enabled and aliyun.ready and aliyun.ttl == 300 and aliyun.daily_limit == 99
    assert "fake-sms-key" not in repr(aliyun)
    monkeypatch.setenv("ALIYUN_OSS_ACCESS_KEY_ID", "not-a-sms-credential")
    monkeypatch.setenv("ALIYUN_OSS_ACCESS_KEY_SECRET", "not-a-sms-credential")
    monkeypatch.setenv(name, invalid)
    config = SmsConfig.load()
    assert not config.enabled and not config.ready
    with pytest.raises(BusinessException):
        send_sms("13800000001", "012345", "login", config)


@pytest.mark.parametrize("outcome", ["ok", "rejected", "timeout", "server_error"])
def test_aliyun_sends_once_with_single_template_variable_and_sanitized_errors(aliyun, monkeypatch, caplog, outcome):
    seen = []

    def transport(session, request, **kwargs):
        seen.append((request, kwargs))
        if outcome == "timeout":
            raise requests.Timeout("13800000001 012345 fake-sms-key")
        response = requests.Response()
        response.status_code = 500 if outcome == "server_error" else 200
        response.headers["Content-Type"] = "application/json"
        response._content = json.dumps({
            "Code": "OK" if outcome == "ok" else "isv.BUSINESS_LIMIT_CONTROL",
            "Message": "13800000001 012345 fake-sms-key", "RequestId": "offline",
        }).encode()
        return response

    monkeypatch.setattr(requests.Session, "send", transport)
    if outcome == "ok":
        send_sms("13800000001", "012345", "login", aliyun)
    else:
        with pytest.raises(BusinessException) as error:
            send_sms("13800000001", "012345", "login", aliyun)
        assert error.value.status_code == 503
        assert not any(v in str(error.value) for v in ("13800000001", "012345", "fake-sms-key"))
    assert not any(v in caplog.text for v in ("13800000001", "012345", "fake-sms-key"))
    assert len(seen) == 1
    request, options = seen[0]
    uri = urlsplit(request.url)
    assert uri.scheme == "https" and uri.hostname == "dysmsapi.aliyuncs.com"
    assert request.method == "POST" and request.headers["x-acs-action"] == "SendSms"
    assert request.headers["Authorization"] and options["verify"] and options["timeout"] == (3, 8)
    query = parse_qs(uri.query)
    assert query["PhoneNumbers"] == ["13800000001"] and query["SignName"] == ["本地测试"]
    assert query["TemplateCode"] == ["SMS_123456789"]
    assert json.loads(query["TemplateParam"][0]) == {"otp": "012345"}


def test_tencent_requires_its_own_credentials_and_app_id(monkeypatch, aliyun):
    monkeypatch.setenv("SMS_PROVIDER", "tencent")
    monkeypatch.setenv("TENCENT_SMS_SECRET_ID", "fake-id")
    monkeypatch.setenv("TENCENT_SMS_SECRET_KEY", "fake-key")
    monkeypatch.setenv("TENCENT_SMS_SIGN_NAME", "本地测试")
    monkeypatch.setenv("TENCENT_SMS_LOGIN_TEMPLATE_ID", "123456")
    monkeypatch.setenv("TENCENT_SMS_SDK_APP_ID", "")
    assert not SmsConfig.load().enabled
    monkeypatch.setenv("TENCENT_SMS_SDK_APP_ID", "1234567")
    config = SmsConfig.load()
    assert config.enabled and config.ready and config.secret_key == "fake-key"
    assert config.register_template == config.login_template == "123456"


def test_unselected_provider_retains_site_limits_but_cannot_send(aliyun, monkeypatch):
    monkeypatch.setenv("SMS_AUTH_ENABLED", "false")
    monkeypatch.setenv("SMS_PROVIDER", "")
    config = SmsConfig.load()
    assert (config.enabled, config.ready) == (False, False)
    assert (config.ttl, config.daily_limit) == (300, 99)
    assert config.secret_id == config.secret_key == ""
