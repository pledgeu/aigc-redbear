"""Offline RedBear Hub transport and native protocol contracts."""
import json
from unittest.mock import Mock

import httpx
import pytest

from applications.hidata_aiend.src.controller.provider_job_controller import ProviderJobRequest
from applications.hidata_aiend.src.provider.redbearhub import catalog, jobs, payloads
from applications.hidata_aiend.src.utils.exception import BusinessException

SAMPLE = "https://cdn.example.com/input.jpg?expires=234"
OUTPUT = "https://cdn.example.com/out.mp4"
FRAME = "https://cdn.example.com/frame.jpeg"
TASK = "remote-123"
BASE = "https://www.aicrb.com"


def media(role, kind="image"):
    return {"type": kind, "role": role, "url": SAMPLE}


@pytest.fixture
def http(monkeypatch):
    monkeypatch.setenv("REDBEARHUB_API_KEY", "offline-test")
    monkeypatch.delenv("REDBEARHUB_BASE_URL", raising=False)
    monkeypatch.setenv("REDBEARHUB_MODEL_POINTS_JSON", json.dumps({name: 125 for name in catalog.MODEL_IDS}))
    request = Mock()
    monkeypatch.setattr(httpx, "request", request)
    return request


def job(model="seedance2.5", *, params=None, files=None, poll=False, points=125):
    values = {"family": {"kling-image-4.0": "image", "qwen3.6-flash": "text"}.get(model, "video"), "model": "redbearhub/" + model}
    if poll:
        return ProviderJobRequest(**values, action="poll", provider_task_id=TASK, provider_state={"max_points": points})
    request = {"model": model, "prompt": "海边", "parameters": params or {},
               "input_files": files or [], "max_points": points}
    return ProviderJobRequest(**values, action="submit", payload={"task_no": "GT12", "request": request})


@pytest.mark.parametrize("model", sorted(catalog.MODEL_IDS - {"qwen3.6-flash"}))
def test_all_models_submit_and_poll_one_receipt(http, model):
    files = []
    if model.endswith("-video-edit"):
        files = [media("reference_video", "video")]
    if model.endswith(("-i2v", "-r2v")):
        files = [media("reference_image")]
    task = job(model, files=files)
    created = {"id": TASK}
    pending = {"id": TASK, "status": "queued"}
    done = {"id": TASK, "status": "succeeded"}
    if model.startswith("kling-"):
        created = {"code": 0, "data": created}
        pending = {"code": 0, "data": [{"id": TASK, "status": "processing"}]}
        done = {"code": 0, "data": [{**done, "outputs": [{"type": task.family, "url": OUTPUT}]}]}
        path = "/image-generation/kling-image-4.0" if task.family == "image" else "/text-to-video/kling-4.5-preview"
        query = "/tasks?task_ids=" + TASK
    elif model.startswith("happy"):
        done.update(status="completed", output={"video_url": OUTPUT}, metadata={"last_frame_url": FRAME})
        path = "/v1/video/generations"
        query = path + "/" + TASK
    elif model == "magi-2":
        done.update(output={"videoUrl": "https://cdn.example.com/tmp.mp4", "kzVideoUrl": OUTPUT})
        path = "/v2/generations"
        query = path + "/" + TASK
    else:
        done.update(model="Seedance 2.0" if model == "seedance2.0" else model,
                    content={"video_url": OUTPUT, "last_frame_url": FRAME})
        path = "/api/v3/contents/generations/tasks"
        query = path + "/" + TASK
    http.side_effect = [httpx.Response(200, json=value) for value in [created, pending, done]]
    receipt = jobs.run(task)
    assert receipt.state == "submitted" and receipt.provider_task_id == TASK
    assert receipt.provider_state == {"max_points": 125}
    if model == "magi-2":
        assert receipt.poll_after_seconds >= 10
    assert jobs.run(job(model, poll=True)).state == "processing"
    result = jobs.run(job(model, poll=True))
    assert result.state == "completed"
    assert result.result["provider_name"] == "redbearhub"
    assert result.result["usage"] == {"charged_points": 125}
    entry = result.result[task.family + "s"][0]
    assert entry["url"] == OUTPUT
    if model.startswith(("seedance", "happy")):
        assert entry["last_frame_url"] == FRAME
    assert [call.args for call in http.call_args_list] == [
        ("POST", BASE + path), ("GET", BASE + query), ("GET", BASE + query)]
    for call in http.call_args_list:
        assert call.kwargs["follow_redirects"] is False and call.kwargs["trust_env"] is False
        assert call.kwargs["headers"]["Authorization"] == "Bearer offline-test"
    body = http.call_args_list[0].kwargs["json"]
    assert "max_points" not in body and "task_no" not in body
    if model.startswith("kling-"):
        assert "model" not in body
    elif model == "seedance2.0":
        assert body["model"] == "Seedance 2.0"
    else:
        assert body["model"] == model


