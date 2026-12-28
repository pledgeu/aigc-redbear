import base64
import subprocess
from datetime import timedelta
from io import BytesIO
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
import alibabacloud_oss_v2 as oss
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment, make_app, auth
from applications.hidata_backend.hidata_common_backend.src.controller import open_upload_controller as api
from applications.hidata_backend.hidata_common_backend.src.service import open_upload_service as uploads
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenApplicationFile
from applications.hidata_backend.hidata_common_backend.src.service.files_service import file_security_scanner
from applications.hidata_backend.hidata_common_backend.src.config.oss_client import UploadLengthSigner
from applications.hidata_backend.hidata_common_backend.src.service import storage_quota_service
from applications.hidata_backend.hidata_common_backend.src.service.files_service import FileService
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


@pytest.fixture
def direct_upload(environment, monkeypatch):
    env = environment
    env.client.app.include_router(api.router)
    env.client.app.include_router(api.developer_router)
    objects, requests = {}, []
    def sign(request, **kwargs):
        requests.append(request)
        return SimpleNamespace(method='PUT', url='https://private-storage.example/upload?signature=test',
            signed_headers={'Content-Type': request.content_type, 'x-oss-forbid-overwrite': 'true', 'x-oss-object-acl': 'private'})
    monkeypatch.setattr(uploads, 'direct_upload_signer', lambda: SimpleNamespace(presign=sign))
    class Body(BytesIO):
        def iter_bytes(self):
            yield self.read()
    monkeypatch.setattr(uploads.oss_client, 'head_object', lambda request: SimpleNamespace(
        content_length=len(objects[request.key]), etag='fixed-version'))
    monkeypatch.setattr(uploads.oss_client, 'get_object', lambda request: SimpleNamespace(body=Body(objects[request.key])))
    monkeypatch.setattr(file_security_scanner, 'scan_stream', lambda stream: 'clean')
    return env, objects, requests


def _issue(env, key, data):
    return env.external.post('/api/open/v1/files/uploads', headers=auth(key), json={
        'filename': 'pixel.gif', 'size': len(data), 'content_type': 'image/gif'})


def _expired(record, *, seconds_ago=uploads.CLEANUP_GRACE_SECONDS + 60):
    now = timezone.now()
    ticket = record.metadata['direct_upload']
    ticket['expires_at'] = ticket['put_expires_at'] = now.timestamp() - seconds_ago
    record.created_at = now - timedelta(seconds=uploads.TTL_SECONDS + uploads.CLEANUP_GRACE_SECONDS + 60)
    record.save(update_fields=['metadata', 'created_at'])


def _used_bytes(user_id, monkeypatch):
    monkeypatch.setattr(storage_quota_service, 'membership_for_user', lambda user: {
        'storage_limit_gb':1, 'tier':'none', 'label':'Free', 'expires_at':None})
    monkeypatch.setattr(storage_quota_service, 'is_internal_staff', lambda user: False)
    return storage_quota_service.storage_usage(user_id)['used_bytes']


def test_direct_ticket_verifies_bytes_before_application_link_and_cannot_resurrect(direct_upload):
    env, objects, signed = direct_upload
    path, key = make_app(env, 'upload-customer')
    _, other = make_app(env, 'other-app')
    data = base64.b64decode('R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7')
    issued = _issue(env, key, data)
    assert issued.status_code == 201, issued.text
    ticket = issued.json()
    assert ticket['upload']['method'] == 'PUT'
    assert signed[0].forbid_overwrite is True and signed[0].acl == 'private'
    record = File.objects.get(pk=ticket['file_id'])
    assert record.status == 0 and record.public_url is None
    assert not OpenApplicationFile.objects.filter(file=record).exists()
    objects[record.storage_path] = data
    assert env.external.post(ticket['complete_url'], headers=auth(other)).status_code == 404
    complete = env.external.post(ticket['complete_url'], headers=auth(key))
    assert complete.status_code == 200, complete.text
    assert env.external.post(ticket['complete_url'], headers=auth(key)).json()['file_id'] == record.pk
    assert OpenApplicationFile.objects.filter(file=record, application_id=path.split('/')[-1]).count() == 1
    downloaded = env.external.get(ticket['download_url'])
    assert downloaded.status_code == 200 and downloaded.content == data
    assert downloaded.headers['Referrer-Policy'] == 'no-referrer'
    assert env.external.get(ticket['download_url']+'tamper').status_code == 404
    record.refresh_from_db()
    assert record.checksum and record.metadata['malware_scan'] == 'clean'
    record.status = 0
    record.save(update_fields=['status'])
    assert env.external.get(ticket['download_url']).status_code == 404
    record.refresh_from_db()
    assert record.status == 0


