import pytest

from applications.hidata_backend.hidata_common_backend.src.service.provider_job_lifecycle import (
    ProviderSubmissionUnknown,
    advance_provider_job,
    advance_synchronous_result,
)


def test_synchronous_timeout_keeps_unknown_and_recovery_does_not_repeat_paid_post():
    calls, saved = [], {}

    def call():
        calls.append("POST")
        raise TimeoutError("provider may already have received request")

    def persist(job):
        saved.clear()
        saved.update(job)

    with pytest.raises(ProviderSubmissionUnknown) as error:
        advance_synchronous_result(saved={}, call=call, persist=persist)
    persist(error.value.job)
    with pytest.raises(ProviderSubmissionUnknown):
        advance_synchronous_result(saved=saved, call=call, persist=persist)
    assert calls == ["POST"]


def test_synchronous_success_recovery_reuses_completed_result():
    saved = {}

    def persist(job):
        saved.update(job)

    expected = {"images": [{"url": "https://example.com/result.png"}]}
    assert (
        advance_synchronous_result(saved={}, call=lambda: expected, persist=persist)
        == expected
    )
    assert saved["provider_task_id"].startswith("sync-")
    assert (
        advance_synchronous_result(
            saved=saved, call=lambda: pytest.fail("must not resubmit"), persist=persist
        )
        == expected
    )


def advance(saved, call, writes):
    return advance_provider_job(
        family="image",
        model="gpt-image-2-image-edit",
        payload={"prompt": "edit"},
        saved=saved,
        call=call,
        persist=lambda value, **options: writes.append((value, options)),
    )


def test_submit_persists_marker_before_paid_call_and_id_before_defer():
    writes = []

    def submit(request):
        assert writes == [({"phase": "submitting"}, {})]
        assert request["action"] == "submit"
        return {
            "state": "submitted",
            "provider_task_id": "job1",
            "provider_state": {"mode": "image"},
        }

    assert advance({}, submit, writes) is None
    assert writes[-1][0]["provider_task_id"] == "job1"
    assert writes[-1][1] == {"defer": True}


def test_reload_with_known_id_only_polls_and_delivers_result():
    writes = []

    def poll(request):
        assert request["action"] == "poll"
        assert request["provider_task_id"] == "job1"
        assert request["payload"] == {}
        return {
            "state": "completed",
            "provider_task_id": "job1",
            "result": {"images": [{"url": "https://example/a"}]},
        }

    assert advance({"provider_task_id": "job1"}, poll, writes)["images"]


def test_uncertain_post_is_never_automatically_repeated_or_refunded():
    writes = []
    with pytest.raises(ProviderSubmissionUnknown):
        advance({}, lambda _: (_ for _ in ()).throw(TimeoutError()), writes)
    assert writes[-1] == ({"phase": "unknown"}, {"unknown": True})
    with pytest.raises(ProviderSubmissionUnknown):
        advance(writes[-1][0], lambda _: pytest.fail("duplicate paid POST"), writes)


def test_poll_network_failure_defers_same_id():
    writes = []
    saved = {"provider_task_id": "job1", "provider_state": {"mode": "image"}}
    assert (
        advance(saved, lambda _: (_ for _ in ()).throw(TimeoutError()), writes) is None
    )
    assert writes == [(saved, {"defer": True})]


def test_poll_terminal_failure_is_not_retried():
    class Failure(Exception):
        status_code = 422
        terminal_task_id = "job1"

    with pytest.raises(Failure):
        advance(
            {"provider_task_id": "job1"}, lambda _: (_ for _ in ()).throw(Failure()), []
        )


def test_paid_submission_checkpoint_failure_retains_known_id():
    def persist(job, **options):
        if job.get("provider_task_id"):
            raise OSError("database connection lost")

    with pytest.raises(ProviderSubmissionUnknown) as error:
        advance_provider_job(
            family="image",
            model="edit",
            payload={},
            saved={},
            call=lambda _: {"state": "submitted", "provider_task_id": "paid-1"},
            persist=persist,
        )
    assert error.value.job["provider_task_id"] == "paid-1"


@pytest.mark.parametrize("status", [401, 403, 404, 429, 502])
def test_poll_auth_or_transport_errors_never_refund_or_submit_again(status):
    class Failure(Exception):
        status_code = status

    saved = {"provider_task_id": "paid-1"}
    writes = []
    assert advance(saved, lambda _: (_ for _ in ()).throw(Failure()), writes) is None
    assert writes == [(saved, {"defer": True})]


@pytest.mark.parametrize(
    "response",
    [
        None,
        {"state": "invalid", "provider_task_id": "paid-1"},
        {"state": "completed", "provider_task_id": "paid-1"},
        {"state": "completed", "provider_task_id": "other", "result": {}},
    ],
)
def test_poll_invalid_envelopes_remain_recoverable(response):
    writes = []
    assert advance({"provider_task_id": "paid-1"}, lambda _: response, writes) is None
    assert writes[-1][1] == {"defer": True}