def test_native_parameter_mapping_and_real_false_values(http):
    def build(model, parameters, *files):
        return catalog.validate_submission(job(model, params=parameters, files=list(files)).payload["request"])

    path, body = build("kling-image-4.0", {"skill": "webpage"}, media("supplier_subject_refer_image"))
    assert path == "/long-image-generation/kling-image-4.0"
    assert body["contents"][-1]["type"] == "subject_refer_image"
    path, body = build("kling-image-4.0", {"result_type": "series", "series_amount": "auto", "watermark": False})
    assert body["settings"]["series_amount"] == "auto" and body["options"]["watermark_info"]["enabled"] is False
    path, body = build("kling-4.5-preview", {}, media("first_frame"), media("last_frame"))
    assert path == "/image-to-video/kling-4.5-preview"
    assert [i["type"] for i in body["contents"]] == ["first_frame", "last_frame", "prompt"]
    _, body = build("happyhorse-1.1-i2v", {}, media("reference_image"))
    assert body["images"] == [SAMPLE] and body["metadata"]["watermark"] == "false"
    _, body = build("happyhorse-1.0-video-edit", {}, media("reference_video", "video"))
    assert json.loads(body["metadata"]["video_urls"]) == [SAMPLE]
    _, body = build("happywan", {"generate_audio": False}, media("reference_image"))
    assert body["input"]["media"][0] == {"type": "reference_image", "url": SAMPLE}
    assert body["parameters"]["reference_task_type"] == "reference" and body["parameters"]["audio"] is False
    _, body = build("magi-2", {"seed": 0, "generate_audio": False}, media("reference_audio", "audio"))
    assert body["seed"] == 0 and body["generateAudio"] is False and body["aspectRatio"] == "16:9"
    assert body["parts"][-1] == {"type": "reference_audio", "audio": {"url": SAMPLE}}
    _, body = build("seedance2.6", {"omni_reference_task_type": "edit"}, media("reference_video", "video"))
    assert body["duration"] == -1 and body["content"][1]["video_url"] == {"url": SAMPLE}
    _, body = build("seedance2.5", {"draft": True})
    assert body["resolution"] == "480p"


@pytest.mark.parametrize("model,params,files", [
    ("kling-image-4.0", {"resolution": "1k"}, []),
    ("kling-image-4.0", {"n": 3, "result_type": "series"}, []),
    ("kling-4.5-preview", {}, [media("last_frame")]),
    ("happywan", {}, [media("first_frame"), media("reference_image")]),
    ("happywan-prime", {"reference_task_type": "edit", "duration": 5}, [media("reference_video", "video")]),
    ("happyhorse-1.1-r2v", {}, []),
    ("seedance2.0", {}, [media("reference_audio", "audio")]),
    ("seedance2.6", {"ratio": "16:9"}, [media("first_frame")]),
    ("seedance2.5", {"draft_task_id": "another-user"}, []),
    ("seedance2.6-s", {"watermark": True}, []),
    ("magi-2", {"callback_url": SAMPLE}, []),
])
def test_invalid_combinations_rejected_before_submit(http, model, params, files):
    with pytest.raises(BusinessException) as error:
        jobs.run(job(model, params=params, files=files))
    assert error.value.submission_rejected and error.value.status_code == 422
    http.assert_not_called()


