from unittest.mock import Mock

import pytest

from applications.hidata_aiend.src.factory.video_factory import VideoFactory
from applications.hidata_aiend.src.provider.tencent_vod import jobs
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_backend.hidata_common_backend.src.config.model_capabilities import get_model_capabilities
from applications.hidata_backend.hidata_common_backend.src.service.provider_job_lifecycle import (
    advance_provider_job, provider_family, ProviderSubmissionUnknown,
)


@pytest.mark.parametrize("version,maximum", [("1-0", 15), ("1-5", 30)])
def test_registry_catalog_and_payload_agree(monkeypatch, version, maximum):
    monkeypatch.delenv(f"TENCENT_VOD_VEGA_VIDEO_{version.replace('-', '_')}_PRO_MODEL", raising=False)
    code = f"wand-vega-video-{version}-pro"
    handler, context = VideoFactory().get_model(code)
    assert VideoFactory().get_model(f"tencent_vod/{code}")[1] == context
    assert context.provider_code == "tencent_vod"
    assert provider_family("video_to_video", "tencent_vod") == "video"
    capabilities = get_model_capabilities(code)
    assert capabilities["durations"] == list(range(4, maximum + 1))
    for resolution in capabilities["resolutions"]:
        payload = handler.build_payload(VideoGenerateRequest(
            model=code, prompt="海浪", resolution=resolution, duration=maximum,
            ratio="16:9", generate_audio=False,
        ), context)
        assert (payload["ModelName"], payload["ModelVersion"]) == ("wand-vega-video", version.replace("-", ".") + "-pro")
        assert payload["OutputConfig"]["Duration"] == maximum
        assert payload["OutputConfig"]["Resolution"] == resolution.upper()
        assert payload["OutputConfig"]["AudioGeneration"] == "Disabled"
    with pytest.raises(BusinessException):
        handler.build_payload(VideoGenerateRequest(model=code, prompt="x", duration=maximum + 1), context)


def test_frames_and_multimodal_references_use_vod_roles():
    code = "wand-vega-video-1-5-pro"
    handler, context = VideoFactory().get_model(code)
    frames = [{"url": "https://example.com/first.png", "role": "first_frame"},
              {"url": "https://example.com/last.png", "role": "last_frame"}]
    payload = handler.build_payload(VideoGenerateRequest(model=code, prompt="x", images=frames), context)
    assert [file["Usage"] for file in payload["FileInfos"]] == ["FirstFrame", "LastFrame"]
    assert "AspectRatio" not in payload["OutputConfig"]
    payload = handler.build_payload(VideoGenerateRequest(
        model=code, prompt="x", images=[{"url": "https://example.com/ref.png"}],
        videos=["https://example.com/ref.mp4"], audios=["https://example.com/ref.mp3"],
        generate_audio=True,
    ), context)
    assert [file["Category"] for file in payload["FileInfos"]] == ["Image", "Video", "Audio"]
    assert all(file["Usage"] == "Reference" for file in payload["FileInfos"])
    assert payload["OutputConfig"]["AudioGeneration"] == "Enabled"


@pytest.mark.parametrize("version,params", [
    ("1-0", {"duration": 3}),
    ("1-0", {"images": [{"url": "https://example.com/ref.png"}] * 10}),
    ("1-5", {"resolution": "480p"}),
    ("1-5", {"videos": ["https://example.com/ref.mp4"] * 11}),
    ("1-5", {"audios": ["https://example.com/ref.mp3"]}),
    ("1-5", {"images": [{"url": "https://example.com/end.png", "role": "last_frame"}]}),
    ("1-5", {"images": [{"url": "https://example.com/start.png", "role": "first_frame"}],
               "videos": ["https://example.com/ref.mp4"]}),
])
def test_invalid_requests_rejected_before_submission(monkeypatch, version, params):
    call = Mock(side_effect=AssertionError("invalid input must not call VOD"))
    monkeypatch.setattr(jobs.vod_client, "call", call)
    code = f"wand-vega-video-{version}-pro"
    handler, context = VideoFactory().get_model(code)
    with pytest.raises(BusinessException) as error:
        handler.submit_job(VideoGenerateRequest(model=code, prompt="x", **params), context)
    assert error.value.status_code == 400
    call.assert_not_called()


def test_durable_submit_poll_uses_existing_vod_app_and_retains_usage(monkeypatch):
    monkeypatch.setenv("TENCENT_VOD_SUB_APP_ID", "123")
    usage = {"InputSeconds": 2.5, "OutputSeconds": 5, "TotalSeconds": 7.5}
    call = Mock(side_effect=[
        {"TaskId": "task-1", "RequestId": "submit-1"},
        {"TaskType": "AigcVideoTask", "AigcVideoTask": {"TaskId": "task-1", "Status": "PROCESSING"}},
        {"TaskType": "AigcVideoTask", "RequestId": "poll-1", "AigcVideoTask": {
            "TaskId": "task-1", "Status": "FINISH", "ErrCode": 0, "ErrCodeExt": "",
            "Output": {"Usage": usage, "FileInfos": [{"FileUrl": "https://example.com/result.mp4",
                       "MetaData": {"Duration": 5.042, "Width": 1280, "Height": 720}}]},
        }},
    ])
    monkeypatch.setattr(jobs.vod_client, "call", call)
    code = "wand-vega-video-1-5-pro"
    handler, context = VideoFactory().get_model(code)
    job = handler.submit_job(VideoGenerateRequest(model=code, prompt="x"), context)
    assert job.provider_state["provider_code"] == "tencent_vod"
    # In-flight jobs keep their original application even after a config change.
    monkeypatch.setenv("TENCENT_VOD_SUB_APP_ID", "456")
    assert handler.poll_job(job.provider_task_id, job.provider_state, context).state == "processing"
    result = handler.poll_job(job.provider_task_id, job.provider_state, context)
    assert result.state == "completed"
    assert result.result["usage"]["output_video_duration"] == 5.042
    assert result.result["provider_metadata"]["raw_usage"] == usage
    assert [c.args[0] for c in call.call_args_list] == ["CreateAigcVideoTask", "DescribeTaskDetail", "DescribeTaskDetail"]
    assert all(c.args[1]["SubAppId"] == 123 for c in call.call_args_list)


@pytest.mark.parametrize("failure", [
    {"ErrCode": 1, "ErrCodeExt": "InvalidParameter", "Message": "reference too long"},
    {"ErrCode": 0, "ErrCodeExt": "", "Output": {"FileInfos": []}},
])
def test_terminal_failure_stops_backend_polling(monkeypatch, failure):
    monkeypatch.setattr(jobs.vod_client, "call", lambda *args: {
        "TaskType": "AigcVideoTask", "AigcVideoTask": {"TaskId": "task-1", "Status": "FINISH", **failure},
    })
    code = "wand-vega-video-1-0-pro"
    handler, context = VideoFactory().get_model(code)
    with pytest.raises(BusinessException if failure["ErrCode"] else ProviderSubmissionUnknown) as error:
        advance_provider_job(
            family="video", model=code, payload={},
            saved={"provider_task_id": "task-1", "provider_state": {"sub_app_id": 123}},
            call=lambda req: handler.poll_job(req["provider_task_id"], req["provider_state"], context),
            persist=lambda *args, **kwargs: pytest.fail("terminal failure must not schedule another poll"),
        )
    if failure["ErrCode"]:
        assert error.value.status_code == 422
        assert error.value.provider_error["terminal"] is True
    else:
        assert error.value.job["provider_task_id"] == "task-1"
        assert error.value.job["reconciliation_manual_required"] is True
