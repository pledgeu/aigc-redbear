import pytest

from applications.hidata_backend.hidata_common_backend.src.config.provider_timeout import (
    job_submit_read_timeout,
)


@pytest.mark.parametrize("family", ["nano-banana-2", "nano-banana-pro", "nano-banana-2-1", "gpt-image-2", "gpt-image-2-5"])
@pytest.mark.parametrize("mode", ["text-to-image", "image-edit"])
def test_apiyi_inline_result_outlives_reference_downloads_and_generation(family, mode):
    assert job_submit_read_timeout(f"apiyi/{family}-{mode}") >= 630
    assert job_submit_read_timeout(f"wavespeed/{family}-{mode}") == 75


@pytest.mark.parametrize("model, minimum", [
    ("azure_openai/azure-gpt-image-2-image-edit", 630),
    ("azure-gpt-image-2-image-edit", 630),
    ("gpt-image-2-text-to-image", 630),
    ("huoshanfangzhou/doubao-seedream-5-0-lite", 630),
    ("doubao-seedream-5-0-pro", 630),
    ("tencent_hunyuan/hy-image-3-0", 630),
    ("video-subtitle-erase", 600),
])
def test_existing_synchronous_routes_keep_sufficient_wait(model, minimum):
    assert job_submit_read_timeout(model) >= minimum


@pytest.mark.parametrize("model", [None, "", "nano-banana-2-1-image-edit", "wavespeed/unknown", "doubao-seedance-2-0"])
def test_async_routes_keep_short_submission_wait(model):
    assert job_submit_read_timeout(model) == 75


@pytest.mark.parametrize("model", [
    "jinchuan-seedance-2-5", "jinchuan/jinchuan-seedance-2-5",
    "jinchuan/jinchuan-seedance-2-0-fast", "jinchuan/jinchuan-kling-4",
])
def test_fullcup_submit_wait_outlasts_adapter_transport(model):
    # FullCup can accept a paid task while waiting up to 120s to return its ID.
    # The backend must not abandon that response at the generic 75s deadline.
    assert job_submit_read_timeout(model) >= 140


@pytest.mark.parametrize("model", [
    "jinchuan-seedance-2-5",
    "jinchuan/jinchuan-seedance-2-5",
])
def test_fullcup_seedance_25_completion_wait_allows_provider_queue(model):
    from applications.hidata_backend.hidata_common_backend.src.config.provider_timeout import (
        job_completion_timeout,
    )

    assert job_completion_timeout(model, 2700) == 7200
    assert job_completion_timeout(model, 9000) == 9000


@pytest.mark.parametrize("action,model,expected", [
    ("submit", "jinchuan/jinchuan-seedance-2-5", 150),
    ("submit", "huoshanfangzhou/doubao-seedance-2-0", 75),
    ("submit", "moma/moma-seedance-2-0", 150),
    ("submit", "keling/kling-image-3-0", 150),
    ("submit", "minimax/minimax-h3", 150),
    ("submit", "osprey/osprey-minimax-h3", 150),
    ("submit", "rayix/rayix-minimax-h3", 150),
    ("submit", "rayix/rayix-seedance-2-0", 75),
    ("submit", "tencent_tokenhub/hy-video-1-5", 150),
    ("submit", "tencent_tokenhub/hy-image-3-0", 630),
    ("poll", "jinchuan/jinchuan-seedance-2-5", 30),
    ("poll", "rayix/rayix-seedance-2-0", 30),
    ("poll", "huoshanfangzhou/doubao-seedance-2-0", 30),
    ("poll", "xiaojuzi/xiaojuzi-seedance-2-5-full", 180),
])
def test_actual_internal_http_request_uses_job_timeout(monkeypatch, action, model, expected):
    from types import SimpleNamespace
    from applications.hidata_backend.hidata_common_backend.src.config import aiend_client as module
    calls = []
    monkeypatch.setattr(module.requests, "post", lambda **kw: calls.append(kw) or SimpleNamespace(
        ok=True, json=lambda: {"success": True, "code": 200, "data": {"provider_task_id": "accepted"}}))
    module.aiend_client._post("/internal/provider-jobs", {"action": action, "model": model})
    assert calls[0]["timeout"][1] == expected


@pytest.mark.parametrize("value,expected", [(None, 5), ("invalid", 5), (float("nan"), 5),
                                           (float("inf"), 5), (-1, 2), (1, 2), (10, 10), (999, 60)])
def test_poll_intervals_cannot_spin_or_sleep_indefinitely(value, expected):
    from applications.hidata_backend.hidata_common_backend.src.config.provider_timeout import job_poll_delay
    assert job_poll_delay({"poll_after_seconds": value}) == expected