@pytest.mark.parametrize("url", [
    "https://user@cdn.example.com/x", "https://127.0.0.1/a", "https://[::1]/", "https://localhost/",
    "https://169.254.169.254/", "https://127.1/", "https://0x7f.0.0.1", "https://node.internal/",
    "data:text/html,xx", "https://host.example.com/a#b", "file:///etc/passwd", "https://cdn.example.com:444/a",
])
def test_unsafe_media_is_not_forwarded(http, url):
    with pytest.raises(ValueError):
        payloads.media_url(url)
    with pytest.raises(BusinessException):
        jobs.run(job(files=[{**media("reference_image"), "url": url}]))
    http.assert_not_called()
    http.return_value = httpx.Response(200, json={"id": TASK, "status": "succeeded", "content": {"video_url": url}})
    with pytest.raises(BusinessException) as error:
        jobs.run(job(poll=True))
    assert error.value.status_code == 502 and url not in str(error.value)


def test_invalid_routes_secrets_points_and_origins_never_submit(http, monkeypatch):
    for route in ["redbearhub/../x", "hispeed/seedance2.5", "redbearhub/unknown"]:
        with pytest.raises(BusinessException):
            jobs.validate_route(route)
    for points in [True, 0, -1, 124, 126]:
        with pytest.raises(BusinessException):
            jobs.run(job(points=points))
    for base in ["https://www.aicrb.com/v1/foo", "http://www.aicrb.com/v1", "https://hub.redbearai.com@other.com"]:
        monkeypatch.setenv("REDBEARHUB_BASE_URL", base)
        with pytest.raises(BusinessException):
            jobs.run(job())
    monkeypatch.setenv("REDBEARHUB_BASE_URL", "https://hub.redbearai.com/")
    monkeypatch.setenv("REDBEARHUB_API_KEY", "")
    with pytest.raises(BusinessException):
        jobs.run(job())
    http.assert_not_called()
    monkeypatch.setenv("REDBEARHUB_API_KEY", "offline-test")
    http.return_value = httpx.Response(200, json={"id": TASK})
    jobs.run(job("happywan"))
    assert http.call_args.args[1] == "https://hub.redbearai.com/v1/video/generations"


@pytest.mark.parametrize("response", [httpx.ReadTimeout("sensitive"), httpx.Response(500, json={"error": "sensitive"}),
                                      httpx.Response(200, json={"id": "../x"}), httpx.Response(307)])
def test_ambiguous_submit_never_retried(http, response):
    http.side_effect = [response]
    with pytest.raises(BusinessException) as error:
        jobs.run(job())
    assert error.value.provider_error["submission_uncertain"] and not error.value.submission_rejected
    assert http.call_count == 1 and "sensitive" not in str(error.value)


def test_rejected_uncertain_and_accepted_ids(http):
    http.side_effect = [httpx.Response(400, json={"error": "sensitive"}),
                        httpx.Response(503, json={"id": TASK}), httpx.ConnectTimeout("sensitive")]
    with pytest.raises(BusinessException) as rejected:
        jobs.run(job())
    assert rejected.value.submission_rejected and "sensitive" not in str(rejected.value)
    assert jobs.run(job()).provider_task_id == TASK
    with pytest.raises(BusinessException) as unavailable:
        jobs.run(job())
    assert unavailable.value.submission_rejected


def test_malformed_failure_cannot_finish_different_task(http):
    http.side_effect = [httpx.Response(200, json=row) for row in [
        {"id": "other", "status": "expired"}, {"id": TASK, "model": "seedance2.6", "status": "failed"},
        {"id": TASK, "status": "unknown"}, {"id": TASK, "status": "failed", "error": {"message": "sensitive"}}]]
    for _ in range(3):
        with pytest.raises(BusinessException) as error:
            jobs.run(job(poll=True))
        assert error.value.status_code == 502 and not error.value.provider_error
    with pytest.raises(BusinessException) as terminal:
        jobs.run(job(poll=True))
    assert terminal.value.provider_error["terminal"] and terminal.value.provider_error["provider_task_id"] == TASK
    assert "sensitive" not in repr(terminal.value.provider_error)


