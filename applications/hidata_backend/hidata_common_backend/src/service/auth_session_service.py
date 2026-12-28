from __future__ import annotations

import hashlib
import hmac
import ipaddress
import secrets
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID

from django.db import transaction
from django.utils import timezone
from fastapi import HTTPException, Request, status

from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.model.auth_session_model import (
    AuthSession,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


@dataclass(frozen=True)
class IssuedSession:
    access_token: str
    refresh_token: str
    session: AuthSession


def _session_hash_key() -> bytes:
    value = str(settings.AUTH_SESSION_HASH_SECRET or "").encode("utf-8")
    if len(value) < 32:
        raise RuntimeError("AUTH_SESSION_HASH_SECRET需独立配置至少32字节")
    return value


def _refresh_hash(secret: str) -> str:
    return hmac.new(
        _session_hash_key(),
        secret.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _client_ip(request: Request | None) -> str | None:
    if request is None:
        return None
    # Forwarded headers are not trusted unless a proxy has already normalized
    # request.client. Do not let callers forge device/session audit addresses.
    candidates = [request.client.host] if request.client else []
    for value in reversed(candidates):
        try:
            return str(ipaddress.ip_address(value))
        except ValueError:
            continue
    return None


def _user_agent(request: Request | None) -> str:
    if request is None:
        return ""
    return request.headers.get("user-agent", "")[:255]


class AuthSessionService:
    @staticmethod
    def _refresh_value(
        session_id: UUID,
        secret: str,
    ) -> str:
        return f"{session_id}.{secret}"

    @staticmethod
    def _parse_refresh_token(
        value: str,
    ) -> tuple[UUID, str]:
        session_id, separator, secret = value.partition(".")
        if not separator or not 32 <= len(secret) <= 128 or len(value) > 200:
            raise BusinessException(
                message="登录会话已失效，请重新登录",
                status_code=401,
            )
        try:
            return UUID(session_id), secret
        except ValueError as exc:
            raise BusinessException(
                message="登录会话已失效，请重新登录",
                status_code=401,
            ) from exc

    @staticmethod
    @transaction.atomic
    def create(
        user: User,
        request: Request | None = None,
    ) -> IssuedSession:
        from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
            create_access_token,
        )

        now = timezone.now()
        secret = secrets.token_urlsafe(48)
        session = AuthSession.objects.create(
            user_id=user.id,
            refresh_token_hash=_refresh_hash(secret),
            user_agent=_user_agent(request),
            ip_address=_client_ip(request),
            expires_at=now
            + timedelta(
                days=int(settings.REFRESH_TOKEN_EXPIRE_DAYS),
            ),
            last_seen_at=now,
        )
        access_token = create_access_token(
            user.id,
            user.account,
            str(session.id),
            session.version,
        )
        return IssuedSession(
            access_token=access_token,
            refresh_token=AuthSessionService._refresh_value(
                session.id,
                secret,
            ),
            session=session,
        )

    @staticmethod
    @transaction.atomic
    def _rotate_transaction(
        raw_refresh_token: str,
        request: Request | None = None,
    ) -> IssuedSession | BusinessException:
        from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
            create_access_token,
        )

        session_id, secret = AuthSessionService._parse_refresh_token(
            raw_refresh_token,
        )
        now = timezone.now()
        session = (
            AuthSession.objects.select_for_update()
            .select_related("user")
            .filter(id=session_id)
            .first()
        )
        if (
            session is None
            or session.revoked_at is not None
            or session.expires_at <= now
            or session.user.status != 1
        ):
            raise BusinessException(
                message="登录会话已失效，请重新登录",
                status_code=401,
            )

        from applications.hidata_backend.hidata_common_backend.src.service.login_guard_service import check_login_allowed
        check_login_allowed(session.user_id)

        presented_hash = _refresh_hash(secret)
        if session.previous_refresh_token_hash and hmac.compare_digest(
            presented_hash,
            session.previous_refresh_token_hash,
        ):
            if session.rotated_at is not None and session.rotated_at >= now - timedelta(
                seconds=(settings.REFRESH_ROTATION_GRACE_SECONDS),
            ):
                raise BusinessException(
                    message="刷新令牌已由另一标签页轮换",
                    status_code=409,
                    code=40901,
                )
            session.revoked_at = now
            session.revoke_reason = "refresh_replay"
            session.version += 1
            session.save(
                update_fields=[
                    "revoked_at",
                    "revoke_reason",
                    "version",
                    "updated_at",
                ]
            )
            return BusinessException(
                message="检测到刷新令牌重放，会话已强制退出",
                status_code=401,
            )

        if not hmac.compare_digest(
            presented_hash,
            session.refresh_token_hash,
        ):
            session.revoked_at = now
            session.revoke_reason = "refresh_mismatch"
            session.version += 1
            session.save(
                update_fields=[
                    "revoked_at",
                    "revoke_reason",
                    "version",
                    "updated_at",
                ]
            )
            return BusinessException(
                message="登录会话已失效，请重新登录",
                status_code=401,
            )

        next_secret = secrets.token_urlsafe(48)
        session.previous_refresh_token_hash = session.refresh_token_hash
        session.refresh_token_hash = _refresh_hash(next_secret)
        session.version += 1
        session.last_seen_at = now
        session.rotated_at = now
        session.ip_address = _client_ip(request)
        session.user_agent = _user_agent(request)
        session.save(
            update_fields=[
                "previous_refresh_token_hash",
                "refresh_token_hash",
                "version",
                "last_seen_at",
                "rotated_at",
                "ip_address",
                "user_agent",
                "updated_at",
            ]
        )
        access_token = create_access_token(
            session.user_id,
            session.user.account,
            str(session.id),
            session.version,
        )
        return IssuedSession(
            access_token=access_token,
            refresh_token=AuthSessionService._refresh_value(
                session.id,
                next_secret,
            ),
            session=session,
        )

    @staticmethod
    def rotate(
        raw_refresh_token: str,
        request: Request | None = None,
    ) -> IssuedSession:
        result = AuthSessionService._rotate_transaction(
            raw_refresh_token,
            request,
        )
        if isinstance(result, BusinessException):
            # The transactional method returns revocation errors only after
            # persisting the revocation. Raise outside atomic so it commits.
            raise result
        return result

    @staticmethod
    def validate_access_payload(
        payload: dict[str, Any],
    ) -> AuthSession:
        try:
            session_id = UUID(str(payload["sid"]))
            session_version = int(payload["sv"])
            user_id = int(payload["sub"])
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="无效的登录凭证",
            ) from exc
        session = (
            AuthSession.objects.select_related("user")
            .filter(
                id=session_id,
                user_id=user_id,
                version=session_version,
                revoked_at__isnull=True,
                expires_at__gt=timezone.now(),
                user__status=1,
            )
            .first()
        )
        if session is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="登录会话已失效，请重新登录",
            )
        return session

    @staticmethod
    def revoke(
        session_id: UUID | str,
        user_id: int | None = None,
        reason: str = "logout",
    ) -> int:
        queryset = AuthSession.objects.filter(
            id=session_id,
            revoked_at__isnull=True,
        )
        if user_id is not None:
            queryset = queryset.filter(user_id=user_id)
        now = timezone.now()
        return queryset.update(
            revoked_at=now,
            revoke_reason=reason[:64],
            version=models_f_increment("version"),
            updated_at=now,
        )

    @staticmethod
    @transaction.atomic
    def revoke_refresh(
        raw_refresh_token: str,
        reason: str = "logout",
    ) -> bool:
        try:
            session_id, secret = AuthSessionService._parse_refresh_token(
                raw_refresh_token,
            )
        except BusinessException:
            return False
        session = AuthSession.objects.select_for_update().filter(id=session_id).first()
        if session is None or session.revoked_at is not None:
            return False
        presented_hash = _refresh_hash(secret)
        valid = hmac.compare_digest(
            presented_hash,
            session.refresh_token_hash,
        ) or bool(
            session.previous_refresh_token_hash
            and hmac.compare_digest(
                presented_hash,
                session.previous_refresh_token_hash,
            )
        )
        if not valid:
            return False
        session.revoked_at = timezone.now()
        session.revoke_reason = reason[:64]
        session.version += 1
        session.save(
            update_fields=[
                "revoked_at",
                "revoke_reason",
                "version",
                "updated_at",
            ]
        )
        return True

    @staticmethod
    def revoke_all(
        user_id: int,
        reason: str,
        exclude_session_id: UUID | str | None = None,
    ) -> int:
        queryset = AuthSession.objects.filter(
            user_id=user_id,
            revoked_at__isnull=True,
        )
        if exclude_session_id is not None:
            queryset = queryset.exclude(id=exclude_session_id)
        now = timezone.now()
        return queryset.update(
            revoked_at=now,
            revoke_reason=reason[:64],
            version=models_f_increment("version"),
            updated_at=now,
        )

    @staticmethod
    def list_active(user_id: int) -> list[AuthSession]:
        return list(
            AuthSession.objects.filter(
                user_id=user_id,
                revoked_at__isnull=True,
                expires_at__gt=timezone.now(),
            ).order_by("-last_seen_at")
        )


def models_f_increment(field: str):
    from django.db.models import F

    return F(field) + 1
