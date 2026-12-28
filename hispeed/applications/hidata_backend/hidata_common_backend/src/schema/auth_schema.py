from typing import Literal

from django.core.exceptions import ValidationError
from django.core.validators import EmailValidator
from pydantic import BaseModel, ConfigDict, Field, field_validator

from applications.hidata_backend.hidata_common_backend.src.schema.users_schema import (
    UserResponseSchema,
)

_validate_email = EmailValidator(allowlist=[])


def canonical_email(value: str) -> str:
    """The account column stores the entire address, including dots and plus tags."""
    value = value.strip(" ").lower()
    local, _, domain = value.partition("@")
    if (len(value) > 100 or not 1 <= len(local) <= 64 or not local.isascii()
            or '"' in local or domain.startswith("[") or not value.isprintable()):
        raise ValueError("邮箱格式不正确")
    try:
        address = local + "@" + domain.encode("idna").decode("ascii")
        _validate_email(address)
    except (ValidationError, UnicodeError):
        raise ValueError("邮箱格式不正确") from None
    if len(address) > 100:
        raise ValueError("邮箱长度不能超过 100 个字符")
    return address


class EmailCodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    email: str = Field(max_length=100)
    agreed_to_terms: Literal[True]

    @field_validator("email", mode="before")
    @classmethod
    def normalize_email(cls, address):
        return canonical_email(address) if isinstance(address, str) else address

    @field_validator("agreed_to_terms", mode="before")
    @classmethod
    def require_consent(cls, consent):
        if consent is not True:
            raise ValueError("请阅读并同意用户协议和隐私政策")
        return consent


class EmailRegisterRequest(EmailCodeRequest):
    code: str = Field(pattern=r"^[0-9]{6}$", repr=False)
    password: str = Field(min_length=6, max_length=128, repr=False)


class AuthRegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    referral_code: str | None = Field(
        default=None, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"
    )
    account: str = Field(min_length=3, max_length=100)
    password: str = Field(min_length=6, max_length=128)
    email: str | None = Field(default=None, max_length=100)
    username: str | None = Field(default=None, max_length=50)


class AuthLoginRequest(BaseModel):
    referral_code: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    account: str = Field(min_length=3, max_length=100)
    password: str = Field(max_length=128)


class AuthSession(BaseModel):
    authenticated: bool = True
    # Keep the previous response field for already-open clients.
    # Dedicated admin host/login guards remain responsible for admin access.
    mfa_required: bool = False
    expires_in: int
    user: UserResponseSchema
