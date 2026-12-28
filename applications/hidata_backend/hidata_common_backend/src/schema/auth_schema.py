from pydantic import BaseModel, Field

from applications.hidata_backend.hidata_common_backend.src.schema.users_schema import (
    UserLoginSchema,
    UserRegisterSchema,
    UserResponseSchema,
)


class AuthRegisterRequest(UserRegisterSchema):
    """Public account registration has the same constraints as the user service."""


class AuthLoginRequest(UserLoginSchema):
    referral_code: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class AuthSession(BaseModel):
    authenticated: bool = True
    # Keep the previous response field for already-open clients.
    # Dedicated admin host/login guards remain responsible for admin access.
    mfa_required: bool = False
    expires_in: int
    user: UserResponseSchema
