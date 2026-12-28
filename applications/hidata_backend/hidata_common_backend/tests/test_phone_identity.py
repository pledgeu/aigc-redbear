from datetime import timedelta
from types import SimpleNamespace
import pytest
from pydantic import ValidationError
from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_common_backend.src.model.login_guard_model import LoginGuard
from django.db import connections
from django.db.backends.sqlite3.base import DatabaseWrapper
from django.db.backends.base.base import BaseDatabaseWrapper
from django.utils import timezone
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User, UserProfile, PhoneIdentity, PersonalInvitation
from applications.hidata_backend.hidata_common_backend.src.schema.phone_auth_schema import PhoneLoginRequest, PhoneRegisterRequest, SetupCredentialsRequest
from applications.hidata_backend.hidata_common_backend.src.schema.users_schema import UserLoginSchema
from applications.hidata_backend.hidata_common_backend.src.service import phone_auth_service as phone_auth
from applications.hidata_backend.hidata_common_backend.src.service.users_service import UserService
from applications.hidata_backend.hidata_common_backend.src.service.phone_auth_service import ReservedPhoneAccounts as AdminAccessService
from applications.hidata_backend.hidata_common_backend.src.provider.sms.tencent_sms import SmsConfig
from applications.hidata_backend.hidata_common_backend.src.utils.encryption_util import generate_password_hash
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

_ensure_connection = BaseDatabaseWrapper.ensure_connection


@pytest.fixture(autouse=True)
def isolated_database(monkeypatch):
    config = dict(connections['default'].settings_dict)
    config.update(ENGINE='django.db.backends.sqlite3', NAME=':memory:', OPTIONS={}, TIME_ZONE=None)
    database = DatabaseWrapper(config, alias='default')
    # Allow only this in-memory database; repository external I/O guards stay active.
    monkeypatch.setattr(database, 'ensure_connection', lambda: _ensure_connection(database))
    monkeypatch.setattr(connections._connections, 'default', database)
    # Use the real unqualified table names. Django caches each field's column
    # alias (Field.cached_col) on first use, so other sqlite fixtures that
    # strip the schema the same way must see identical table names.
    for model in (User, UserProfile, PhoneIdentity, LoginGuard, PersonalInvitation):
        monkeypatch.setattr(model._meta, 'db_table', model._meta.db_table.split('.')[-1].strip('"'))
    with database.schema_editor() as editor:
        for model in (User, UserProfile, PhoneIdentity, LoginGuard, PersonalInvitation): editor.create_model(model)
    monkeypatch.setattr(phone_auth, '_lock_phone', lambda _: None)  # PG advisory lock requires PG; uniqueness still enforced here.
    def create(request):
        user = User.objects.create(account=request.account, username=request.username, password_hash=generate_password_hash(request.password))
        UserProfile.objects.create(user=user)
        return SimpleNamespace(id=user.id)
    monkeypatch.setattr(UserService, 'register', create)
    monkeypatch.setattr(SmsConfig, 'load', lambda: SimpleNamespace(enabled=True))
    monkeypatch.setattr(AdminAccessService, 'is_admin', lambda account: account.lower() == 'reserved_admin')
    yield
    database.close()


def login(phone='13800000001'):
    return PhoneLoginRequest(phone=phone, code='123456', agreed_to_terms=True)


def test_sms_auto_registration_reuses_same_identity_and_disables_password():
    user = phone_auth.PhoneAuthService.authenticate(login())
    assert user.password_hash.startswith('!')
    assert PhoneIdentity.objects.count() == 1
    assert phone_auth.PhoneAuthService.authenticate(login()).id == user.id
    with pytest.raises(BusinessException): UserService.login(UserLoginSchema(account='13800000001', password='password'))


def test_first_setup_enables_both_identifiers_once():
    user = phone_auth.PhoneAuthService.authenticate(login())
    session = SimpleNamespace(user_id=user.id, created_at=timezone.now())
    payload = SetupCredentialsRequest(account='creator_test', password='sample-password')
    phone_auth.PhoneAuthService.setup_credentials(session, payload)
    for identifier in ('creator_test', '13800000001'):
        assert UserService.login(UserLoginSchema(account=identifier, password='sample-password')).user.id == user.id
    with pytest.raises(BusinessException): phone_auth.PhoneAuthService.setup_credentials(session, payload)