def test_sync_text_consumes_only_user_visible_answer_and_local_quote(http):
    reply = {"id": "chatcmpl-123", "model": "qwen3.6-flash", "object": "chat.completion",
             "choices": [{"index": 0, "message": {"role": "assistant", "content": "已收到", "reasoning_content": "hidden"},
                          "finish_reason": "stop"}],
             "usage": {"prompt_tokens": 22, "completion_tokens": 3, "total_tokens": 25, "charged_points": 10000}}
    http.return_value = httpx.Response(200, json=reply)
    done = jobs.run(job("qwen3.6-flash", params={"max_tokens": 128}))
    assert done.state == "completed" and done.provider_task_id == "chatcmpl-123"
    assert done.result["content"] == "已收到" and "hidden" not in repr(done.result)
    assert done.result["usage"] == {"charged_points": 125, "prompt_tokens": 22, "completion_tokens": 3,
                                    "total_tokens": 25}
    assert http.call_count == 1 and http.call_args.args == ("POST", BASE + "/v1/chat/completions")
    assert http.call_args.kwargs["json"] == {"model": "qwen3.6-flash", "max_tokens": 128,
                                            "messages": [{"role": "user", "content": "海边"}],
                                            "enable_thinking": False, "stream": False}


@pytest.mark.parametrize("response", [
    httpx.ReadTimeout("offline"),
    httpx.Response(200, json={"id": "chatcmpl-123", "choices": []}),
    httpx.Response(200, json={"id": "chatcmpl-123", "choices": [{"message": {"role": "assistant",
                                                                            "reasoning_content": "hidden"},
                                                                "finish_reason": "stop"}]}),
])
def test_sync_text_ambiguous_failure_does_not_create_a_poll_or_replay(http, response):
    http.side_effect = [response]
    with pytest.raises(BusinessException) as error:
        jobs.run(job("qwen3.6-flash"))
    assert error.value.provider_error["submission_uncertain"]
    with pytest.raises(BusinessException):
        jobs.run(job("qwen3.6-flash", poll=True))
    assert http.call_count == 1


@pytest.mark.parametrize("params", [{"max_tokens": 4097}, {"max_tokens": 0}, {"enable_thinking": True}, {"stream": True}])
def test_sync_text_rejects_out_of_bounds_arguments(http, params):
    with pytest.raises(BusinessException) as error:
        jobs.run(job("qwen3.6-flash", params=params))
    assert error.value.submission_rejected
    http.assert_not_called()


@pytest.mark.parametrize("model", ["happywan", "happywan-prime"])
def test_aicrb_video_gateway_fields_match_native_happywan_inputs(http, model):
    http.return_value = httpx.Response(200, json={"id": TASK, "status": "queued"})
    jobs.run(job(model, params={"generate_audio": False, "duration": 4, "resolution": "480P", "ratio": "16:9"}))
    body = http.call_args.kwargs["json"]
    assert body["prompt"] == body["input"]["prompt"] == "海边"
    assert body["duration"] == body["parameters"]["duration"] == 4
    assert body["metadata"] == {"resolution": "480P", "ratio": "16:9", "audio": False}
    assert body["parameters"]["audio"] is False


def test_reject_empty_missing_route_before_acceptance(http):
    http.return_value = httpx.Response(404, content=b"")
    with pytest.raises(BusinessException) as error:
        jobs.run(job("kling-image-4.0"))
    assert error.value.submission_rejected and error.value.status_code == 422
    assert http.call_count == 1


def test_submitting_an_accepted_task_cannot_charge_again(http):
    attempted = job()
    attempted.provider_task_id = TASK
    with pytest.raises(BusinessException) as error:
        jobs.run(attempted)
    assert error.value.provider_error["submission_uncertain"]
    http.assert_not_called()


