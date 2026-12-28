from django.db import IntegrityError, transaction
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.mapper.billing_mapper import (
    BillingMapper,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.users_mapper import (
    UserMapper,
)
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    UserPointAccount,
    UserSubscription,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
    User,
    UserProfile,
)
from applications.hidata_backend.hidata_common_backend.src.schema.users_schema import (
    CurrentUserResponseSchema,
    UserLoginResultSchema,
    UserLoginSchema,
    UserProfileResponseSchema,
    UserProfileUpdateSchema,
    UserRegisterSchema,
    UserResponseSchema,
)
from applications.hidata_backend.hidata_common_backend.src.utils.encryption_util import (
    generate_password_hash,
    password_hash_needs_upgrade,
    verify_password,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
    create_access_token,
)
from .open_console_access import self_service_enabled


class UserService:
    """
    用户业务服务
    """

    @staticmethod
    @transaction.atomic
    def register(request: UserRegisterSchema, *, verified_email: str | None = None) -> UserResponseSchema:
        """
        注册用户，并初始化用户资料、免费套餐和积分账户
        """

        # 1. 查询账号是否已经存在
        if verified_email is not None:
            if verified_email != request.account:
                raise BusinessException("邮箱验证与登录账号不一致", 422)
            # Do not collide with an older mixed-case account or link a contact address.
            exist_user = User.objects.filter(account__iexact=verified_email).first()
        else:
            exist_user = UserMapper.get_user_by_account(request.account)

        if exist_user:
            raise BusinessException(message="账号已存在", status_code=409)

        # 2. 查询启用中的免费套餐
        free_plan = BillingMapper.get_plan_by_code("free")

        if not free_plan:
            raise BusinessException(message="系统未配置可用的免费套餐", status_code=500)

        # 3. 加密密码
        password_hash = generate_password_hash(request.password)

        # 4. 创建用户
        user = User(
            account=request.account,
            password_hash=password_hash,
            username=request.username,
        )

        try:
            with transaction.atomic():
                user = UserMapper.create_user(user, verified_email=verified_email)
        except IntegrityError:
            # The unique constraint also serializes concurrent signups of the same name.
            if UserMapper.get_user_by_account(request.account):
                raise BusinessException("账号已存在", 409) from None
            raise

        # 5. 创建用户扩展资料
        profile = UserProfile(user=user, email=verified_email)

        UserMapper.create_user_profile(profile)
        if request.referral_code:
            from applications.hidata_backend.hidata_common_backend.src.service.referral_service import (
                bind_registration,
            )

            bind_registration(profile, request.referral_code)

        # 6. 创建免费套餐订阅
        subscription = UserSubscription(
            user=user, plan=free_plan, status="active", metadata={"source": "register"}
        )

        BillingMapper.create_subscription(subscription)

        # 7. 创建积分账户
        # 免费套餐不赠送积分，因此初始余额为0
        point_account = UserPointAccount(user=user, balance=0, frozen_balance=0)

        BillingMapper.create_point_account(point_account)

        # Both verified phone flows and password registration pass through here.
        # Provision within the same transaction as the user's zero-balance wallet.
        if self_service_enabled():
            from ..model.open_platform_model import OpenApplication

            OpenApplication.objects.create(owner=user, name="HiSpeed 默认应用")

        # 8. 返回用户信息
        return UserResponseSchema(
            id=user.id,
            account=user.account,
            username=user.username,
            avatar_url=user.avatar_url,
            role=user.role,
            status=user.status,
            created_at=user.created_at,
        )

    @staticmethod
    def login(request: UserLoginSchema, *, client_ip: str | None = None) -> UserLoginResultSchema:
        """
        用户登录
        """

        # 1. 查询用户
        account = request.account
        if "@" in account and self_service_enabled():
            from ..schema.auth_schema import canonical_email
            try:
                account = canonical_email(account)
            except ValueError:
                pass  # Legacy accounts are still valid exact-match identifiers.
        user = UserMapper.get_user_by_account(account)
        if user is None and account != request.account:
            user = UserMapper.get_user_by_account(request.account)
        from applications.hidata_backend.hidata_common_backend.src.provider.sms.tencent_sms import SmsConfig
        from applications.hidata_backend.hidata_common_backend.src.model.users_model import PhoneIdentity
        import re
        identity = None
        if SmsConfig.load().enabled:
            if re.fullmatch(r"1[3-9][0-9]{9}", request.account):
                identity = PhoneIdentity.objects.select_related("user").filter(phone=request.account).first()
                if identity:
                    user = identity.user if identity.credentials_initialized else None
            elif user:
                identity = PhoneIdentity.objects.filter(user_id=user.id).first()

        # 2. 校验账号和密码
        from applications.hidata_backend.hidata_common_backend.src.service.login_guard_service import authenticate
        # Phone and account aliases share the immutable user ID, including SMS-only users.
        subject = identity.user_id if identity else user.id if user else "unknown:" + account
        authenticate("password", subject, lambda: bool(
            user and not user.password_hash.startswith("!")
            and verify_password(request.password, user.password_hash)
        ))

        # 3. 校验用户状态
        if user.status == 2:
            raise BusinessException(message="账号已被禁用", status_code=403)

        if user.status == 3:
            raise BusinessException(
                message="账号或密码错误",  # 虽然状态是已删除但是还是提示账号或密码错误
                status_code=401,
            )

        if user.status != 1:
            raise BusinessException(message="账号状态异常", status_code=403)

        # 4. 检查密码哈希参数是否需要升级
        login_fields = ["last_login_at", "last_login_ip", "updated_at"]
        if password_hash_needs_upgrade(user.password_hash):
            user.password_hash = generate_password_hash(request.password)
            login_fields.append("password_hash")

        # 5. 更新最后登录时间
        user.last_login_at = timezone.now()
        user.last_login_ip = client_ip
        user.save(update_fields=login_fields)

        # 6. 创建JWT
        token = create_access_token(user.id, user.account)

        return UserLoginResultSchema(
            token=token,
            user=UserResponseSchema(
                id=user.id,
                account=user.account,
                username=user.username,
                avatar_url=user.avatar_url,
                phone_masked=identity.phone[:3] + "****" + identity.phone[-4:] if identity else None,
                needs_credentials=bool(identity and not identity.credentials_initialized),
                role=user.role,
                status=user.status,
                created_at=user.created_at,
            ),
        )

    @staticmethod
    def _build_current_user_response(
        user: User, profile: UserProfile
    ) -> CurrentUserResponseSchema:
        """
        组装当前用户完整响应
        """
        from applications.hidata_backend.hidata_common_backend.src.model.users_model import PhoneIdentity
        from applications.hidata_backend.hidata_common_backend.src.provider.sms.tencent_sms import SmsConfig
        identity = PhoneIdentity.objects.filter(user_id=user.id).first() if SmsConfig.load().enabled else None
        return CurrentUserResponseSchema(
            user=UserResponseSchema(
                id=user.id,
                account=user.account,
                username=user.username,
                avatar_url=user.avatar_url,
                phone_masked=identity.phone[:3] + "****" + identity.phone[-4:] if identity else None,
                needs_credentials=bool(identity and not identity.credentials_initialized),
                role=user.role,
                status=user.status,
                created_at=user.created_at,
            ),
            # Django 运行时会自动生成两个属性：
            # profile.user       # User对象
            # profile.user_id    # 数据库中的用户ID
            # 但 PyCharm 有时识别不到动态生成的 user_id，所以显示：Unresolved attribute reference 'user_id'
            profile=UserProfileResponseSchema(
                id=profile.id,
                user_id=profile.user_id,
                phone=profile.phone,
                email=profile.email,
                company=profile.company,
                bio=profile.bio,
                metadata=profile.metadata,
                created_at=profile.created_at,
                updated_at=profile.updated_at,
            ),
        )

    @staticmethod
    def get_current_user(user_id: int) -> CurrentUserResponseSchema:
        """
        查询当前登录用户完整信息
        """

        # 1. 查询用户
        user = UserMapper.get_user_by_id(user_id)

        if not user:
            raise BusinessException(message="用户不存在", status_code=404)

        # 2. 校验用户状态
        if user.status == 2:
            raise BusinessException(message="账号已被禁用", status_code=403)

        if user.status == 3:
            raise BusinessException(message="账号已删除", status_code=404)

        if user.status != 1:
            raise BusinessException(message="账号状态异常", status_code=403)

        # 3. 查询用户扩展资料
        profile = UserMapper.get_user_profile(user_id)

        if not profile:
            raise BusinessException(message="用户资料不存在", status_code=404)

        # 4. 组装响应
        return UserService._build_current_user_response(user, profile)

    @staticmethod
    @transaction.atomic
    def update_profile(
        user_id: int, request: UserProfileUpdateSchema
    ) -> CurrentUserResponseSchema:
        """
        修改当前登录用户资料
        """

        # 1. 查询用户
        user = UserMapper.get_user_by_id(user_id)

        if not user:
            raise BusinessException(message="用户不存在", status_code=404)

        if user.status != 1:
            raise BusinessException(message="账号状态异常", status_code=403)

        # 2. 查询用户扩展资料
        profile = UserMapper.get_user_profile(user_id)

        if not profile:
            raise BusinessException(message="用户资料不存在", status_code=404)

        # 3. 只取得前端实际传入的字段
        update_data = request.model_dump(exclude_unset=True)
        if self_service_enabled() and ("phone" in update_data or "metadata" in update_data):
            # Phone bindings, membership and referral attribution are server-managed.
            raise BusinessException("不能通过个人资料修改手机号、会员或渠道信息", 403)

        # 4. 修改用户基础信息
        user_fields = []

        if "username" in update_data:
            user.username = update_data.pop("username")
            user_fields.append("username")

        if "avatar_url" in update_data:
            user.avatar_url = update_data.pop("avatar_url")
            user_fields.append("avatar_url")

        if user_fields:
            user.save(update_fields=[*user_fields, "updated_at"])

        # 5. 修改用户扩展资料
        profile_fields = (
            "phone",
            "email",
            "company",
            "bio",
        )

        for field_name in profile_fields:
            if field_name in update_data:
                setattr(profile, field_name, update_data[field_name])

        # metadata在数据库中不允许为NULL
        if "metadata" in update_data:
            profile.metadata = (
                update_data["metadata"] if update_data["metadata"] is not None else {}
            )

        if update_data:
            profile.save(update_fields=[*update_data, "updated_at"])

        # 6. 返回更新后的用户资料
        return UserService._build_current_user_response(user, profile)
