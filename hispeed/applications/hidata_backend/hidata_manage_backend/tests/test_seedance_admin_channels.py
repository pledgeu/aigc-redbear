"""Exercise isolated admin reads against the independent site's actual task schema."""
import socket
from unittest.mock import patch

import pytest
from django.db import connections
from django.db.backends.sqlite3.base import DatabaseWrapper
from fastapi import FastAPI
from fastapi.testclient import TestClient

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask, GenerateTaskOutput
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_manage_backend.src.controller.logs_controller import router
from applications.hidata_backend.hidata_manage_backend.src.controller.ai_controller import provider_router
from applications.hidata_backend.hidata_manage_backend.src.service.log_service import LogService
from applications.hidata_backend.hidata_manage_backend.src.service.provider_usage_service import ProviderUsageService


@pytest.fixture(autouse=True)
def offline_services(monkeypatch):
    def deny(*args, **kwargs):
        raise AssertionError("No network in accounting tests")

    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket.socket, "connect_ex", deny)
    config = {**connections["default"].settings_dict, "ENGINE": "django.db.backends.sqlite3",
              "NAME": ":memory:", "OPTIONS": {}}
    db = DatabaseWrapper(config, "default")
    monkeypatch.setattr(connections._connections, "default", db)
    with db.schema_editor() as editor:
        for model in (User, AiProvider, AiModel, File, GenerateTask, GenerateTaskOutput):
            editor.create_model(model)
    yield
    db.close()


def test_admin_task_and_cost_reads_require_login():
    app = FastAPI()
    app.include_router(router)
    app.include_router(provider_router)
    with TestClient(app) as client:
        for path in ("logs/tasks", "logs/tasks/GT-test", "aiproviders/usage"):
            assert client.get("/api/admin/" + path).status_code == 401


def test_accounting_and_admin_logs_retain_the_channel_through_compression():
    user = User.objects.create(account="fixture")
    model = AiModel.objects.create(code="dreamkey-seedance-2-5", model_type="video", name="Seedance 2.5",
                                   provider=AiProvider.objects.create(code="dreamkey", name="DreamKey"))

    def create(key, status, receipt, cost=None):
        GenerateTask.objects.create(task_id=key, user=user, model=model, task_type="text_to_video",
            status=status, result_summary=receipt, provider_task_id=None if key == "GT-new" else "job-" + key,
            pricing_snapshot={"settlement_result": {"provider_cost_cny": cost}} if cost else {})

    create("GT-new", "pending", {"_provider_job": {"route": {"provider_code": "dreamkey"}}})
    create("GT-old", "success", {"provider_name": "dreamkey"}, "1.70")
    create("GT-active", "processing", {"_provider_job": {"provider_state": {"seedance_channel": "osprey"}}})
    create("GT-done", "success", {"provider_name": "osprey", "provider_metadata": {"seedance_channel": "osprey"},
                                  "usage": {"provider_cost_cny": "1.7654"}, "url": "private.invalid"}, "999")
    rows = LogService.list_task_logs("all", "doubao-seedance-2-5-260628", None, 10, 0)["items"]
    assert {row["task_id"]: row["provider"] for row in rows} == {
        "GT-new": "渠道未确认", "GT-old": "DreamKey", "GT-active": "枭毅科技", "GT-done": "枭毅科技"}
    assert "private.invalid" not in str(rows) and "job-GT" not in str(rows)
    assert LogService.list_task_logs("all", "GT-done", None, 10, 0)["total"] == 1
    detail = LogService.get_task_log("GT-done")
    assert detail["provider"] == "枭毅科技" and detail["provider_task_id"] == "job-GT-done"
    assert "private.invalid" not in str(detail)
    with patch("applications.hidata_backend.hidata_common_backend.src.mapper.system_mapper.SystemMapper."
               "get_active_config_by_key", return_value=None):
        costs = {row["provider_code"]: row for row in ProviderUsageService.report()["items"]}
    assert costs["osprey"]["estimated_cost_cny"] == "1.77"
    assert costs["osprey"]["pending_count"] == 1
    assert costs["dreamkey"]["settled_cost_cny"] == "1.70"
    assert costs["dreamkey"]["task_count"] == 1
