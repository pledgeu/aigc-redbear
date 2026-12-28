import hashlib
import secrets
from datetime import timedelta
from django.db import connection, transaction, IntegrityError
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.model.users_model import User, UserProfile, PhoneIdentity
from applications.hidata_backend.hidata_common_backend.src.schema.users_schema import UserRegisterSchema
from applications.hidata_backend.hidata_common_backend.src.service.users_service import UserService
from applications.hidata_backend.hidata_common_backend.src.utils.encryption_util import generate_password_hash
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


def _lock_phone(phone):
    # Transaction-scoped PG lock also serializes the first insert (no row yet).
    lock_id = int.from_bytes(hashlib.sha256(('sms:' + phone).encode()).digest()[:8], 'big', signed=True)
    with connection.cursor() as cursor:
        cursor.execute('SELECT pg_advisory_xact_lock(%s)', [lock_id])


def _active(user, client_ip=None):
    from applications.hidata_backend.hidata_common_backend.src.service.login_guard_service import check_login_allowed
    check_login_allowed(user.id)
    if user.status != 1:
        raise BusinessException('该账号暂不可用，请联系管理员', 403)
    user.last_login_at = timezone.now()
    user.last_login_ip = client_ip
    user.save(update_fields=['last_login_at', 'last_login_ip', 'updated_at'])
    return user


class PhoneAuthService:
    @staticmethod
    @transaction.atomic
    def authenticate(payload, *, registration=False, client_ip=None):
        _lock_phone(payload.phone)
        identity = PhoneIdentity.objects.select_for_update().select_related('user').filter(phone=payload.phone).first()
        if identity:
            if registration:
                raise BusinessException('该手机号已有账号，请直接登录', 409)
            user = _active(identity.user, client_ip)
            from .personal_referral_service import record_login_invitation
            record_login_invitation(user.id, payload.referral_code)
            return user
        # Never infer ownership from legacy editable contact details or a numeric account.
        if UserProfile.objects.filter(phone=payload.phone).exists() or User.objects.filter(account=payload.phone).exists():
            raise BusinessException('该手机号需先确认原账号绑定，请使用原账号登录后联系管理员', 409)
        from applications.hidata_backend.hidata_common_backend.src.service.phone_auth_service import ReservedPhoneAccounts as AdminAccessService
        if registration and AdminAccessService.is_admin(payload.account):
            raise BusinessException('该账号不可使用，请更换账号', 409)
        account = payload.account if registration else 'phone_' + secrets.token_hex(12)
        password = payload.password if registration else secrets.token_urlsafe(48)
        try:
            with transaction.atomic():
                created = UserService.register(UserRegisterSchema(
                    account=account, password=password,
                    username=account if registration else '创作者' + payload.phone[-4:],
                    referral_code=payload.referral_code,
                ))
                user = User.objects.get(pk=created.id)
                if not registration:
                    # Unusable hash: SMS-only accounts cannot accidentally password-login.
                    user.password_hash = '!' + secrets.token_hex(20)
                    user.save(update_fields=['password_hash', 'updated_at'])
                PhoneIdentity.objects.create(phone=payload.phone, user=user, credentials_initialized=registration)
                UserProfile.objects.filter(user=user).update(phone=payload.phone)
        except IntegrityError:
            raise BusinessException('账号或手机号已被使用，请重新登录或更换账号', 409) from None
        return _active(user, client_ip)

    @staticmethod
    @transaction.atomic
    def setup_credentials(session, payload):
        if session.created_at < timezone.now() - timedelta(minutes=15):
            raise BusinessException('请重新使用短信登录后再设置账号密码', 403)
        identity = PhoneIdentity.objects.select_for_update().filter(user_id=session.user_id).first()
        if not identity or identity.credentials_initialized:
            raise BusinessException('已设置账号密码，请使用修改密码功能', 409)
        # Do not permit promotion to configured management identities via rename.
        from applications.hidata_backend.hidata_common_backend.src.service.phone_auth_service import ReservedPhoneAccounts as AdminAccessService
        if AdminAccessService.is_admin(payload.account):
            raise BusinessException('该账号不可使用，请更换账号', 409)
        user = User.objects.select_for_update().get(pk=session.user_id)
        if user.status != 1:
            raise BusinessException('该账号暂不可用，请联系管理员', 403)
        try:
            with transaction.atomic():
                user.account = payload.account
                user.password_hash = generate_password_hash(payload.password)
                user.save(update_fields=['account', 'password_hash', 'updated_at'])
                identity.credentials_initialized = True
                identity.save(update_fields=['credentials_initialized'])
        except IntegrityError:
            raise BusinessException('账号已存在，请更换账号', 409) from None
        return user


class ReservedPhoneAccounts:
    @staticmethod
    def is_admin(account):
        from applications.hidata_backend.hidata_common_backend.src.utils.admin_access import ADMIN_ACCOUNTS
        from applications.hidata_backend.hidata_common_backend.src.config.env import get_env
        reserved = {value.strip().lower() for value in get_env("ADMIN_ALLOWED_ACCOUNTS", "").split(",") if value.strip()}
        reserved.update(ADMIN_ACCOUNTS)
        return account.strip().lower() in reserved or User.objects.filter(account__iexact=account, role="admin").exists()
