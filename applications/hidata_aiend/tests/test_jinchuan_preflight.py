from types import SimpleNamespace
import pytest
from applications.hidata_aiend.src.provider.jinchuan import jinchuan_video as video
from applications.hidata_aiend.src.controller import provider_job_controller as controller
from applications.hidata_aiend.src.config import env
from applications.hidata_aiend.src.utils.exception import BusinessException

@pytest.mark.parametrize("endpoint,key,ready", [("", "", False), ("https://example.test", "", False), ("", "test", False), ("https://example.test", "test", True)])
def test_preflight_checks_jinchuan_credentials_without_network(monkeypatch, endpoint, key, ready):
    values = {"JINCHUAN_ENDPOINT": endpoint, "JINCHUAN_API_KEY": key}
    monkeypatch.setattr(video, "get_env", lambda name: values.get(name))
    monkeypatch.setattr(env, "get_env", lambda name, default="": "test-service-secret" if name == "AIEND_INTERNAL_SERVICE_SECRET" else default)
    monkeypatch.setattr(video.httpx, "request", lambda *args, **kwargs: pytest.fail("Preflight must not contact or submit to supplier"))
    monkeypatch.setattr(controller.video_factory, "get_model", lambda code: (video.JinchuanVideo(), SimpleNamespace(provider_code="jinchuan")))
    request = controller.ProviderJobRequest(family="video", model="jinchuan-seedance-2-5", action="check_config")
    if ready:
        assert controller.run_provider_job(request, "test-service-secret").data["configured"] is True
    else:
        with pytest.raises(BusinessException, match="未配置接口地址或密钥"):
            controller.run_provider_job(request, "test-service-secret")
