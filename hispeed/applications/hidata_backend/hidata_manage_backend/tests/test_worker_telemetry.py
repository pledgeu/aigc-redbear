from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()

from applications.hidata_backend.hidata_manage_backend.src.service import (
    worker_telemetry_service as service,
)


def test_only_replied_consumers_are_assigned_to_target_queues():
    report = service.consumer_report(
        {
            "generation@a": [{"name": "generate"}],
            "maintenance@b": [{"name": "maintain"}],
            "unrelated@c": [{"name": "other"}],
            "invalid": None,
        },
        "generate",
        "maintain",
    )
    assert report["available"]
    assert [w["instance"] for w in report["workers_by_lane"]["video"]] == [
        "generation@a"
    ]
    assert (
        report["workers_by_lane"]["interactive"] == report["workers_by_lane"]["video"]
    )
    assert [w["instance"] for w in report["recovery_workers"]] == ["maintenance@b"]
    assert len(report["workers"]) == 3


def test_no_reply_is_unknown_not_healthy_empty_workers():
    report = service.consumer_report(None, "generate", "maintain")
    assert report["available"] is False
    assert report["error"] == "no_worker_replies"
    assert report["workers"] == []


def test_cached_samples_expire_and_age_without_requery(monkeypatch):
    clock = [100.0]
    calls = []
    monkeypatch.setattr(service, "_cached_at", None)
    monkeypatch.setattr(service, "_cached_report", None)
    monkeypatch.setattr(service, "monotonic", lambda: clock[0])

    def inspect():
        calls.append(True)
        return service.consumer_report(
            {"worker": [{"name": "g"}, {"name": "m"}]}, "g", "m"
        )

    monkeypatch.setattr(service, "_inspect_consumers", inspect)
    service.worker_telemetry()
    clock[0] += 10
    sample = service.worker_telemetry()
    assert sample["sample_age_seconds"] == 10
    assert sample["workers_by_lane"]["video"][0]["age_seconds"] == 10
    assert sample["recovery_workers"][0]["age_seconds"] == 10
    assert len(calls) == 1
    clock[0] += 6
    assert service.worker_telemetry()["sample_age_seconds"] == 0
    assert len(calls) == 2


def test_broker_failure_is_bounded_and_never_exposes_credentials(monkeypatch):
    monkeypatch.setattr(service, "_cached_at", None)
    monkeypatch.setattr(service, "_cached_report", None)

    def fail():
        raise OSError("redis://secret-user:secret-password@host")

    monkeypatch.setattr(service, "_inspect_consumers", fail)
    report = service.worker_telemetry()
    assert report["error"] == "inspection_unavailable"
    assert not report["available"]
    assert "secret" not in str(report)