def test_fragmented_reference_video_keeps_probed_duration_after_direct_upload(direct_upload, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service.dreamkey_service import (
        ensure_media_info,
    )

    env, objects, _ = direct_upload
    _, key = make_app(env, 'fragmented-video')
    # The movie header has zero duration. ffprobe can measure the fragments.
    data = subprocess.check_output([
        'ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=green:s=854x480:r=24:d=2',
        '-c:v', 'libx264', '-movflags', 'frag_keyframe+empty_moov', '-f', 'mp4', 'pipe:1',
    ])
    issued = env.external.post('/api/open/v1/files/uploads', headers=auth(key), json={
        'filename': 'reference.mp4', 'size': len(data), 'content_type': 'video/mp4'})
    assert issued.status_code == 201, issued.text
    ticket = issued.json()
    record = File.objects.get(pk=ticket['file_id'])
    objects[record.storage_path] = data
    completed = env.external.post(ticket['complete_url'], headers=auth(key))
    assert completed.status_code == 200, completed.text
    record.refresh_from_db()
    assert record.metadata['media_info']['duration'] == 2
    assert record.metadata['duration'] == 2
    assert record.metadata['duration_source'] == 'ffprobe_upload'
    monkeypatch.setattr(uploads.oss_client, 'get_object', lambda _: pytest.fail('unexpected second probe'))
    ensure_media_info(record)


def test_corrupted_or_incomplete_upload_never_becomes_model_input(direct_upload):
    env, objects, _ = direct_upload
    _, key = make_app(env, 'upload-invalid')
    data = b'this is not an image'
    ticket = _issue(env, key, data).json()
    record = File.objects.get(pk=ticket['file_id'])
    objects[record.storage_path] = data
    invalid = env.external.post(ticket['complete_url'], headers=auth(key))
    assert invalid.status_code == 415, invalid.text
    record.refresh_from_db()
    assert record.status == 0 and not OpenApplicationFile.objects.filter(file=record).exists()
    objects[record.storage_path] = b'short'
    assert env.external.post(ticket['complete_url'], headers=auth(key)).status_code == 422


def test_revoke_and_expiry_invalidate_upload_capabilities(direct_upload):
    env, objects, _ = direct_upload
    path, key = make_app(env, 'upload-revoke')
    data = base64.b64decode('R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7')
    ticket = _issue(env, key, data).json()
    record = File.objects.get(pk=ticket['file_id'])
    objects[record.storage_path] = data
    record.metadata['direct_upload']['expires_at'] = 0
    record.save(update_fields=['metadata'])
    assert env.external.post(ticket['complete_url'], headers=auth(key)).status_code == 410
    env.client.post(path+'/keys/'+key['id']+'/revoke')
    assert env.external.get(ticket['download_url']).status_code == 404


def test_console_ticket_uses_session_auth_and_is_completed_before_use(direct_upload):
    env, objects, _ = direct_upload
    path, key = make_app(env, 'console-upload')
    data = base64.b64decode('R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7')
    body = {'filename': 'pixel.gif', 'size': len(data), 'content_type': 'image/gif'}
    assert env.external.post(path+'/files/uploads', json=body).status_code == 401
    response = env.client.post(path+'/files/uploads', json=body)
    assert response.status_code == 201, response.text
    ticket = response.json()
    assert ticket['complete_url'].startswith(path+'/files/uploads/')
    record = File.objects.get(pk=ticket['file_id'])
    objects[record.storage_path] = data
    assert env.client.post(ticket['complete_url']).status_code == 200
    assert env.external.get(ticket['download_url']).content == data
    # Session-issued capabilities also stop working when the owner is disabled.
    env.user.status = 0
    env.user.save(update_fields=['status'])
    assert env.external.get(ticket['download_url']).status_code == 404


def test_upload_ticket_rejects_weak_signing_configuration(direct_upload, monkeypatch):
    env, _, _ = direct_upload
    _, key = make_app(env, 'weak-ticket-secret')
    monkeypatch.setattr(uploads.settings, 'GENERATION_QUOTE_SECRET', 'short')
    issued = _issue(env, key, b'gif')
    assert issued.status_code == 503
    assert not File.objects.exists()


def test_real_sdk_put_signature_binds_length_type_and_immutable_private_object():
    from datetime import datetime, timedelta, timezone
    from urllib.parse import parse_qs
    from alibabacloud_oss_v2.signer import SignerV4
    from alibabacloud_oss_v2.types import HttpRequest, SigningContext

    config = oss.config.load_default()
    config.region = 'cn-hangzhou'
    config.credentials_provider = oss.credentials.StaticCredentialsProvider('test-id', 'test-secret')
    client = oss.Client(config, signer=UploadLengthSigner())
    result = client.presign(oss.models.PutObjectRequest(bucket='hispeed-test', key='private/pixel.gif',
        content_type='image/gif', content_length=43, acl='private', forbid_overwrite=True),
        expires=timedelta(minutes=15))
    query = parse_qs(urlsplit(result.url).query)
    assert query['x-oss-additional-headers'] == ['content-length']
    assert result.signed_headers['Content-Length'] == '43'
    assert result.signed_headers['Content-Type'] == 'image/gif'
    assert result.signed_headers['x-oss-object-acl'] == 'private'
    assert result.signed_headers['x-oss-forbid-overwrite'] == 'true'
    # Recalculate with the normal SDK V4 verifier context at the same timestamp:
    # the original length preserves the signature; a larger body length cannot.
    def signature(length):
        request = HttpRequest(method='PUT', url=result.url)
        request.headers.update({**result.signed_headers, 'Content-Length': str(length)})
        instant = datetime.strptime(query['x-oss-date'][0], '%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc)
        context = SigningContext(product='oss', region='cn-hangzhou', request=request,
            bucket='hispeed-test', key='private/pixel.gif',
            credentials=config.credentials_provider.get_credentials(), signing_time=instant,
            additional_headers={'content-length'})
        context.auth_method_query = True
        context.expiration_time = instant + timedelta(seconds=int(query['x-oss-expires'][0]))
        SignerV4().sign(context)
        return parse_qs(urlsplit(request.url).query)['x-oss-signature'][0]
    assert signature(43) == query['x-oss-signature'][0]
    assert signature(44) != query['x-oss-signature'][0]


def test_cleanup_preserves_valid_grace_verified_and_other_owner_files(direct_upload, monkeypatch):
    env, _, _ = direct_upload
    _, key = make_app(env, 'cleanup-scope')
    records = [File.objects.get(pk=_issue(env, key, b'gif').json()['file_id']) for _ in range(4)]
    valid, grace, verified, foreign = records
    _expired(grace, seconds_ago=1)
    _expired(verified)
    verified.metadata['direct_upload']['verified'] = True
    verified.save(update_fields=['metadata'])
    _expired(foreign)
    foreign.user = User.objects.create(account='other-upload-owner')
    foreign.save(update_fields=['user'])
    monkeypatch.setattr(uploads.oss_util, 'delete_object', lambda path: pytest.fail('No live object may be deleted'))
    result = uploads.cleanup_expired_uploads(user_id=env.user.pk)
    assert result == {'expired':0, 'delete_attempted':0, 'deleted':0, 'delete_failed':0}
    for record in records:
        record.refresh_from_db()
        assert record.status == 0 and 'cleanup' not in record.metadata['direct_upload']


def test_expired_reservation_releases_quota_and_failed_object_delete_is_retryable(direct_upload, monkeypatch):
    env, _, _ = direct_upload
    _, key = make_app(env, 'cleanup-retry')
    record = File.objects.get(pk=_issue(env, key, b'gif').json()['file_id'])
    _expired(record)
    assert _used_bytes(env.user.pk, monkeypatch) == 3
    def unavailable(path):
        raise OSError('private storage detail must not escape')
    monkeypatch.setattr(uploads.oss_util, 'delete_object', unavailable)
    result = uploads.cleanup_expired_uploads(user_id=env.user.pk)
    assert result == {'expired':1, 'delete_attempted':1, 'deleted':0, 'delete_failed':1}
    assert _used_bytes(env.user.pk, monkeypatch) == 0
    record.refresh_from_db()
    assert record.status == 2 and record.metadata['lifecycle']['purge_status'] == 'purging'
    state = record.metadata['direct_upload']['cleanup']
    assert state['state'] == 'pending' and state['attempts'] == 1 and state['last_error_type'] == 'OSError'
    assert 'private storage' not in str(record.metadata)
    with pytest.raises(BusinessException) as rejected:
        FileService.restore_user_file(env.user.pk, record.pk)
    assert rejected.value.status_code == 409
    removed = []
    monkeypatch.setattr(uploads.oss_util, 'delete_object', removed.append)
    assert uploads.cleanup_expired_uploads()['deleted'] == 1
    record.refresh_from_db()
    assert record.metadata['direct_upload']['cleanup']['state'] == 'complete'
    assert record.metadata['direct_upload']['cleanup']['attempts'] == 2 and removed == [record.storage_path]
    # Even old restore clients cannot resurrect a physically deleted direct upload.
    with pytest.raises(BusinessException) as rejected:
        FileService.restore_user_file(env.user.pk, record.pk)
    assert rejected.value.status_code == 409
    assert uploads.cleanup_expired_uploads()['delete_attempted'] == 0


def test_new_ticket_reaps_own_expired_reservation_before_storage_quota_check(direct_upload, monkeypatch):
    env, _, _ = direct_upload
    _, key = make_app(env, 'opportunistic-cleanup')
    record = File.objects.get(pk=_issue(env, key, b'gif').json()['file_id'])
    _expired(record)
    checked = []
    def quota(user_id, incoming):
        checked.append(incoming)
        assert _used_bytes(user_id, monkeypatch) == 0
    monkeypatch.setattr(storage_quota_service, 'ensure_storage_available', quota)
    monkeypatch.setattr(uploads.oss_util, 'delete_object', lambda path: pytest.fail('Ticket creation must not wait for storage deletion'))
    response = _issue(env, key, b'next')
    assert response.status_code == 201, response.text
    record.refresh_from_db()
    assert record.status == 2 and checked == [4]
    assert _used_bytes(env.user.pk, monkeypatch) == 4


def test_cleanup_uses_actual_put_expiration_not_earlier_token_expiration(direct_upload, monkeypatch):
    env, _, _ = direct_upload
    _, key = make_app(env, 'actual-put-expiry')
    expiration = timezone.now() + timedelta(hours=1)
    monkeypatch.setattr(uploads, 'direct_upload_signer', lambda: SimpleNamespace(presign=lambda *a, **k: SimpleNamespace(
        method='PUT', url='https://storage.example/opaque', signed_headers={}, expiration=expiration)))
    record = File.objects.get(pk=_issue(env, key, b'gif').json()['file_id'])
    assert record.metadata['direct_upload']['put_expires_at'] == expiration.timestamp()
    record.created_at = timezone.now() - timedelta(hours=1)
    record.metadata['direct_upload']['expires_at'] = 0
    record.save(update_fields=['created_at','metadata'])
    assert uploads.cleanup_expired_uploads(user_id=env.user.pk)['expired'] == 0
    record.refresh_from_db()
    assert record.status == 0


def test_cleanup_during_verification_cannot_be_resurrected_by_finalizer(direct_upload, monkeypatch):
    env, objects, _ = direct_upload
    _, key = make_app(env, 'cleanup-finalize-race')
    content = base64.b64decode('R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7')
    ticket = _issue(env, key, content).json()
    record = File.objects.get(pk=ticket['file_id'])
    objects[record.storage_path] = content
    inspect = FileService._inspect_upload_file
    def expire_during_scan(*args):
        result = inspect(*args)
        _expired(record)
        assert uploads.cleanup_expired_uploads(user_id=env.user.pk, purge_limit=0)['expired'] == 1
        return result
    monkeypatch.setattr(FileService, '_inspect_upload_file', expire_during_scan)
    response = env.external.post(ticket['complete_url'], headers=auth(key))
    assert response.status_code == 404, response.text
    record.refresh_from_db()
    assert record.status == 2 and not OpenApplicationFile.objects.filter(file=record).exists()


def test_ticket_expiring_during_verification_is_rechecked_before_authorization(direct_upload, monkeypatch):
    env, objects, _ = direct_upload
    _, key = make_app(env, 'expiry-finalize-race')
    content = base64.b64decode('R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7')
    ticket = _issue(env, key, content).json()
    record = File.objects.get(pk=ticket['file_id'])
    objects[record.storage_path] = content
    inspect = FileService._inspect_upload_file
    def expire_during_scan(*args):
        result = inspect(*args)
        record.metadata['direct_upload']['expires_at'] = 0
        record.save(update_fields=['metadata'])
        return result
    monkeypatch.setattr(FileService, '_inspect_upload_file', expire_during_scan)
    response = env.external.post(ticket['complete_url'], headers=auth(key))
    assert response.status_code == 410, response.text
    record.refresh_from_db()
    assert record.status == 0 and not OpenApplicationFile.objects.filter(file=record).exists()