def test_account_registration_and_existing_phone_cannot_duplicate_or_overwrite():
    payload = PhoneRegisterRequest(**login().model_dump(), account='creator_test', password='sample-password')
    user = phone_auth.PhoneAuthService.authenticate(payload, registration=True)
    assert PhoneIdentity.objects.get(phone=payload.phone).credentials_initialized
    with pytest.raises(BusinessException): phone_auth.PhoneAuthService.authenticate(payload, registration=True)
    assert User.objects.count() == 1
    assert phone_auth.PhoneAuthService.authenticate(login()).id == user.id


def test_unverified_profile_phone_never_grants_access():
    owner = User.objects.create(account='legacy', password_hash=generate_password_hash('sample-password'))
    UserProfile.objects.create(user=owner, phone='13800000001')
    with pytest.raises(BusinessException): phone_auth.PhoneAuthService.authenticate(login())
    with pytest.raises(BusinessException): UserService.login(UserLoginSchema(account='13800000001', password='sample-password'))
    assert not PhoneIdentity.objects.exists()


def test_setup_rejects_stale_session_and_reserved_admin():
    user = phone_auth.PhoneAuthService.authenticate(login())
    payload = SetupCredentialsRequest(account='creator_test', password='sample-password')
    with pytest.raises(BusinessException):
        phone_auth.PhoneAuthService.setup_credentials(SimpleNamespace(user_id=user.id, created_at=timezone.now() - timedelta(minutes=16)), payload)
    with pytest.raises(BusinessException):
        phone_auth.PhoneAuthService.setup_credentials(SimpleNamespace(user_id=user.id, created_at=timezone.now()), SetupCredentialsRequest(account='reserved_admin', password='sample-password'))
    assert not PhoneIdentity.objects.get(user=user).credentials_initialized


def test_disabled_users_remain_disabled_on_sms_login():
    user = phone_auth.PhoneAuthService.authenticate(login())
    user.status = 2; user.save()
    with pytest.raises(BusinessException) as exc: phone_auth.PhoneAuthService.authenticate(login())
    assert exc.value.status_code == 403


def test_login_ip_tracks_successful_password_and_sms_logins():
    from applications.hidata_backend.hidata_manage_backend.src.service.user_service import UserManageService

    payload = PhoneRegisterRequest(**login().model_dump(), account='ip_test', password='sample-password')
    user = phone_auth.PhoneAuthService.authenticate(payload, registration=True, client_ip='192.0.2.10')
    user.refresh_from_db()
    assert user.last_login_ip == '192.0.2.10'

    UserService.login(UserLoginSchema(account='ip_test', password='sample-password'), client_ip='2001:db8::1')
    user.refresh_from_db()
    last_login_at = user.last_login_at
    assert UserManageService.serialize_user(user)['last_login_ip'] == '2001:db8::1'
    with pytest.raises(BusinessException):
        UserService.login(UserLoginSchema(account='ip_test', password='wrong-password'), client_ip='192.0.2.99')
    user.refresh_from_db()
    assert user.last_login_ip == '2001:db8::1' and user.last_login_at == last_login_at

    phone_auth.PhoneAuthService.authenticate(login(), client_ip='192.0.2.20')
    user.refresh_from_db()
    assert user.last_login_ip == '192.0.2.20'
    user.status = 2
    user.save(update_fields=['status'])
    with pytest.raises(BusinessException):
        phone_auth.PhoneAuthService.authenticate(login(), client_ip='192.0.2.99')
    user.refresh_from_db()
    assert user.last_login_ip == '192.0.2.20'


def test_missing_login_ip_clears_previous_address_and_serializes_empty():
    from applications.hidata_backend.hidata_manage_backend.src.service.user_service import UserManageService

    user = phone_auth.PhoneAuthService.authenticate(login(), client_ip='192.0.2.10')
    phone_auth.PhoneAuthService.authenticate(login())
    user.refresh_from_db()
    assert user.last_login_ip is None
    assert UserManageService.serialize_user(user)['last_login_ip'] == ''


def test_credentials_setup_preserves_last_login_ip_and_time():
    user = phone_auth.PhoneAuthService.authenticate(login(), client_ip='192.0.2.10')
    last_login_at = user.last_login_at
    phone_auth.PhoneAuthService.setup_credentials(
        SimpleNamespace(user_id=user.id, created_at=timezone.now()),
        SetupCredentialsRequest(account='ip_test', password='sample-password'),
    )
    user.refresh_from_db()
    assert user.last_login_ip == '192.0.2.10' and user.last_login_at == last_login_at


def test_registration_requires_real_code_phone_and_consent():
    for body in [dict(account='creator', password='sample-password', email='a@example.test'),
                 dict(account='creator', password='sample-password', phone='13800000001', code='123456', agreed_to_terms=False)]:
        with pytest.raises(ValidationError): PhoneRegisterRequest(**body)


