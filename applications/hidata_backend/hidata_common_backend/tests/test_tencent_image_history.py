# ruff: noqa: E402
from datetime import timedelta
from types import SimpleNamespace as Row
from unittest.mock import Mock

import pytest
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()
from django.db.backends.base.base import BaseDatabaseWrapper

from applications.hidata_backend.hidata_common_backend.src.service import (
    tencent_image_history as history,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


@pytest.fixture(autouse=True)
def no_database(monkeypatch):
    def denied(*a, **kw):
        raise AssertionError("No live database")

    monkeypatch.setattr(BaseDatabaseWrapper, "ensure_connection", denied)


@pytest.fixture
def store(monkeypatch):
    model = Row(code=history.MODEL, provider=Row(code="tencent_tokenhub"))
    file = Row(id=91, storage_path="hidata_ai/users/7/images/" + "a" * 32 + ".png")
    parent = Row(
        id=1,
        task_id="parent1",
        model=model,
        params={},
        prompt="old prompt",
        created_at=timezone.now(),
        input_files=[],
    )
    tasks = {"parent1": parent}
    files = {91: file}
    task_query = Mock()
    task_query.select_related.return_value = task_query
    task_query.filter.side_effect = lambda **kw: Row(
        first=lambda: tasks.get(kw["task_id"])
    )
    monkeypatch.setattr(history.GenerateTask, "objects", task_query)
    file_query = Mock()
    file_query.filter.side_effect = lambda **kw: Row(first=lambda: files.get(kw["id"]))
    monkeypatch.setattr(history.File, "objects", file_query)
    output_query = Mock()
    output_query.filter.return_value.order_by.return_value.values_list.return_value = [
        91
    ]
    monkeypatch.setattr(history.GenerateTaskOutput, "objects", output_query)
    signed = Mock(side_effect=lambda path: "https://owned.example/signed/" + path)
    monkeypatch.setattr(history.ShowcaseStorage, "build_access_url", signed)
    return Row(
        model=model,
        parent=parent,
        tasks=tasks,
        files=files,
        task_query=task_query,
        file_query=file_query,
        outputs=output_query,
        signed=signed,
    )


def test_quote_counts_history_then_worker_signs_and_does_not_duplicate_current_images(
    store,
):
    params = {"parent_task_id": "parent1"}
    inputs = []
    history.prepare_history_quote(7, store.model, params, inputs)
    assert len(inputs) == 1 and inputs[0]["role"] == "reference_image"
    assert inputs[0]["tencent_history"] and "public_url" not in inputs[0]
    store.signed.assert_not_called()
    builder = Mock(return_value={"images": []})
    result = history.build_history_payload(
        Row(user_id=7, model=store.model, params=params, input_files=inputs), builder
    )
    assert builder.call_args.args[0].input_files == []
    messages = result["provider_options"]["history"]
    assert messages[0]["content"][0]["text"] == "old prompt"
    assert messages[1]["role"] == "assistant"
    assert messages[1]["content"][0]["image_url"]["url"].startswith(
        "https://owned.example/signed/"
    )
    store.task_query.filter.assert_called_with(
        task_id="parent1", user_id=7, status="success"
    )
    store.file_query.filter.assert_called_with(
        id=91, user_id=7, status=1, file_type="image", storage_type="oss"
    )


@pytest.mark.parametrize("raw", [{"history": []}, {"session": "provider-session"}])
def test_raw_provider_history_session_rejected(store, raw):
    with pytest.raises(BusinessException):
        history.resolve_history(7, store.model, {"provider_options": raw}, [])


@pytest.mark.parametrize(
    "change",
    [
        "missing",
        "wrong_model",
        "wrong_provider",
        "expired",
        "no_output",
        "deleted_file",
        "cycle",
        "sixth_round",
    ],
)
def test_unowned_invalid_expired_or_unbounded_history_rejected(store, change):
    if change == "missing":
        store.tasks.clear()
    elif change == "wrong_model":
        store.parent.model = Row(code="other", provider=store.model.provider)
    elif change == "wrong_provider":
        store.parent.model = Row(code=history.MODEL, provider=Row(code="other"))
    elif change == "expired":
        store.parent.created_at = timezone.now() - timedelta(hours=13)
    elif change == "no_output":
        store.outputs.filter.return_value.order_by.return_value.values_list.return_value = []
    elif change == "deleted_file":
        store.files.clear()
    elif change == "cycle":
        store.parent.params = {"parent_task_id": "parent1"}
    elif change == "sixth_round":
        for i in range(1, 6):
            store.tasks[f"parent{i}"] = Row(
                id=i,
                task_id=f"parent{i}",
                model=store.model,
                params={"parent_task_id": f"parent{i + 1}"} if i < 5 else {},
                prompt="p",
                created_at=timezone.now(),
                input_files=[],
            )
    with pytest.raises(BusinessException):
        history.resolve_history(7, store.model, {"parent_task_id": "parent1"}, [])


def test_twenty_image_total_bound(store):
    with pytest.raises(BusinessException):
        history.resolve_history(
            7, store.model, {"parent_task_id": "parent1"}, [{}] * 20
        )


def test_worker_revalidates_and_rejects_changed_frozen_files(store):
    params = {"parent_task_id": "parent1"}
    inputs = []
    history.prepare_history_quote(7, store.model, params, inputs)
    store.parent.prompt = "changed after quote"
    with pytest.raises(BusinessException):
        history.build_history_payload(
            Row(user_id=7, model=store.model, params=params, input_files=inputs), Mock()
        )


def test_worker_rejects_unpriced_history(store):
    params = {"parent_task_id": "parent1"}
    inputs = []
    history.prepare_history_quote(7, store.model, params, inputs)
    with pytest.raises(BusinessException):
        history.build_history_payload(
            Row(user_id=7, model=store.model, params=params, input_files=[]), Mock()
        )


def test_parent_inputs_are_owned_resolved_and_billed(store):
    store.parent.input_files = [
        {"id": 91, "public_url": "https://supplier.invalid/expired"}
    ]
    params = {"parent_task_id": "parent1"}
    inputs = []
    history.prepare_history_quote(7, store.model, params, inputs)
    assert len(inputs) == 2
    result = history.build_history_payload(
        Row(user_id=7, model=store.model, params=params, input_files=inputs),
        Mock(return_value={}),
    )
    assert "supplier.invalid" not in str(result)
    assert len(result["provider_options"]["history"][0]["content"]) == 2


def test_other_models_reject_parent_id_but_ordinary_requests_unchanged(store):
    model = Row(code="other", provider=Row(code="other"))
    with pytest.raises(BusinessException):
        history.resolve_history(7, model, {"parent_task_id": "parent1"}, [])
    task = Row(user_id=7, model=model, params={}, input_files=[])
    builder = Mock(return_value={"safe": True})
    assert history.build_history_payload(task, builder) == {"safe": True}
    store.task_query.filter.assert_not_called()


def test_prepare_generation_quote_receives_history_images_for_pricing(
    store, monkeypatch
):
    from applications.hidata_backend.hidata_common_backend.src.service import (
        generation_service as generation,
        model_access_service,
    )

    store.model.default_params = {}
    store.model.model_type = "image"
    store.model.pricing_config = {"fixed": "configured"}
    monkeypatch.setattr(
        model_access_service, "select_generation_model", lambda *args: store.model
    )
    monkeypatch.setattr(
        generation.GenerateService, "_validate_model_and_task", lambda **kw: {}
    )
    monkeypatch.setattr(
        generation.GenerateService, "_validate_input_files", lambda **kw: []
    )
    pricing = Mock(return_value=Row(point=10))
    monkeypatch.setattr(generation.PricingService, "calculate_quote", pricing)
    request = Row(
        model_code=history.MODEL,
        task_type="text_to_image",
        params={"parent_task_id": "parent1"},
        input_files=[],
        prompt="new prompt",
    )
    _, params, inputs, _ = generation.GenerateService._prepare_generation_request(
        7, request
    )
    assert len(pricing.call_args.kwargs["input_files"]) == 1
    assert pricing.call_args.kwargs["input_files"][0]["role"] == "reference_image"
    assert history.FINGERPRINT in params


def test_five_round_history_is_supported(store):
    for i in range(1, 5):
        store.tasks[f"parent{i}"] = Row(
            id=i,
            task_id=f"parent{i}",
            model=store.model,
            params={"parent_task_id": f"parent{i + 1}"} if i < 4 else {},
            prompt=f"round{i}",
            created_at=timezone.now(),
            input_files=[],
        )
    turns, files = history.resolve_history(
        7, store.model, {"parent_task_id": "parent1"}, []
    )
    assert len(turns) == 4 and len(files) == 4
    assert turns[0]["prompt"] == "round4"
