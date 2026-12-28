"""Short-lived OSS signatures may cross the API boundary, never a durable quote."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()
from applications.hidata_backend.hidata_common_backend.src.service import hispeed_gateway as gateway
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import FileMapper
from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import ShowcaseStorage
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.providers import hispeed


@pytest.fixture
def hub(monkeypatch):
    monkeypatch.setattr(hispeed, "REDBEARHUB", True)
    monkeypatch.setattr(hispeed, "PROVIDER_CODE", "redbearhub")
    monkeypatch.setattr(hispeed, "PREFIX", "redbearhub-")
    monkeypatch.setattr(hispeed, "REQUEST_KEY", "redbearhub_request")
    signer = Mock(return_value="https://media.example.org/new")
    monkeypatch.setattr(ShowcaseStorage, "build_access_url", signer)
    return signer


def quoted_task(monkeypatch, private):
    def local_quote(action, body):
        assert action == "quote"
        inputs = body.pop("inputs")
        return {"quoted_points": 5, "request": {**body, "max_points": 5, "input_files": inputs}}

    monkeypatch.setattr(gateway, "_call", local_quote)
    metadata = {"id": "happywan", "task_type": "text_to_video", "required": [], "parameters": {},
                "file_inputs": {"roles": [{"role": "reference_image", "type": "image", "required": False,
                                            "max_count": 2}]}}
    item = {"role": "reference_image", "file_type": "image", "id": 3}
    inputs = [{**item, "public_url": "https://media.example.org/public"},
              {**item, **private, "public_url": "https://media.example.org/expiring"}]
    request = gateway.quote(metadata, {}, inputs, "场景")
    assert "expiring" not in str(request)
    inputs[1]["public_url"] = None
    return SimpleNamespace(task_id="GTtest", user_id=4, input_files=inputs,
                           model=SimpleNamespace(code=hispeed.local_code("happywan"), model_type="video"),
                           pricing_snapshot={hispeed.REQUEST_KEY: request})


@pytest.mark.parametrize("remix", [False, True])
def test_only_resign_owned_private_material_on_initial_submission(monkeypatch, hub, remix):
    key = "hidata_ai/users/4/image.png"
    source = SimpleNamespace(storage_path=key, metadata={"source": "showcase_remix"})
    owned = Mock(return_value=source)
    monkeypatch.setattr(FileMapper, "get_user_file_by_id", owned)
    task = quoted_task(monkeypatch, {"private_showcase_remix": True} if remix else {"private_open_object_key": key})
    job = Mock(return_value={"state": "submitted", "provider_task_id": "external"})
    monkeypatch.setattr(gateway.aiend_client, "provider_job", job)
    route = {"model_code": task.model.code}
    gateway.advance(task, route, {}, Mock())
    request = job.call_args.args[0]["payload"]["request"]
    assert [i["url"].rsplit("/", 1)[1] for i in request["input_files"]] == ["public", "new"]
    assert "new" not in str(task.pricing_snapshot) and task.input_files[1]["public_url"] is None
    gateway.advance(task, route, {"provider_task_id": "external"}, Mock())
    hub.assert_called_once_with(key, public_endpoint=True)
    assert owned.call_count == int(remix)
    assert job.call_args.args[0]["action"] == "poll" and not job.call_args.args[0]["payload"]


def test_wrong_owner_cannot_be_signed_or_submitted(monkeypatch, hub):
    task = quoted_task(monkeypatch, {"private_open_object_key": "hidata_ai/users/9/image.png"})
    job = Mock()
    monkeypatch.setattr(gateway.aiend_client, "provider_job", job)
    with pytest.raises(BusinessException, match="无权访问"):
        gateway.advance(task, {"model_code": task.model.code}, {}, Mock())
    hub.assert_not_called()
    job.assert_not_called()
