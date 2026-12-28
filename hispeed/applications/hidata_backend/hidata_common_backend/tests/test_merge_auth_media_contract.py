"""Offline checks for the migrated public auth and local composition contracts."""
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import TypeAdapter, ValidationError
from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel
from applications.hidata_backend.hidata_common_backend.src.schema.auth_schema import AuthRegisterRequest
from applications.hidata_backend.hidata_common_backend.src.schema.phone_auth_schema import PhoneRegisterRequest
from applications.hidata_backend.hidata_common_backend.src.schema.media_composition_schema import CanvasMergeVideosRequest
from applications.hidata_backend.hidata_common_backend.src.service import video_compose_service as media
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


def test_invalid_phone_registration_cannot_fall_back_to_password_registration():
    registration = TypeAdapter(PhoneRegisterRequest | AuthRegisterRequest)
    with pytest.raises(ValidationError):
        registration.validate_python(dict(account="tester", password="password", phone="13800000000", code="123456", agreed_to_terms=False))
    assert isinstance(registration.validate_python(dict(account="tester", password="password")), AuthRegisterRequest)


def test_composition_uses_only_owned_files(monkeypatch):
    calls = []
    monkeypatch.setattr(media.oss_util, "extract_managed_object_key", lambda url: None)
    monkeypatch.setattr(media.File.objects, "filter", lambda **query: calls.append(query) or [])
    with pytest.raises(BusinessException, match="当前账号"):
        media.VideoComposeService._resolve_owned_media(42, ["/api/upload/content/99"], {"video"})
    assert calls == [dict(user_id=42, status=1, file_type__in={"video"}, id__in={99})]


def test_merge_preserves_repeated_clips_and_canonical_task_identity(monkeypatch):
    service = media.VideoComposeService
    urls = ["/api/upload/content/1", "/api/upload/content/2", "/api/upload/content/1"]
    payload = CanvasMergeVideosRequest(video_urls=urls)
    files = {url: SimpleNamespace(id=i + 1) for i, url in enumerate(dict.fromkeys(urls))}
    monkeypatch.setattr(service, "_resolve_owned_media", lambda *args: files)
    monkeypatch.setattr(service, "_binary", lambda name: name)
    monkeypatch.setattr(service, "_download_media", lambda records, directory: {url: directory / f"source-{record.id}.mp4" for url, record in records.items()})
    clips = []
    def normalize(source, target, *args):
        clips.append(source.name)
        target.write_bytes(b"offline clip")
    monkeypatch.setattr(service, "_normalize", normalize)
    monkeypatch.setattr(service, "_run", lambda command: Path(command[-1]).write_bytes(b"offline merged video"))
    monkeypatch.setattr(media.oss_util, "prepare_upload", lambda **kwargs: dict(key="owned/result.mp4", file_name="result.mp4", url="https://oss.example/owned/result.mp4"))
    monkeypatch.setattr(media.oss_util, "upload_prepared_stream", lambda *args: None)
    monkeypatch.setattr(media.transaction, "atomic", nullcontext)
    created = {}
    for model in (media.File, media.GenerateTask, media.GenerateTaskOutput, media.UserAsset):
        def create(_model=model, **fields):
            # Instantiate the real Django model so obsolete field names fail here.
            value = _model(**fields)
            value.pk = 123
            created[_model.__name__] = value
            return value
        monkeypatch.setattr(model.objects, "create", create)
    # FileMapper now enforces storage quota before the persistence boundary.
    # This composition contract keeps real models but replaces persistence.
    from applications.hidata_backend.hidata_common_backend.src.mapper.files_mapper import FileMapper
    monkeypatch.setattr(FileMapper, "create_file", lambda record: media.File.objects.create(**{
        field.attname: getattr(record, field.attname)
        for field in record._meta.fields if not field.primary_key
    }))
    result = service.merge(42, payload.video_urls, payload.ratio, [])
    assert clips == ["source-1.mp4", "source-2.mp4", "source-1.mp4"]
    assert result["task_id"] == created["GenerateTask"].task_id
    assert isinstance(result["task_id"], str)
    assert result["video_url"] == "/api/upload/content/123"
    assert created["GenerateTask"].status == "success"
