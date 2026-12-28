from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from fastapi import HTTPException

from applications.hidata_backend.hidata_canvas_backend.src.config.settings import (
    settings as canvas_settings,
    validate_runtime_settings as validate_canvas_runtime_settings,
)
from applications.hidata_backend.hidata_canvas_backend.src.utils.jwt_util import (
    decode_access_token as decode_canvas_access_token,
)
from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings as common_settings,
    validate_runtime_settings as validate_common_runtime_settings,
)
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
    create_access_token,
    decode_access_token as decode_common_access_token,
)


def test_common_token_is_validated_locally_by_canvas() -> None:
    token = create_access_token(user_id=42, account="canvas-user")

    common_claims = decode_common_access_token(token)
    canvas_claims = decode_canvas_access_token(token)

    assert canvas_claims["sub"] == "42"
    assert canvas_claims["iss"] == "hidata-common"
    assert "hidata_canvas_backend" in canvas_claims["aud"]
    assert canvas_claims["token_use"] == "access"
    assert canvas_claims["jti"] == common_claims["jti"]


def test_canvas_rejects_token_for_another_audience() -> None:
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": "42",
            "iat": now,
            "exp": now + timedelta(minutes=5),
            "iss": canvas_settings.JWT_ISSUER,
            "aud": ["hidata_manage_backend"],
            "jti": uuid4().hex,
            "token_use": "access",
        },
        canvas_settings.JWT_SECRET,
        algorithm=canvas_settings.JWT_ALGORITHM,
    )

    with pytest.raises(HTTPException) as exc_info:
        decode_canvas_access_token(token)

    assert exc_info.value.status_code == 401


def test_canvas_production_guard_blocks_unbilled_direct_execution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(canvas_settings, "APP_ENV", "production")
    monkeypatch.setattr(canvas_settings, "INTEGRATION_MOCK_ENABLED", False)
    monkeypatch.setattr(canvas_settings, "OSS_TRANSFER_MOCK_ENABLED", False)
    monkeypatch.setattr(canvas_settings, "JWT_LEGACY_CLAIMS_ALLOWED", False)
    monkeypatch.setattr(canvas_settings, "CANVAS_AIEND_DIRECT_TEXT_ENABLED", True)

    with pytest.raises(RuntimeError, match="durable billing"):
        validate_canvas_runtime_settings()


def test_common_production_guard_requires_strict_claims(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(common_settings, "APP_ENV", "production")
    monkeypatch.setattr(common_settings, "INTEGRATION_MOCK_ENABLED", False)
    monkeypatch.setattr(common_settings, "COOKIE_SECURE", True)
    monkeypatch.setattr(common_settings, "JWT_LEGACY_CLAIMS_ALLOWED", True)

    with pytest.raises(RuntimeError, match="JWT_LEGACY_CLAIMS_ALLOWED"):
        validate_common_runtime_settings()
