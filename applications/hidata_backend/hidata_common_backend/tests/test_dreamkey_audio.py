"""The same task and worker payload contract is used by both Canvas backends."""
from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_common_backend.src.schema.generation_schema import GenerateTaskInputFileSchema
from applications.hidata_backend.hidata_common_backend.src.service.files_service import FileService
from applications.hidata_backend.hidata_common_backend.src.service.generation_provider_payload import build_generation_provider_payload
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.providers import dreamkey


def video_model(code=dreamkey.CODE):
    return SimpleNamespace(
        code=code, name=code, model_type="video", input_types=["text", "image", "video", "audio"],
        output_types=["video"], provider=SimpleNamespace(code="dreamkey" if code == dreamkey.CODE else "ark"),
    )


def validate(model, task_type, roles):
    rule = GenerateService._validate_model_and_task(model, task_type)
    files = [GenerateTaskInputFileSchema(file_id=i, role=role) for i, role in enumerate(roles, 1)]
    return GenerateService._validate_input_files(7, files, rule, model, task_type)


@pytest.mark.parametrize(("task_type", "visuals", "audio_count"), [
    ("text_to_video", [], 0),
    ("text_to_video", [], 1),
    ("text_to_video", [], 10),
    ("image_to_video", ["reference_image"], 2),
    ("video_to_video", ["reference_video"], 0),
    ("video_to_video", ["input_video"], 1),
    ("video_to_video", ["reference_image", "reference_video"], 2),
])
def test_dreamkey_worker_receives_all_references_in_order(monkeypatch, task_type, visuals, audio_count):
    model = video_model()
    roles = visuals + ["reference_audio"] * audio_count
    records = [
        SimpleNamespace(id=i, file_type=role.split("_")[-1], metadata={"duration": 2})
        for i, role in enumerate(roles, 1)
    ]

    def owned_files(user_id, file_ids, allowed_file_types, **kwargs):
        assert user_id == 7 and file_ids == [record.id for record in records]
        assert all(record.file_type in allowed_file_types for record in records)
        if not visuals:
            assert allowed_file_types == {"audio"}
        return records

    monkeypatch.setattr(FileService, "validate_input_files", owned_files)
    pairs = validate(model, task_type, roles)
    assert [item.role for item, _ in pairs] == roles
    snapshots = [
        {"role": item.role, "file_id": record.id, "file_type": record.file_type,
         "public_url": f"https://example.invalid/{record.id}", "duration": 2}
        for item, record in pairs
    ]
    payload = build_generation_provider_payload(SimpleNamespace(
        model=model, task_type=task_type, prompt="A pond", negative_prompt=None,
        input_files=snapshots, params={"duration": 5, "generate_audio": False, "generation_mode": "omni_reference"},
    ))
    assert payload["model"] == dreamkey.CODE
    assert payload.get("audios", []) == [f"https://example.invalid/{i}" for i in range(len(visuals) + 1, len(roles) + 1)]
    assert len(payload.get("videos", [])) == sum(role.endswith("_video") for role in visuals)
    assert len(payload.get("images", [])) == visuals.count("reference_image")
    assert payload["generate_audio"] is False


@pytest.mark.parametrize(("task_type", "roles", "reason"), [
    ("text_to_video", ["reference_audio"] * 11, "最多允许10"),
    ("text_to_video", ["reference_image"], "不支持文件角色"),
    ("text_to_video", ["reference_video"], "不支持文件角色"),
    ("image_to_video", ["first_frame", "reference_audio"], "首尾帧"),
    ("video_to_video", ["reference_audio"], "视频"),
    ("video_to_video", ["reference_video"] + ["reference_audio"] * 11, "10"),
])
def test_dreamkey_rejects_invalid_materials_before_quoting(task_type, roles, reason):
    with pytest.raises(BusinessException, match=reason):
        validate(video_model(), task_type, roles)


def test_dreamkey_does_not_relax_other_models_or_skip_file_type_checks(monkeypatch):
    monkeypatch.setattr(FileService, "validate_input_files", lambda **_: [SimpleNamespace(id=1, file_type="image")])
    with pytest.raises(BusinessException, match="不匹配"):
        validate(video_model(), "text_to_video", ["reference_audio"])
    with pytest.raises(BusinessException, match="最多允许0"):
        validate(video_model("doubao-seedance-2-5"), "text_to_video", ["reference_audio"])
    generic = video_model()
    del generic.code
    assert GenerateService._validate_model_and_task(generic, "text_to_video")["max_files"] == 0


@pytest.mark.parametrize(("width", "height", "invalid"), [
    (1080, 347, True), (1080, 324, True), (399, 1000, True), (400, 1000, False),
    (2500, 1000, False), (2501, 1000, True), (None, None, False), (0, 300, False),
])
def test_dreamkey_checks_owned_reference_ratio_before_billing(monkeypatch, width, height, invalid):
    from applications.hidata_backend.hidata_common_backend.src.service.canvas_submission_failure import rejection_message

    files = [SimpleNamespace(id=i, file_type="image", metadata={"width": 1024, "height": 683}) for i in range(1, 7)]
    files[2].metadata = {"width": width, "height": height}
    files.append(SimpleNamespace(id=7, file_type="audio", metadata={"duration": 15.267755}))
    monkeypatch.setattr(FileService, "validate_input_files", lambda **_: files)
    roles = ["reference_image"] * 6 + ["reference_audio"]
    if invalid:
        with pytest.raises(BusinessException) as error:
            validate(video_model(), "image_to_video", roles)
        assert error.value.status_code == 400
        assert rejection_message(error.value.message) == "参考图宽高比需在 0.4 至 2.5 之间，请补边或更换图片。"
        assert rejection_message(error.value.message + " private") == "当前算力紧张，请稍后重试。"
    else:
        assert len(validate(video_model(), "image_to_video", roles)) == len(roles)
