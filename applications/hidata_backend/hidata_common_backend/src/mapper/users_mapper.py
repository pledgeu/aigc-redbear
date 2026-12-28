from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
    User,
    UserProfile,
)


class UserMapper:
    # =========================
    # 用户
    # =========================

    @staticmethod
    def create_user(user: User) -> User:
        """
        创建用户
        """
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
    def record_login(user: User, previous_hash: str) -> bool:
        """Reject stale credentials without overwriting concurrent admin updates."""
        changes = {"last_login_at": user.last_login_at, "last_login_ip": user.last_login_ip,
                   "updated_at": user.last_login_at}
        if user.password_hash != previous_hash:
            changes["password_hash"] = user.password_hash
        return User.objects.filter(
            pk=user.pk, account=user.account, password_hash=previous_hash, status=1, role=user.role,
        ).update(**changes) == 1

    @staticmethod
    def update_user(user: User, *, fields: set[str]) -> User:
        """Only persist profile fields changed by this request."""
        user.save(update_fields=fields | {"updated_at"})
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
    def update_user_profile(profile: UserProfile, *, fields: set[str]) -> UserProfile:
        """
        更新用户扩展资料
        """
        profile.save(update_fields=fields | {"updated_at"})
        return profile
