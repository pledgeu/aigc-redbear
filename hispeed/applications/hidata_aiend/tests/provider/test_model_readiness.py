from fastapi import FastAPI
from fastapi.testclient import TestClient

from applications.hidata_aiend.src.controller import model_readiness_controller as controller
from applications.hidata_aiend.src.utils.exception import BusinessException, business_exception_handler


def test_private_readiness_resolves_real_registry_without_contacting_upstream(monkeypatch):
    app = FastAPI()
    app.include_router(controller.router)
    app.add_exception_handler(BusinessException, business_exception_handler)
    monkeypatch.setenv("AIEND_INTERNAL_SERVICE_SECRET", "test-service")
    monkeypatch.setenv("TOKEN6688_AUDIO_API_KEY", "demo-audio-secret")
    monkeypatch.setenv("TOKEN6688_API_KEY", "demo-video-secret")
    monkeypatch.setenv("TOKEN6688_VIDEO_API_KEY", "")
    music = {"provider": "token6688_audio", "model": "suno-music", "modality": "audio"}
    video = {"provider": "token6688", "model": "magi-2", "modality": "video"}
    request = {"models": [music, video, {**music, "modality": "video"},
                          {**music, "model": "unregistered"}, {**video, "provider": "openai_images_v1"},
                          {**video, "provider": "token6688_video", "model": "token6688-viduq4"}]}
    with TestClient(app) as client:
        assert client.post("/internal/model-readiness", json=request).status_code == 403
        response = client.post("/internal/model-readiness", json=request, headers={"X-Service-Secret": "test-service"})
        assert response.status_code == 200, response.text
        assert response.json()["data"]["items"] == [
            {**music, "task_types": ["text_to_audio"]}, {**video, "task_types": ["image_to_video", "text_to_video"]}]
        assert "demo-" not in response.text
        monkeypatch.setenv("TOKEN6688_AUDIO_API_KEY", "")
        assert client.post("/internal/model-readiness", json={"models": [music]},
                           headers={"X-Service-Secret": "test-service"}).json()["data"] == {"items": []}


def test_tts_requires_voice_credentials_and_resolved_handler(monkeypatch):
    from types import SimpleNamespace
    ref = controller.ModelReference(provider="huoshanfangzhou", model="doubao-seed-tts-2-0", modality="audio")
    context = SimpleNamespace(model_code=ref.model, provider_code=ref.provider)
    handler = SimpleNamespace(MODEL_HANDLERS={ref.model: object()})
    for key in ("HUOSHANFANGZHOU_API_KEY", "HUOSHANFANGZHOU_ENDPOINT"):
        monkeypatch.setenv(key, "test-configured")
    monkeypatch.setattr(controller.FACTORIES["audio"], "get_model", lambda _: (handler, context))
    monkeypatch.delenv("HUOSHANFANGZHOU_VOICE_API_KEY", raising=False)
    assert controller.describe(ref) == []
    monkeypatch.setenv("HUOSHANFANGZHOU_VOICE_API_KEY", "test-voice")
    assert controller.describe(ref) == ["text_to_audio"]
    handler.MODEL_HANDLERS.clear()
    assert controller.describe(ref) == []
    assert controller.describe(ref.model_copy(update={"model": "doubao-seed-icl-2-0"})) == []


def test_manage_client_internal_contract_and_no_supplier_calls(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.config import aiend_client as client_module
    from types import SimpleNamespace

    app = FastAPI()
    app.include_router(controller.router)
    app.add_exception_handler(BusinessException, business_exception_handler)
    monkeypatch.setenv("AIEND_INTERNAL_SERVICE_SECRET", "demo-internal")
    monkeypatch.setenv("TOKEN6688_API_KEY", "demo-api-key")
    service = client_module.AiendClient()
    service.base_url = "http://aiend.test"
    with TestClient(app) as server:
        def transport(url, *, json, headers, timeout, allow_redirects, proxies):
            assert not allow_redirects and not any(proxies.values())
            assert url == "http://aiend.test/internal/model-readiness"
            assert headers["X-Service-Secret"] == "demo-internal" and timeout[1] == 20
            result = server.post("/internal/model-readiness", json=json, headers=headers)
            return SimpleNamespace(ok=result.is_success, json=result.json, status_code=result.status_code)
        monkeypatch.setattr(client_module.requests, "post", transport)
        if hasattr(service, "session"):
            monkeypatch.setattr(service.session, "post", transport)
        ref = {"provider": "token6688", "model": "magi-2", "modality": "video"}
        assert service.describe_models([ref]) == {"items": [{**ref, "task_types": ["image_to_video", "text_to_video"]}]}
