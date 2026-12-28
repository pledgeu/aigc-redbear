from datetime import UTC, datetime, timedelta

import jwt
import pytest

from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_common_backend.src.utils.generation_quote import (
    GENERATION_QUOTE_ALGORITHM,
    GENERATION_QUOTE_SECRET,
    GENERATION_QUOTE_TOKEN_AUDIENCE,
    GENERATION_QUOTE_TOKEN_TYPE,
    create_generation_quote_token,
    verify_generation_quote_token,
)

REQUEST_HASH = "a" * 64


def test_quote_token_round_trip_preserves_locked_point() -> None:
    token, issued_receipt = create_generation_quote_token(
        user_id=7,
        request_hash=REQUEST_HASH,
        quoted_point=12,
    )

    verified_receipt = verify_generation_quote_token(
        token=token,
        user_id=7,
        request_hash=REQUEST_HASH,
    )

    assert verified_receipt == issued_receipt


def test_quote_token_rejects_tampering() -> None:
    token, _receipt = create_generation_quote_token(
        user_id=7,
        request_hash=REQUEST_HASH,
        quoted_point=12,
    )
    header, payload, signature = token.split(".")
    payload_index = len(payload) // 2
    replacement = "a" if payload[payload_index] != "a" else "b"
    tampered_payload = (
        f"{payload[:payload_index]}{replacement}{payload[payload_index + 1 :]}"
    )
    tampered_token = ".".join((header, tampered_payload, signature))

    with pytest.raises(BusinessException, match="报价凭证无效"):
        verify_generation_quote_token(
            token=tampered_token,
            user_id=7,
            request_hash=REQUEST_HASH,
        )


def test_quote_token_rejects_expired_quote() -> None:
    now = datetime.now(UTC).replace(microsecond=0)
    token = jwt.encode(
        {
            "typ": GENERATION_QUOTE_TOKEN_TYPE,
            "aud": GENERATION_QUOTE_TOKEN_AUDIENCE,
            "sub": "7",
            "request_hash": REQUEST_HASH,
            "quoted_point": 12,
            "iat": now - timedelta(minutes=2),
            "exp": now - timedelta(minutes=1),
        },
        GENERATION_QUOTE_SECRET,
        algorithm=GENERATION_QUOTE_ALGORITHM,
    )

    with pytest.raises(BusinessException, match="报价已过期"):
        verify_generation_quote_token(
            token=token,
            user_id=7,
            request_hash=REQUEST_HASH,
        )


def test_quote_token_is_bound_to_user_and_complete_request() -> None:
    token, _receipt = create_generation_quote_token(
        user_id=7,
        request_hash=REQUEST_HASH,
        quoted_point=12,
    )

    with pytest.raises(BusinessException, match="不属于当前用户"):
        verify_generation_quote_token(
            token=token,
            user_id=8,
            request_hash=REQUEST_HASH,
        )

    with pytest.raises(BusinessException, match="请求已变化"):
        verify_generation_quote_token(
            token=token,
            user_id=7,
            request_hash="b" * 64,
        )


@pytest.mark.parametrize("accepted", [False, True])
def test_changed_preview_price_preserves_accepted_task_recovery(monkeypatch, accepted):
    from types import SimpleNamespace
    from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
    setup_django()
    from applications.hidata_backend.hidata_common_backend.src.service import generation_service as service
    from applications.hidata_backend.hidata_common_backend.src.service import storage_quota_service as storage
    existing = SimpleNamespace(task_id="accepted") if accepted else None
    monkeypatch.setattr(service.GenerateService, "_validate_active_user", lambda user: SimpleNamespace(id=user))
    monkeypatch.setattr(service.GenerateService, "_build_create_request_hash", lambda request: REQUEST_HASH)
    monkeypatch.setattr(service.GenerateService, "_get_idempotent_task_response", lambda **kwargs: existing)
    monkeypatch.setattr(service.GenerateService, "_build_idempotency_lock_key", lambda **kwargs: "test-lock")
    monkeypatch.setattr(service, "verify_generation_quote_token", lambda **kwargs: SimpleNamespace(quoted_point=35))
    monkeypatch.setattr(storage, "ensure_storage_available", lambda *args: None)
    monkeypatch.setattr(service.redis_util, "acquire_lock", lambda **kwargs: "lease")
    monkeypatch.setattr(service.redis_util, "release_lock", lambda **kwargs: None)
    args = dict(user_id=3, request=SimpleNamespace(), idempotency_key="same-request", quote_token="receipt", expected_quote=34)
    if accepted:
        assert service.GenerateService.create_task(**args) is existing
    else:
        with pytest.raises(BusinessException, match="价格已更新"):
            service.GenerateService.create_task(**args)
