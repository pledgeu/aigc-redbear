"""Exercise each staged native adapter at its vendor GET boundary, offline."""
from importlib import import_module
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.providers.native_receipt import terminal_outcome
from applications.hidata_backend.hidata_common_backend.src.service.provider_job_lifecycle import ASYNC_PROVIDERS


# Each row describes the vendor response shape, not the normalized AIEND reply.
CASES = [
    ("audio", "token6688_audio", "token6688.audio", "SunoAudio", "_request"),
    ("image", "keling", "keling.kl_image.kl_image", "KlImage", "kl_client.request"),
    ("image", "wavespeed", "wavespeed.ws_image.ws_image", "WsImage", "client.request"),
    ("video", "dreamkey", "dreamkey.video", "DreamKeyVideo", "_request"),
    ("video", "token6688", "token6688.magi_video", "MagiVideo", "_request"),
    ("video", "token6688_video", "token6688.video", "TokenVideo", "_request"),
    ("video", "token6688_video_stable", "token6688.video", "StableTokenVideo", "_request"),
    ("video", "huoshanfangzhou", "huoshanfangzhou.hsfz_video.hsfz_video", "HsfzVideo", "client"),
    ("video", "xiaojuzi", "xiaojuzi.xiaojuzi_video", "XiaojuziVideo", "_request"),
    ("video", "apiyi", "apiyi.grok", "GrokVideo", "upstream"),
    ("video", "tencent_vod", "tencent_vod.jobs", "VodJobs", "vod_client.call"),
    ("video", "jinchuan", "jinchuan.jinchuan_video", "JinchuanVideo", "_request"),
    ("video", "keling", "keling.kl_video.kl_video", "KlVideo", "kl_client.request"),
    ("video", "moma", "moma.mm_video.mm_video", "MmVideo", "mm_client.request"),
    ("video", "oasis", "oasis.oas_video.oas_video", "OasVideo", "oas_client.request"),
    ("video", "minimax", "minimax.mx_video.mx_video", "MxVideo", "client.request"),
    ("video", "osprey", "osprey.osprey_video", "OspreyVideo", "client.request"),
    ("video", "wavespeed", "wavespeed.ws_video.ws_video", "WsVideo", "ws_client.request"),
    ("video", "wavespeed", "wavespeed.ws_video.ws_grok_imagine", "WsGrokImagineVideo", "ws_client.request"),
    ("video", "alibailian", "alibailian.albl_video.albl_video", "AlblVideo", "albl_client.request"),
    ("video", "tencent_tokenhub", "tencent_tokenhub.tencent_video", "TencentVideo", "_request"),
    ("video", "rayix", "rayix.rayix_video", "RayixVideo", "_request"),
]


def test_every_staged_route_has_an_adapter_test_or_an_inline_receipt():
    expected = {(kind, provider) for kind, providers in ASYNC_PROVIDERS.items() for provider in providers}
    inline = {("image", "azure_openai"), ("image", "tencent_tokenhub")}
    assert {(kind, provider) for kind, provider, *_ in CASES} | inline == expected


def vendor_reply(provider, kind, identifier):
    task = {"id": identifier, "status": "failed"}
    if not identifier:
        task.pop("id")
    if provider.startswith("token6688"):
        return {**task, "is_final": True}
    if provider == "jinchuan":
        return {"task_id": identifier, "status": "failed"}
    if provider == "keling":
        if kind == "image":
            return {"data": {"task_id": identifier, "task_status": "failed"}}
        return {"data": [task]}
    if provider in ("minimax", "osprey"):
        return {"task": task}
    if provider == "alibailian":
        return {"output": {"task_id": identifier, "task_status": "FAILED"}}
    if provider == "tencent_vod":
        return {"TaskType": "AigcVideoTask",
                "AigcVideoTask": {"TaskId": identifier, "Status": "FINISH", "ErrCode": 1}}
    if provider == "huoshanfangzhou":
        return SimpleNamespace(**task)
    return task


@pytest.mark.parametrize("identifier", [None, "other", "paid"])
@pytest.mark.parametrize("kind,provider,module,adapter,transport", CASES, ids=[case[3] for case in CASES])
def test_only_matching_vendor_id_proves_failure(monkeypatch, kind, provider, module, adapter, transport, identifier):
    module = import_module("applications.hidata_aiend.src.provider." + module)
    handler = getattr(module, adapter)()
    call = Mock(return_value=vendor_reply(provider, kind, identifier))
    if transport == "client":
        handler.client = SimpleNamespace(content_generation=SimpleNamespace(tasks=SimpleNamespace(get=call)))
    elif transport == "upstream":
        monkeypatch.setattr(module, "upstream", call)
    elif transport == "_request":
        monkeypatch.setattr(handler, "_request", call)
    else:
        owner, method = transport.split(".")
        client = getattr(handler if owner == "client" else module, owner)
        monkeypatch.setattr(client, method, call)
    if provider == "tencent_vod":
        handler.kind = kind
    with pytest.raises(BusinessException) as caught:
        handler.poll_job("paid", {"sub_app_id": 42}, SimpleNamespace(model_code="hy-video-1-5"))
    call.assert_called_once()
    error = caught.value
    if identifier == "paid":
        assert error.status_code == 422
        assert terminal_outcome(error.provider_error, "paid") == "failed"
    else:
        assert not error.provider_error.get("terminal")