@pytest.mark.parametrize(("model", "fields", "expected"), [
    ("seedance2.0", {"content": {"video_url": OUTPUT}, "duration": 5,
                     "usage": {"completion_tokens": 108900, "total_tokens": 110000, "charged_points": 999,
                               "tool_usage": {"web_search": 2}}},
     {"completion_tokens": 108900, "total_tokens": 110000}),
    ("seedance2.6", {"content": {"video_url": OUTPUT}, "usage": {"total_tokens": 501}},
     {"total_tokens": 501}),
    ("seedance2.5", {"content": {"video_url": OUTPUT},
                     "usage": {"completion_tokens": "100", "total_tokens": 1.5}}, {}),
    ("happywan", {"output": {"video_url": OUTPUT}, "usage": {"duration": 9.4, "charged_points": 0,
                  "output_video_duration": 5.4, "input_video_duration": 4}},
     {"output_video_duration": 5.4, "input_video_duration": 4}),
    ("happywan-prime", {"output": {"video_url": OUTPUT}, "usage": {"duration": 4,
                        "output_video_duration": "4", "input_video_duration": 0}},
     {"output_video_duration": 4, "input_video_duration": 0}),
    ("happyhorse-1.1-i2v", {"output": {"video_url": OUTPUT}, "usage": {"output_video_duration": 5}},
     {"output_video_duration": 5}),
    ("happywan", {"output": {"video_url": OUTPUT}, "usage": {"duration": 8}}, {}),
    ("happywan", {"output": {"video_url": OUTPUT},
                  "usage": {"input_video_duration": 46, "output_video_duration": 0}}, {}),
    ("happywan-prime", {"output": {"video_url": OUTPUT},
                        "usage": {"input_video_duration": 45, "output_video_duration": "45.0"}},
     {"input_video_duration": 45, "output_video_duration": 45}),
    ("kling-4.5-preview", {"outputs": [{"type": "video", "url": OUTPUT, "duration": "5.25"}],
                           "usage": {"input_duration": "3.5"}},
     {"output_video_duration": 5.25, "input_video_duration": 3.5}),
    ("kling-4.5-preview", {"outputs": [{"type": "video", "url": OUTPUT, "duration": 6}]},
     {"output_video_duration": 6}),
    ("kling-image-4.0", {"outputs": [{"type": "image", "url": SAMPLE, "duration": 6}]}, {}),
    ("magi-2", {"output": {"videoUrl": OUTPUT}, "usage": {"duration": 12}}, {}),
])
def test_poll_preserves_only_model_specific_usage(http, model, fields, expected):
    row = {"id": TASK, "status": "completed" if model.startswith("happy") else "succeeded", **fields}
    if model.startswith("kling-"):
        row = {"code": 0, "data": [row]}
    http.return_value = httpx.Response(200, json=row)
    done = jobs.run(job(model, poll=True))
    assert done.state == "completed" and done.provider_task_id == TASK
    assert done.result["usage"] == {"charged_points": 125, **expected}
    assert http.call_count == 1 and http.call_args.args[0] == "GET"


@pytest.mark.parametrize("invalid", [None, False, True, [], {}, -1, 2**63, "NaN", "inf", "5s", "-0.1",
                                      "1e8", "1_000", "0.3.1", float("nan"), float("inf")])
def test_malformed_receipt_does_not_lose_paid_media_or_invent_usage(http, invalid):
    for model, fields in [
        ("seedance2.5", {"content": {"video_url": OUTPUT},
                         "usage": {"completion_tokens": invalid, "total_tokens": invalid}}),
        ("happywan", {"output": {"video_url": OUTPUT}, "status": "completed",
                      "usage": {"duration": 9, "output_video_duration": invalid, "input_video_duration": invalid}}),
    ]:
        row = {"id": TASK, "status": "succeeded", **fields}
        http.return_value = httpx.Response(200, content=json.dumps(row))
        done = jobs.run(job(model, poll=True))
        assert done.state == "completed" and done.result["videos"] == [{"url": OUTPUT}]
        assert done.result["usage"] == {"charged_points": 125}
    assert [call.args[0] for call in http.call_args_list] == ["GET", "GET"]
