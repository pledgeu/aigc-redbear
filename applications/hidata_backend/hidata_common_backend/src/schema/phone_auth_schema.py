from typing import Literal
from pydantic import BaseModel, Field


class SmsChallengeRequest(BaseModel):
    phone: str = Field(pattern=r'^1[3-9][0-9]{9}$')
    purpose: Literal['login', 'register']
    agreed_to_terms: Literal[True]


class SendCodeRequest(SmsChallengeRequest):
    challenge_id: str = Field(pattern=r'^[a-f0-9]{32}$')
    challenge_answer: str = Field(pattern=r'^[0-9]{1,2}$')


class PhoneLoginRequest(BaseModel):
    phone: str = Field(pattern=r'^1[3-9][0-9]{9}$')
    code: str = Field(pattern=r'^[0-9]{6}$')
    agreed_to_terms: Literal[True]
    referral_code: str | None = Field(default=None, max_length=64, pattern=r'^[A-Za-z0-9_-]+$')


class PhoneRegisterRequest(PhoneLoginRequest):
    account: str = Field(min_length=3, max_length=50, pattern=r'^[A-Za-z][A-Za-z0-9_-]*$')
    password: str = Field(min_length=6, max_length=128)


class SetupCredentialsRequest(BaseModel):
    account: str = Field(min_length=3, max_length=50, pattern=r'^[A-Za-z][A-Za-z0-9_-]*$')
    password: str = Field(min_length=6, max_length=128)
