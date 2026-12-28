"""Capacity math and the state machine used by pre-upgrade and new workers."""
from dataclasses import replace
from collections import Counter

import pytest

from applications.hidata_aiend.src.provider.dreamkey.polling import poll_window
from applications.hidata_backend.hidata_common_backend.src.service.provider_job_lifecycle import (
    ProviderSubmissionUnknown, advance_provider_job,
)
from applications.hidata_backend.hidata_common_backend.src.utils.provider_execution import ProviderExecutionLost
from scripts.seedance_capacity import Load, poll_budget, size


def test_capacity_preserves_token_scale_and_budgets_for_failures():
    result = size(Load())
    assert result["seedance"]["average_tokens_per_second"] == 38580.25
    assert result["seedance"]["successes_per_month"] == 2575329
    assert result["seedance"]["attempts_per_month"] == 2710873
    assert result["seedance"]["polls_per_job"] == 17
    capacity = result["shared_capacity_including_reserve"]
    assert capacity["in_flight"] == 4380
    assert capacity["submits_per_minute"] == 785
    assert capacity["primary_media_gib"] == 114167
    smaller = size(replace(Load(), tokens_per_success=77260))
    assert smaller["shared_capacity_including_reserve"]["worker_slots"] < capacity["worker_slots"]
    long = size(replace(Load(), upstream_seconds=1200))
    assert long["shared_capacity_including_reserve"]["in_flight"] > 10000
    assert long["seedance"]["monthly_primary_media_gib"] == result["seedance"]["monthly_primary_media_gib"]


@pytest.mark.parametrize("overrides", [
    {"success_rate": 0}, {"success_rate": 1.01}, {"monthly_tokens": -1}, {"reserve_share": 1},
    {"tokens_per_success": 0}, {"days": 0}, {"peak": 0.8}, {"output_mib": float("nan")},
])
def test_capacity_refuses_impossible_targets(overrides):
    with pytest.raises(ValueError):
        Load(**overrides)


def test_deterministic_spread_for_a_synchronized_burst_and_legacy_checkpoints():
    first, checks = Counter(), []
    for n in range(4380):
        key = f"job-{n}"
        step = elapsed = calls = 0
        while elapsed < 300:
            delay, step = poll_window(key, step)
            if not calls:
                first[delay] += 1
            elapsed += delay
            calls += 1
        assert 300 <= elapsed < 324
        checks.append(calls)
    assert set(first) == set(range(5, 10)) and max(first.values()) < 1100
    assert max(checks) <= poll_budget(300) and min(checks) >= 13
    for bad in [None, True, -1, 99, "1", []]:
        assert poll_window("legacy", bad) == poll_window("legacy")


def advance(saved, persist, call):
    return advance_provider_job(family="video", model="dreamkey/dreamkey-seedance-2-5",
        payload={}, saved=saved, call=call, persist=persist)


def test_post_is_durable_before_defer_but_poll_only_needs_one_update():
    writes = []
    def persist(job, **args):
        writes.append((job, args))
    def call(request):
        return {"state": "submitted" if request["action"] == "submit" else "processing",
                "provider_task_id": "accepted", "provider_state": {"poll_step": 2}, "poll_after_seconds": 14}
    advance({}, persist, call)
    assert writes[0][0]["phase"] == "submitting"
    assert writes[1][0]["provider_task_id"] == "accepted" and not writes[1][1]
    assert writes[2][1] == {"defer": True}
    last = writes[-1]
    writes.clear()
    advance(last[0], persist, call)
    assert writes == [last]


@pytest.mark.parametrize("failure", [ProviderExecutionLost, OSError])
def test_lost_poll_cannot_submit_or_issue_second_checkpoint(failure):
    calls = []
    def persist(job, **args):
        calls.append(job["provider_task_id"])
        raise failure("unavailable")
    def call(request):
        assert request["action"] == "poll" and not request["payload"]
        return {"state": "processing", "provider_task_id": "accepted"}
    with pytest.raises(ProviderExecutionLost if failure == ProviderExecutionLost else ProviderSubmissionUnknown):
        advance({"phase": "polling", "provider_task_id": "accepted"}, persist, call)
    assert calls == ["accepted"]


def test_clients_can_ignore_retry_hints_and_still_read_old_jobs():
    from django.utils import timezone
    from applications.hidata_backend.hidata_common_backend.src.service.seedance_service import retry_after
    item = {"status": "running", "created_at": timezone.now().timestamp(), "id": "GTlegacy"}
    assert retry_after(item) == 5
    item["created_at"] -= 31
    assert 15 <= retry_after(item) <= 19
    assert retry_after({**item, "status": "queued"}) == retry_after(item)
    assert retry_after({**item, "status": "succeeded"}) == 5
    assert size(Load(reserve_share=0))["shared_capacity_including_reserve"]["api_qps_with_retry_after"] < 400
