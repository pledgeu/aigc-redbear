from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from django.db import connections, transaction
from django.db.backends.base.base import BaseDatabaseWrapper
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.service import media_name_service as naming

_ensure_connection = BaseDatabaseWrapper.ensure_connection


@pytest.fixture
def files(monkeypatch):
    alias = 'media_name_test'
    connections.databases[alias] = {**connections.databases['default'], 'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:', 'OPTIONS': {}}
    connection = connections[alias]
    monkeypatch.setattr(connection, 'ensure_connection', lambda: _ensure_connection(connection))
    with connection.schema_editor() as editor:
        editor.create_model(User)
        editor.create_model(File)
    User.objects.using(alias).bulk_create([User(id=id, account=f"fixture-{id}") for id in (1, 2)])
    objects = File.objects.using(alias)
    for id, owner, kind in [(1, 1, 'image'), (2, 1, 'video'), (3, 2, 'image')]:
        objects.create(id=id, user_id=owner, file_name=f'hash-{id}.bin', original_name=f'upload-{id}.bin', file_type=kind,
                       storage_path=f'hidata_ai/users/{owner}/{id}.bin', public_url=f'https://media.example.test/{id}.bin',
                       metadata={'width': 100, 'library_favorite': True, 'source': 'generated'})
    monkeypatch.setattr(naming, 'File', SimpleNamespace(objects=objects))
    monkeypatch.setattr(naming.FileService, '_validate_active_user', lambda _: SimpleNamespace(role='user'))
    monkeypatch.setattr(naming.OssUtil, 'extract_managed_object_key', lambda _: None)
    def rename(body, user=1):
        with transaction.atomic(using=alias):
            return naming.rename_media.__wrapped__(user, naming.MediaNameRequest.model_validate(body))
    try:
        yield objects, rename
    finally:
        connection.close()
        del connections[alias]
        del connections.databases[alias]


@pytest.mark.parametrize('file_id,name', [(1, '红色冬衣女主'), (2, '女主走入雪景')])
def test_rename_is_persisted_by_file_identity_without_changing_storage(files, file_id, name):
    objects, rename = files
    before = objects.get(pk=file_id)
    result = rename({'url': f'/api/upload/content/{file_id}?thumbnail=true', 'name': name})
    stored = objects.get(pk=file_id)
    assert result == {'file_id': file_id, 'name': name}
    assert stored.metadata == {**before.metadata, 'library_name': name}
    assert (stored.original_name, stored.file_name, stored.storage_path, stored.public_url) == (
        before.original_name, before.file_name, before.storage_path, before.public_url)


def test_old_generated_node_url_without_file_id_maps_to_its_owned_file(files):
    objects, rename = files
    assert rename({'url': 'https://media.example.test/2.bin?signature=expired', 'name': '旧视频的新名称'})['file_id'] == 2
    assert objects.get(pk=2).metadata['library_name'] == '旧视频的新名称'


@pytest.mark.parametrize('identity', [{'file_id': 3}, {'url': '/api/upload/content/3'}, {'file_id': 1, 'url': '/api/upload/content/2'}, {'url': 'https://unknown.example.test/missing'}])
def test_foreign_missing_and_conflicting_file_mappings_do_not_write(files, identity):
    objects, rename = files
    before = list(objects.order_by('id').values_list('metadata', flat=True))
    with pytest.raises(naming.BusinessException) as exc:
        rename({**identity, 'name': '不允许覆盖'})
    assert exc.value.status_code == 404
    assert list(objects.order_by('id').values_list('metadata', flat=True)) == before


def test_ambiguous_url_cannot_rename_an_arbitrary_file(files):
    objects, rename = files
    objects.filter(pk=2).update(public_url='https://media.example.test/1.bin')
    with pytest.raises(naming.BusinessException):
        rename({'url': 'https://media.example.test/1.bin', 'name': '不能猜文件'})
    assert rename({'file_id': 1, 'url': 'https://media.example.test/1.bin', 'name': '明确映射'})['file_id'] == 1


@pytest.mark.parametrize('name', ['', '   ', 'bad\nname', 'x' * 201])
def test_invalid_names_are_rejected(name):
    with pytest.raises(ValidationError):
        naming.MediaNameRequest(name=name, file_id=1)


def test_project_viewer_cannot_write(files, monkeypatch):
    objects, rename = files
    monkeypatch.setattr(naming.FileService, '_validate_active_user', lambda _: SimpleNamespace(role='project_viewer'))
    with pytest.raises(naming.BusinessException) as exc:
        rename({'file_id': 1, 'name': '只读'})
    assert exc.value.status_code == 403
    assert 'library_name' not in objects.get(pk=1).metadata
