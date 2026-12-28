"""Private objects and SQLite are fixtures only. No external storage access."""
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from django.db import transaction
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment, make_app  # noqa: F401
from applications.hidata_backend.hidata_common_backend.tests.test_generation_delivery_safety import (
    check_delivered, check_reserved, delivery,  # noqa: F401
)
from applications.hidata_backend.hidata_common_backend.tests.test_open_upload_tickets import (
    _expired, _issue, direct_upload,  # noqa: F401
)
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask, GenerateTaskOutput
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenApplicationFile
from applications.hidata_backend.hidata_common_backend.src.service import (
    file_purge_service as purge, open_upload_service as uploads, provider_result_checkpoint as stage,
    storage_lifecycle as lifecycle, storage_quota_service as quota,
)
from applications.hidata_backend.hidata_common_backend.src.service.files_service import FileService
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


@pytest.fixture(autouse=True)
def retention(monkeypatch):
    monkeypatch.setattr(lifecycle.settings, "FILE_DELETE_GRACE_DAYS", 7)


def stored(env, **changes):
    name = uuid4().hex + ".png"
    old = timezone.now() - timedelta(days=365)
    values = dict(user=env.user, file_name=name, original_name=name, file_type="image", file_ext=".png",
                  mime_type="image/png", file_size=12, storage_type="oss", status=2,
                  storage_path=f"hidata_ai/users/{env.user.pk}/images/{name}",
                  metadata={"lifecycle": {"deleted_at": old.isoformat(), "purge_after": old.isoformat(),
                                          "purge_attempts": 0, "purge_status": "scheduled"}})
    return File.objects.create(**{**values, **changes})


def test_input_acceptance_and_delete_check_each_other(environment, monkeypatch):  # noqa: F811
    env = environment
    record = stored(env, status=1)
    task = GenerateTask.objects.create(user=env.user, task_id="GT-INPUT", task_type="image_to_video",
        input_files=[{"id": record.pk, "private_open_object_key": record.storage_path}])
    with transaction.atomic():
        lifecycle.lock_input_records(task)
    with pytest.raises(BusinessException) as blocked:
        FileService.delete_user_file(env.user.pk, record.pk)
    assert blocked.value.status_code == 409
    task.status = "success"
    task.save(update_fields=["status"])
    FileService.delete_user_file(env.user.pk, record.pk)
    record.refresh_from_db()
    with pytest.raises(BusinessException), transaction.atomic():
        lifecycle.lock_input_records(task)
    with pytest.raises(BusinessException):
        FileService.build_access_url(record)
    monkeypatch.setattr(FileService, "_build_file_response", lambda row: row)
    assert FileService.restore_user_file(env.user.pk, record.pk).status == 1


@pytest.mark.parametrize("reason", ["alias", "path", "input", "app", "output", "short_grace", "invalid_date"])
def test_references_and_untrusted_markers_prevent_purge(environment, monkeypatch, reason):  # noqa: F811
    env = environment
    row = stored(env)
    if reason == "alias":
        stored(env, storage_path=row.storage_path, status=1)
    if reason == "path":
        row.storage_path = row.storage_path.replace(f"/{env.user.pk}/", "/99999/")
    if reason in ("input", "output"):
        task = GenerateTask.objects.create(user=env.user, task_id="GT-REFERENCED", task_type="image_to_video")
        if reason == "input":
            task.input_files = [{"private_open_object_key": row.storage_path}]
            task.save(update_fields=["input_files"])
        else:
            GenerateTaskOutput.objects.create(user=env.user, task=task, output_type="image", file=row)
    if reason == "app":
        path, _ = make_app(env, "file-owner")
        OpenApplicationFile.objects.create(application_id=path.split("/")[-1], file=row)
    if reason == "short_grace":
        row.metadata["lifecycle"].update(deleted_at=timezone.now().isoformat(), purge_after=timezone.now().isoformat())
    if reason == "invalid_date":
        row.metadata["lifecycle"]["deleted_at"] = "invalid"
    row.save(update_fields=["storage_path", "metadata"])
    remove = Mock()
    monkeypatch.setattr(purge, "remove_file", remove)
    assert purge.FilePurgeService.purge_due_files(dry_run=False)["due"] == 0
    remove.assert_not_called()


