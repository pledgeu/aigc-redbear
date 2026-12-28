from datetime import datetime
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints


def _visible_account(value: str) -> str:
    if not value.isprintable() or any(char.isspace() for char in value):
        raise ValueError("账号不能包含空白或控制字符")
    return value


def _nonblank_password(value: str) -> str:
    if not value.strip():
        raise ValueError("密码不能全为空白")
    return value


AccountName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=100),
    AfterValidator(_visible_account),
]
RegistrationPassword = Annotated[str, Field(min_length=6, max_length=128), AfterValidator(_nonblank_password)]


class UserRegisterSchema(BaseModel):
    """
    注册请求
    """

    model_config = ConfigDict(extra="forbid")
    account: AccountName
    password: RegistrationPassword
    email: str | None = Field(default=None, max_length=100)

    username: str | None = Field(default=None, max_length=50)
    referral_code: str | None = Field(
        default=None, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"
    )


class UserLoginSchema(BaseModel):
    """
    登录请求
    """

    model_config = ConfigDict(extra="forbid")
    account: AccountName
    password: str = Field(min_length=1, max_length=128)


class UserResponseSchema(BaseModel):
    """
    用户基础信息响应
    """

    id: int

    account: str

    username: str | None = None

    avatar_url: str | None = None
    phone_masked: str | None = None
    needs_credentials: bool = False

    role: str

    status: int

    created_at: datetime

    class Config:
        from_attributes = True


class UserProfileUpdateSchema(BaseModel):
    """
    修改用户资料请求

    所有字段均可选，接口只修改实际传入的字段。
    """

    # Membership, invitation attribution and group privileges are server-owned.
    model_config = ConfigDict(extra="forbid")
    username: str | None = Field(default=None, max_length=50)

    avatar_url: str | None = None

    phone: str | None = Field(default=None, max_length=30)

    email: str | None = Field(default=None, max_length=100)

    company: str | None = Field(default=None, max_length=100)

    bio: str | None = None


class UserProfileResponseSchema(BaseModel):
    """
    用户扩展资料响应
    """

    id: int

    user_id: int

    phone: str | None = None

    email: str | None = None

    company: str | None = None

    bio: str | None = None

    metadata: dict[str, Any]

    created_at: datetime

    updated_at: datetime

    class Config:
        from_attributes = True


class CurrentUserResponseSchema(BaseModel):
    """
    当前登录用户完整信息响应
    """

    user: UserResponseSchema

    profile: UserProfileResponseSchema


class UserLoginResultSchema(BaseModel):
    """
    登录业务层内部结果
    """

    token: str

    user: UserResponseSchema
