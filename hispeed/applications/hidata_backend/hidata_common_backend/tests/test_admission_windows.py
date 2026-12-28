"""Compare recent and long-running windows across applications, including old links."""
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenApplication, OpenGeneration
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.service import open_platform_operations
from applications.hidata_backend.hidata_common_backend.src.service.open_platform_limits import enforce_submission_limits
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


@pytest.mark.parametrize("rpm,application,account,expected", [
    (3, 3, 4, None),
    (2, 2, 3, "提交过于频繁"),
    (3, 2, 3, "应用的在途"),
    (3, 3, 3, "账户的开放平台在途"),
])
def test_owner_counts_distinct_windows_in_one_query(environment, monkeypatch, rpm, application, account, expected):
    owner = environment.user
    selected = OpenApplication.objects.create(owner=owner, name="selected")
    sibling = OpenApplication.objects.create(owner=owner, name="sibling")
    unrelated = OpenApplication.objects.create(owner=User.objects.create(account="other-owner"), name="unrelated")
    caller = SimpleNamespace(user_id=owner.pk, app_id=selected.pk)
    now = timezone.now()
    monkeypatch.setattr(timezone, "now", lambda: now)
    monkeypatch.setattr(open_platform_operations, "entitlement", lambda _: {
        "submissions_per_minute": rpm, "application_concurrency": application, "account_concurrency": account,
    })
    for n, (app, status, age) in enumerate([
        (selected, "success", 60), (selected, "success", 17), (selected, "processing", 300),
        (selected, "pending", 6), (sibling, "processing", 2), (unrelated, "processing", 1),
    ]):
        task = GenerateTask.objects.create(user=app.owner, task_id=f"GT{n}", task_type="text_to_video", status=status)
        GenerateTask.objects.filter(pk=task.pk).update(created_at=now - timedelta(seconds=age))
        OpenGeneration.objects.create(application=app, task=task, public_model="video", source="api",
                                      idempotency_digest=str(n), request_hash="test")
    OpenGeneration.objects.create(application=selected, public_model="video", source="api",
                                  idempotency_digest="provisional", request_hash="test")
    with transaction.atomic(), CaptureQueriesContext(connection) as queries:
        if expected is None:
            enforce_submission_limits(caller)
        else:
            with pytest.raises(BusinessException) as failure:
                enforce_submission_limits(caller)
            assert expected in failure.value.message
            assert failure.value.status_code == 429
            assert failure.value.retry_after == (43 if rpm == 2 else 5)
    assert sum("open_generations" in query["sql"] for query in queries) == 1