def test_local_deleted_file_cleanup_requires_claim_and_is_idempotent(environment, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setenv("HISPEED_LOCAL_STORAGE_DIR", str(tmp_path))
    record = stored(environment, storage_type="local")
    record.metadata["hispeed_local"] = True
    record.save(update_fields=["metadata"])
    path = tmp_path / record.storage_path
    path.parent.mkdir(parents=True)
    path.write_bytes(b"local")
    assert purge.FilePurgeService.purge_due_files()["due"] == 1
    assert path.exists()
    with pytest.raises(RuntimeError), transaction.atomic():
        purge.FilePurgeService.purge_due_files(dry_run=False)
    assert path.exists()
    assert purge.FilePurgeService.purge_due_files(dry_run=False)["purged"] == 1
    assert not path.exists()
    assert purge.FilePurgeService.purge_due_files(dry_run=False)["examined"] == 0
    record.refresh_from_db()
    assert record.status == 3 and record.public_url is None


def test_storage_claim_fences_earlier_cleanup_and_limits_failures(environment, monkeypatch):  # noqa: F811
    record = stored(environment)
    first = purge.FilePurgeService._claim(record.pk, timezone.now() - timedelta(hours=1))
    second = purge.FilePurgeService._claim(record.pk, timezone.now())
    assert not purge.FilePurgeService._finish(first)
    assert purge.FilePurgeService._finish(second, "TimeoutError")
    remove = Mock(side_effect=OSError("sensitive SDK text"))
    monkeypatch.setattr(purge, "remove_file", remove)
    for _ in range(5):
        purge.FilePurgeService.purge_due_files(dry_run=False)
    assert remove.call_count == 3
    record.refresh_from_db()
    assert record.metadata["lifecycle"]["purge_status"] == "manual" and "sensitive" not in str(record.metadata)
    with pytest.raises(BusinessException) as blocked:
        FileService.restore_user_file(environment.user.pk, record.pk)
    assert blocked.value.status_code == 409


def test_expired_pending_ticket_refuses_app_link_and_caps_retries(direct_upload, monkeypatch):  # noqa: F811
    from applications.hidata_backend.hidata_common_backend.scripts.review_storage import review

    env, _, _ = direct_upload
    path, key = make_app(env, "direct")
    first, second = [File.objects.get(pk=_issue(env, key, b"gif").json()["file_id"]) for _ in range(2)]
    for row in (first, second):
        _expired(row)
    OpenApplicationFile.objects.create(application_id=path.split("/")[-1], file=first)
    remove = Mock(side_effect=TimeoutError("opaque path"))
    monkeypatch.setattr(uploads.oss_util, "delete_object", remove)
    assert review(expired_uploads=True) == {"unverified": 2, "pending_cleanup": 0, "manual_review": 0}
    remove.assert_not_called()
    for _ in range(6):
        review(expired_uploads=True, apply=True)
    first.refresh_from_db()
    second.refresh_from_db()
    assert first.status == 0
    assert remove.call_count == 5 and all(call.args[0] == second.storage_path for call in remove.call_args_list)
    assert second.metadata["direct_upload"]["cleanup"]["state"] == "manual"
    assert review(expired_uploads=True) == {"unverified": 1, "pending_cleanup": 0, "manual_review": 1}


@pytest.mark.parametrize("url", ["http://files.example.test", "https://user@files.example.test/", "https://files.example.test:84"])
def test_invalid_upload_signature_not_returned_or_charged(direct_upload, monkeypatch, url):  # noqa: F811
    env, _, _ = direct_upload
    _, key = make_app(env, "invalid-endpoint")
    signed = SimpleNamespace(method="PUT", signed_headers={}, url=url)
    monkeypatch.setattr(uploads, "direct_upload_signer", lambda: SimpleNamespace(presign=lambda *a, **kw: signed))
    monkeypatch.setattr(uploads.oss_util, "delete_object", Mock())
    response = _issue(env, key, b"gif")
    assert response.status_code == 503 and url not in response.text
    assert not File.objects.filter(status=0).exists()


def test_private_local_staging_verifies_bytes_and_bounds_work(monkeypatch, tmp_path):
    monkeypatch.setenv("HISPEED_LOCAL_STORAGE_DIR", str(tmp_path))
    remote = Mock(side_effect=AssertionError("Unexpected cloud upload"))
    monkeypatch.setattr(stage, "_put_blob", remote)
    body = "A" * (stage.INLINE_LIMIT // 2 + 8)
    result = {"images": [{"b64_json": body}], "audios": [{"base64": body}]}
    saved = stage.compact_provider_result(result, user_id=1, task_id=8)
    assert stage.compact_provider_result(result, user_id=1, task_id=8) == saved
    blob = saved[stage.MARKER]
    assert blob["store"] == "local" and blob["bytes"] < stage.MAX_BLOB_BYTES
    path = tmp_path / blob["key"]
    assert path.is_file() and path.stat().st_mode & 0o077 == 0
    assert not list(tmp_path.rglob("*.part"))
    assert stage.restore_provider_result(saved, user_id=1, task_id=8) == result
    with pytest.raises(ValueError):
        stage.restore_provider_result(saved, user_id=2, task_id=8)
    with stage._STAGE_SLOTS, stage._STAGE_SLOTS:
        assert stage.compact_provider_result(result, user_id=1, task_id=9) == result
    path.write_bytes(b"corrupt")
    with pytest.raises(ValueError):
        stage.restore_provider_result(saved, user_id=1, task_id=8)
    assert stage.compact_provider_result(result, user_id=1, task_id=8) == result
    assert path.read_bytes() == b"corrupt"
    remote.assert_not_called()


def test_legacy_negative_bytes_never_create_capacity(environment, monkeypatch):  # noqa: F811
    monkeypatch.setattr(quota, "membership_for_user", lambda _: {"tier": "none", "storage_limit_gb": 1})
    monkeypatch.setattr(quota, "is_internal_staff", lambda _: False)
    for status, size in [(1, 100), (0, 12), (1, -45), (2, 80)]:
        stored(environment, status=status, file_size=size)
    assert quota.storage_usage(environment.user.pk)["used_bytes"] == 112


def test_paid_checkpoint_survives_quota_exhaustion_without_resubmission(delivery, monkeypatch):  # noqa: F811
    from applications.hidata_backend.hidata_common_backend.src.service import generation_service as generation

    removed = Mock()
    monkeypatch.setattr(generation.oss_util, "delete_object", removed)
    with monkeypatch.context() as exhausted:
        exhausted.setattr(quota, "ensure_storage_available", Mock(side_effect=BusinessException("容量不足", 403)))
        generation.GenerateService.execute_task(delivery.task.pk)
    check_reserved(delivery)
    assert delivery.task.result_summary["_provider_job"]["delivery_failures"] == 1
    removed.assert_called_once_with("outputs/01.png")
    now = timezone.now() + timedelta(minutes=3)
    monkeypatch.setattr(timezone, "now", lambda: now)
    generation.GenerateService.execute_task(delivery.task.pk)
    check_delivered(delivery)
    assert removed.call_count == 1


def test_private_local_objects_are_immutable_and_reject_dangling_links(tmp_path, monkeypatch):
    from io import BytesIO
    from applications.hidata_backend.hidata_common_backend.src.service import open_local_storage as local

    monkeypatch.setenv("HISPEED_LOCAL_STORAGE_DIR", str(tmp_path))
    first = local.prepare_upload(user_id=1, file_type="image", suffix=".png")
    second = local.prepare_upload(user_id=2, file_type="image", suffix=".png")
    local.upload_stream(BytesIO(b"first"), first["key"], 5)
    with pytest.raises(FileExistsError):
        local.upload_stream(BytesIO(b"other"), first["key"], 5)
    (tmp_path / second["key"]).symlink_to(tmp_path / first["key"])
    with pytest.raises(ValueError):
        local.delete(second["key"])
    assert (tmp_path / first["key"]).read_bytes() == b"first"
    assert not list(tmp_path.rglob("*.part"))


def test_short_download_never_promotes_partial_local_file(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from applications.hidata_backend.hidata_common_backend.src.service import open_local_storage as local

    monkeypatch.setenv("HISPEED_LOCAL_STORAGE_DIR", str(tmp_path))
    monkeypatch.setattr(local, "public_addresses", lambda _: ["93.184.216.34"])
    response = SimpleNamespace(status_code=200, raise_for_status=lambda: None, iter_bytes=lambda: [b"short"],
                               headers={"content-type": "image/png", "content-length": "12"})
    client = Mock()
    client.stream.return_value = nullcontext(response)
    monkeypatch.setattr(local.httpx, "Client", lambda **_: nullcontext(client))
    with pytest.raises(ValueError, match="Incomplete output"):
        local.persist(user_id=9, file_type="image", suffix=".png", source_url="https://files.example.test/image.png")
    assert not any(item.is_file() for item in tmp_path.rglob("*"))
