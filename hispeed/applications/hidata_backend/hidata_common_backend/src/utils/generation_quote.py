from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt

from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)

GENERATION_QUOTE_TOKEN_TYPE = "generation_quote"
GENERATION_QUOTE_TOKEN_AUDIENCE = "generation_task_create"
GENERATION_QUOTE_ALGORITHM = settings.GENERATION_QUOTE_ALGORITHM or "HS256"
GENERATION_QUOTE_SECRET = settings.GENERATION_QUOTE_SECRET
if GENERATION_QUOTE_ALGORITHM not in {"HS256", "HS384", "HS512"}:
    raise RuntimeError("GENERATION_QUOTE_ALGORITHM 必须使用 HMAC 算法")
if not GENERATION_QUOTE_SECRET or len(GENERATION_QUOTE_SECRET.encode("utf-8")) < 32:
    raise RuntimeError("GENERATION_QUOTE_SECRET 长度不能小于 32 字节")

try:
    GENERATION_QUOTE_EXPIRE_SECONDS = int(
        settings.GENERATION_QUOTE_EXPIRE_SECONDS or "300"
    )
except (TypeError, ValueError) as exc:
    raise RuntimeError("GENERATION_QUOTE_EXPIRE_SECONDS必须是整数") from exc

if GENERATION_QUOTE_EXPIRE_SECONDS < 30 or GENERATION_QUOTE_EXPIRE_SECONDS > 3600:
    raise RuntimeError("GENERATION_QUOTE_EXPIRE_SECONDS必须在30到3600之间")


@dataclass(frozen=True)
class GenerationQuoteReceipt:
    user_id: int
    request_hash: str
    quoted_point: int
    issued_at: datetime
    expires_at: datetime


def create_generation_quote_token(
    *, user_id: int, request_hash: str, quoted_point: int
) -> tuple[str, GenerationQuoteReceipt]:
    """签发与用户和完整生成请求绑定的短期报价凭证。"""
    now = datetime.now(UTC).replace(microsecond=0)
    receipt = GenerationQuoteReceipt(
        user_id=user_id,
        request_hash=request_hash,
        quoted_point=quoted_point,
        issued_at=now,
        expires_at=now + timedelta(seconds=GENERATION_QUOTE_EXPIRE_SECONDS),
    )
    payload = {
        "typ": GENERATION_QUOTE_TOKEN_TYPE,
        "aud": GENERATION_QUOTE_TOKEN_AUDIENCE,
        "sub": str(receipt.user_id),
        "request_hash": receipt.request_hash,
        "quoted_point": receipt.quoted_point,
        "iat": receipt.issued_at,
        "exp": receipt.expires_at,
    }
    token = jwt.encode(
        payload,
        GENERATION_QUOTE_SECRET,
        algorithm=GENERATION_QUOTE_ALGORITHM,
    )
    return token, receipt


def verify_generation_quote_token(
    *, token: str, user_id: int, request_hash: str
) -> GenerationQuoteReceipt:
    """校验报价凭证并确认其属于当前用户和当前生成请求。"""
    try:
        payload = jwt.decode(
            token,
            GENERATION_QUOTE_SECRET,
            algorithms=[GENERATION_QUOTE_ALGORITHM],
            audience=GENERATION_QUOTE_TOKEN_AUDIENCE,
            options={
                "require": [
                    "typ",
                    "aud",
                    "sub",
                    "request_hash",
                    "quoted_point",
                    "iat",
                    "exp",
                ]
            },
        )
    except jwt.ExpiredSignatureError as exc:
        raise BusinessException(
            message="生成报价已过期，请重新获取报价", status_code=409
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise BusinessException(message="生成报价凭证无效", status_code=400) from exc

    try:
        token_user_id = int(payload["sub"])
        token_request_hash = payload["request_hash"]
        quoted_point = payload["quoted_point"]
        issued_at = datetime.fromtimestamp(payload["iat"], tz=UTC)
        expires_at = datetime.fromtimestamp(payload["exp"], tz=UTC)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        raise BusinessException(
            message="生成报价凭证内容不正确", status_code=400
        ) from exc

    if payload.get("typ") != GENERATION_QUOTE_TOKEN_TYPE:
        raise BusinessException(message="生成报价凭证类型不正确", status_code=400)

    if token_user_id != user_id:
        raise BusinessException(message="生成报价不属于当前用户", status_code=403)

    if token_request_hash != request_hash:
        raise BusinessException(
            message="生成请求已变化，请重新获取报价", status_code=409
        )

    if isinstance(quoted_point, bool) or not isinstance(quoted_point, int):
        raise BusinessException(message="生成报价积分不正确", status_code=400)

    if quoted_point < 0:
        raise BusinessException(message="生成报价积分不正确", status_code=400)

    return GenerationQuoteReceipt(
        user_id=token_user_id,
        request_hash=token_request_hash,
        quoted_point=quoted_point,
        issued_at=issued_at,
        expires_at=expires_at,
    )