def test_provider_submit_to_restart_to_completion_only_one_post(monkeypatch):
    from dataclasses import asdict

    from applications.hidata_aiend.src.provider.wavespeed.ws_image.ws_image import (
        WsImage,
    )
    from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
    from applications.hidata_aiend.src.schema.provider_schema import ProviderContext

    calls = []
    polls = iter(["processing", "completed"])

    def transport(method, path, **options):
        calls.append(method)
        return {
            "data": {
                "id": "durable-1",
                "status": "created" if method == "POST" else next(polls),
                "outputs": ["https://media.example/output.png"],
            }
        }

    handler = WsImage()
    monkeypatch.setattr(handler.client, "request", transport)
    context = ProviderContext(
        provider_code="wavespeed",
        model_code="gpt-image-2-image-edit",
        model_id="openai/gpt-image-2/edit",
    )

    def adapter(request):
        if request["action"] == "submit":
            return asdict(
                handler.submit_job(
                    ImageGenerateRequest(
                        model=context.model_code,
                        prompt="edit",
                        images=["https://media.example/input.png"],
                    ),
                    context,
                )
            )
        return asdict(
            handler.poll_job(
                request["provider_task_id"], request["provider_state"], context
            )
        )

    checkpoint = {}

    def persist(job, **options):
        checkpoint.clear()
        checkpoint.update(job)

    result = None
    for _ in range(3):
        result = advance_provider_job(
            family="image",
            model=context.model_code,
            payload={},
            saved=dict(checkpoint),
            call=adapter,
            persist=persist,
        )
    assert calls == ["POST", "GET", "GET"]
    assert result["images"] == [{"url": "https://media.example/output.png"}]


def test_completed_checkpoint_reuses_result_without_any_provider_call():
    saved = {
        "phase": "completed",
        "provider_task_id": "original",
        "result": {"images": [{"url": "https://example.com/owned.png"}]},
    }
    writes = []

    def forbidden(_):
        raise AssertionError("Completed provider request must not POST or poll again")

    assert advance(saved, forbidden, writes) == saved["result"]
    assert writes == []


@pytest.mark.parametrize("saved", [
    {"phase": "polling"},
    {"phase": "completed", "result": None},
    {"phase": "unrecognized"},
    {"phase": "rejected"},
    {"phase": "ready", "reconciliation_required": True},
    {"phase": "ready", "result": {"images": []}},
    {"phase": "asset_preparing", "asset_wait_started_at": 1},
])
def test_invalid_checkpoint_never_authorizes_a_new_submission(saved):
    def forbidden(*args, **kwargs):
        pytest.fail("ambiguous checkpoint may already represent a paid request")

    with pytest.raises(ProviderSubmissionUnknown):
        advance_synchronous_result(saved=saved, call=forbidden, persist=forbidden)
    with pytest.raises(ProviderSubmissionUnknown):
        advance(saved, forbidden, [])


def test_synchronous_route_cannot_submit_again_when_only_paid_id_remains():
    with pytest.raises(ProviderSubmissionUnknown):
        advance_synchronous_result(
            saved={"provider_task_id": "sync-previous"},
            call=lambda: pytest.fail("paid request replayed"),
            persist=lambda *_: pytest.fail("checkpoint replaced"),
        )


def test_completed_response_with_mismatched_inner_id_keeps_original_poll_target():
    saved = {"phase": "polling", "provider_task_id": "paid-1", "provider_state": {"voice_id": "v1"}}
    writes = []
    response = {"state": "completed", "provider_task_id": "paid-1",
                "result": {"provider_task_id": "someone-else"}}
    assert advance(saved, lambda _: response, writes) is None
    job, options = writes[-1]
    assert options == {"defer": True}
    assert job["provider_task_id"] == "paid-1" and job["provider_state"] == saved["provider_state"]
    assert "result" not in job


def test_configured_media_poll_outage_uses_bounded_jitter_and_resets_after_recovery():
    from applications.hidata_backend.shared.providers.open_media_protocol import TERMINAL_FAILURE_CODE
    writes = []

    def advance_poll(saved, call):
        assert advance_provider_job(
            family="audio", model="media", payload={}, saved=saved, call=call,
            persist=lambda job, **kwargs: writes.append(job), terminal_failure_code=TERMINAL_FAILURE_CODE,
        ) is None
        return writes[-1]

    def unavailable(request):
        assert request["action"] == "poll" and request["provider_task_id"] == "paid-1"
        raise TimeoutError()

    saved = {"provider_task_id": "paid-1"}
    for ceiling in [10, 20, 40, 60, 60, 60]:
        saved = advance_poll(saved, unavailable)
        assert ceiling / 2 <= saved["poll_after_seconds"] <= ceiling
    pending = advance_poll(saved, lambda _: {"provider_task_id": "paid-1", "state": "processing"})
    assert "poll_error_count" not in pending
    assert advance_poll(pending, unavailable)["poll_error_count"] == 1
