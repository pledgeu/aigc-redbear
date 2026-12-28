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
from ..utils.admin_access import is_reserved_account


class UserService:
    """
    用户业务服务
    """

    @staticmethod
    @transaction.atomic
    def register(request: UserRegisterSchema, *, sign_in: bool = False, client_ip: str | None = None) -> UserResponseSchema:
        """
        注册用户，并初始化用户资料、免费套餐和积分账户
        """

        # 1. 查询账号是否已经存在
        if is_reserved_account(request.account) or UserMapper.get_user_by_account(request.account):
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
            username=request.username or (request.account if len(request.account) <= 50 else None),
            role="user",
            status=1,
            last_login_at=timezone.now() if sign_in else None,
            last_login_ip=client_ip if sign_in else None,
        )

        # The unique constraint arbitrates simultaneous registrations. Keep
        # the outer transaction usable to distinguish a different DB failure.
        try:
            with transaction.atomic():
                user = UserMapper.create_user(user)
        except IntegrityError:
            if UserMapper.get_user_by_account(request.account):
                raise BusinessException("账号已存在", 409) from None
            raise

        # 5. 创建用户扩展资料
        profile = UserProfile(user=user, email=request.email)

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
        subject = identity.user_id if identity else user.id if user else "unknown:" + request.account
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
        previous_hash = user.password_hash
        if password_hash_needs_upgrade(previous_hash):
            user.password_hash = generate_password_hash(request.password)

        # 5. 更新最后登录时间
        user.last_login_at = timezone.now()
        user.last_login_ip = client_ip
        if not UserMapper.record_login(user, previous_hash):
            raise BusinessException("账号状态已变更，请重新登录", 401)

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

        # 4. 修改用户基础信息
        user_fields = {"username", "avatar_url"} & update_data.keys()
        for field in user_fields:
            setattr(user, field, update_data.pop(field))
        if user_fields:
            UserMapper.update_user(user, fields=user_fields)

        # 5. 修改用户扩展资料
        profile_fields = (
            "phone",
            "email",
            "company",
            "bio",
        )

        changed = set(profile_fields) & update_data.keys()
        for field_name in changed:
            setattr(profile, field_name, update_data[field_name])
        if changed:
            UserMapper.update_user_profile(profile, fields=changed)

        # 6. 返回更新后的用户资料
        return UserService._build_current_user_response(user, profile)
