from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
    User,
    UserProfile,
)


class UserMapper:
    # =========================
    # 用户
    # =========================

    @staticmethod
    def create_user(user: User, *, verified_email: str | None = None) -> User:
        """
        创建用户
        """
        # Both public registration and administrator invitations use this path.
        # Reserve email-shaped logins for the verified mailbox owner.
        if "@" in user.account and verified_email != user.account:
            from ..service.open_console_access import self_service_enabled
            from ..utils.exception import BusinessException
            if self_service_enabled():
                raise BusinessException("邮箱账号须通过邮箱验证码注册", 422)
        user.save()
        return user

    @staticmethod
    def get_user_by_id(user_id: int):
        """
        根据ID查询用户
        """
        return User.objects.filter(id=user_id).first()

    @staticmethod
    def get_user_by_account(account: str):
        """
        根据账号查询用户
        """
        return User.objects.filter(account=account).first()

    @staticmethod
    def update_user(user: User) -> User:
        """
        更新用户
        """
        user.save()
        return user

    @staticmethod
    def disable_user(user_id: int):
        """
        禁用用户

        用户状态：
        1 正常
        2 禁用
        3 删除
        """
        return User.objects.filter(id=user_id).update(status=2)

    @staticmethod
    def delete_user(user_id: int):
        """
        软删除用户
        """
        return User.objects.filter(id=user_id).update(status=3)

    # =========================
    # 用户资料
    # =========================

    @staticmethod
    def create_user_profile(profile: UserProfile) -> UserProfile:
        """
        创建用户扩展资料
        """
        profile.save()
        return profile

    @staticmethod
    def get_user_profile(user_id: int):
        """
        根据用户ID查询扩展资料
        """
        return UserProfile.objects.filter(user_id=user_id).first()

    @staticmethod
    def update_user_profile(profile: UserProfile) -> UserProfile:
        """
        更新用户扩展资料
        """
        profile.save()
        return profile