def test_admin_phone_search_finds_verified_and_legacy_users_before_pagination(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import UserPointAccount
    from applications.hidata_backend.hidata_manage_backend.src.service.user_service import UserManageService as ManageService

    monkeypatch.setattr(UserPointAccount._meta, 'db_table', 'user_point_accounts')
    with connections['default'].schema_editor() as editor:
        editor.create_model(UserPointAccount)
    older = phone_auth.PhoneAuthService.authenticate(login('13800000001'))
    newer = phone_auth.PhoneAuthService.authenticate(login('13800000002'))
    User.objects.filter(id=older.id).update(created_at=timezone.now() - timedelta(days=1))
    # Verified registration must remain searchable even if editable contact data changes.
    UserProfile.objects.filter(user=older).update(phone='', email='creator@example.test')
    legacy = User.objects.create(account='legacy_creator', username='旧用户', password_hash='!')
    UserProfile.objects.create(user=legacy, phone='13900000003')

    exact = ManageService.list_users(keyword=' 13800000001 ')
    assert exact['total'] == 1 and exact['items'][0]['id'] == older.id
    assert exact['items'][0]['phone'] == '13800000001'
    first_page = ManageService.list_users(keyword='138000000', limit=1)
    assert first_page['total'] == 2 and first_page['items'][0]['id'] == newer.id
    assert ManageService.list_users(keyword='138000000', offset=1, limit=1)['items'][0]['id'] == older.id
    assert ManageService.list_users(keyword='13900000003')['items'][0]['id'] == legacy.id
    for keyword in ('legacy_creator', '旧用户', 'creator@example.test'):
        assert ManageService.list_users(keyword=keyword)['total'] == 1
    User.objects.filter(id=older.id).update(status=3)
    assert ManageService.list_users(keyword='13800000001')['total'] == 0


def test_password_lockout_shares_aliases_survives_failures_and_blocks_sms(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import login_guard_service as guard
    from django.db import transaction
    user = phone_auth.PhoneAuthService.authenticate(
        PhoneRegisterRequest(**login().model_dump(), account='locked_creator', password='sample-password'), registration=True)
    now = timezone.now()
    monkeypatch.setattr(guard.timezone, 'now', lambda: now)
    def attempt(account, password, status):
        with pytest.raises(BusinessException) as exc:
            UserService.login(UserLoginSchema(account=account, password=password))
        assert exc.value.status_code == status
    attempt(user.account, 'x', 401)
    attempt('13800000001', 'wrong', 401)
    attempt(user.account, 'wrong', 429)
    row = LoginGuard.objects.get(key=guard.guard_key('password', user.id))
    assert row.failures == 3 and row.cooldown_until == now + timedelta(minutes=10)
    # Correct password and SMS are also blocked, and retries don't consume attempts.
    attempt('13800000001', 'sample-password', 429)
    with pytest.raises(BusinessException): phone_auth.PhoneAuthService.authenticate(login())
    row.refresh_from_db(); assert row.failures == 3
    now += timedelta(minutes=10)
    attempt('13800000001', 'wrong', 401)
    attempt(user.account, 'wrong', 401)
    attempt(user.account, 'wrong', 403)
    now += timedelta(days=90)
    attempt(user.account, 'sample-password', 403)
    with pytest.raises(BusinessException): phone_auth.PhoneAuthService.authenticate(login())
    # Unlock is part of the audit transaction: rollback must preserve the lock.
    with pytest.raises(RuntimeError):
        with transaction.atomic():
            guard.unlock_user(user)
            raise RuntimeError('audit failed')
    attempt(user.account, 'sample-password', 403)
    with transaction.atomic(): guard.unlock_user(user)
    assert UserService.login(UserLoginSchema(account=user.account, password='sample-password')).user.id == user.id


def test_successful_login_resets_failure_sequence():
    from applications.hidata_backend.hidata_common_backend.src.service import login_guard_service as guard
    user = phone_auth.PhoneAuthService.authenticate(
        PhoneRegisterRequest(**login().model_dump(), account='reset_creator', password='sample-password'), registration=True)
    for _ in range(2):
        with pytest.raises(BusinessException): UserService.login(UserLoginSchema(account=user.account, password='wrong'))
    UserService.login(UserLoginSchema(account=user.account, password='sample-password'))
    with pytest.raises(BusinessException) as exc: UserService.login(UserLoginSchema(account=user.account, password='wrong'))
    assert exc.value.status_code == 401
    assert LoginGuard.objects.get(key=guard.guard_key('password', user.id)).failures == 1
