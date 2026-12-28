"""No network/database: cross-service session enforcement contracts."""

from unittest.mock import Mock

import httpx
import pytest
from fastapi import HTTPException

from applications.hidata_backend.shared.auth import session_introspection as remote

PAYLOAD = {"sub": "42", "sid": "test-session", "sv": 2}


@pytest.fixture
def client(monkeypatch):
    response = httpx.Response(
        200,
        json={
            "data": {
                "sessions_enabled": True,
                "user_id": "42",
                "session_id": "test-session",
                "version": 2,
            }
        },
        request=httpx.Request("GET", "http://common/api/auth/session-status"),
    )
    client = Mock()
    client.get.return_value = response
    context = Mock()
    context.__enter__ = Mock(return_value=client)
    context.__exit__ = Mock(return_value=False)
    factory = Mock(return_value=context)
    monkeypatch.setattr(remote.httpx, "Client", factory)
    return client, factory


def test_online_validated_every_time(client):
    transport, factory = client
    for _ in range(2):
        remote.validate_remote_session("signed-token", PAYLOAD, "http://common")
    assert transport.get.call_count == 2
    assert factory.call_args.kwargs == {
        "timeout": 3.0,
        "trust_env": False,
        "follow_redirects": False,
    }
    assert transport.get.call_args.kwargs["cookies"] == {"access_token": "signed-token"}


@pytest.mark.parametrize("status", [401, 403, 500, 302])
def test_fail_closed_status(client, status):
    transport, _ = client
    transport.get.return_value = httpx.Response(
        status, json={}, request=httpx.Request("GET", "http://common")
    )
    with pytest.raises(HTTPException) as error:
        remote.validate_remote_session("token", PAYLOAD, "http://common")
    assert error.value.status_code == (401 if status == 401 else 503)


@pytest.mark.parametrize(
    "data",
    [
        None,
        {},
        {"sessions_enabled": False},
        {"sessions_enabled": True, "user_id": "99"},
        {
            "sessions_enabled": True,
            "user_id": "42",
            "session_id": "test-session",
            "version": 1,
        },
    ],
)
def test_disabled_malformed_or_mismatch_never_accepted(client, data):
    client[0].get.return_value = httpx.Response(
        200, json={"data": data}, request=httpx.Request("GET", "http://common")
    )
    with pytest.raises(HTTPException):
        remote.validate_remote_session("token", PAYLOAD, "http://common")


def test_outage_does_not_accept_local_jwt(client):
    client[0].get.side_effect = httpx.TimeoutException("timeout")
    with pytest.raises(HTTPException) as error:
        remote.validate_remote_session("token", PAYLOAD, "http://common")
    assert error.value.status_code == 503


@pytest.mark.parametrize("payload", [{"sub": "42"}, {**PAYLOAD, "sv": True}])
def test_legacy_sessionless_claims_denied_before_network(client, payload):
    with pytest.raises(HTTPException) as error:
        remote.validate_remote_session("token", payload, "http://common")
    assert error.value.status_code == 401
    client[0].get.assert_not_called()


@pytest.mark.parametrize(
    "url", ["https://user:password@common", "file:///tmp/a", "https://common?token=x"]
)
def test_invalid_urls_do_not_leak_token(client, url):
    with pytest.raises(HTTPException):
        remote.validate_remote_session("token", PAYLOAD, url)
    client[0].get.assert_not_called()


def test_canvas_checks_revocation_after_local_verification(monkeypatch):
    import jwt

    from applications.hidata_backend.hidata_canvas_backend.src.utils import jwt_util as module

    monkeypatch.setattr(module.settings, "AUTH_SESSIONS_ENABLED", True)
    monkeypatch.setattr(module, "JWT_ALGORITHM", "HS256")
    claims = {**PAYLOAD, "token_use": "access"}
    monkeypatch.setattr(module, "_decode_strict", Mock(return_value=claims))
    check = Mock(side_effect=HTTPException(401, "revoked"))
    monkeypatch.setattr(remote, "validate_remote_session", check)
    with pytest.raises(HTTPException) as error:
        module.decode_access_token("locally-valid")
    assert error.value.status_code == 401
    check.assert_called_once()
    check.reset_mock()
    monkeypatch.setattr(
        module, "_decode_strict", Mock(side_effect=jwt.InvalidTokenError())
    )
    with pytest.raises(HTTPException):
        module.decode_access_token("invalid-signature")
    check.assert_not_called()
    monkeypatch.setattr(module.settings, "AUTH_SESSIONS_ENABLED", False)
    monkeypatch.setattr(module, "_decode_strict", Mock(return_value=claims))
    assert module.decode_access_token("valid") == claims
    check.assert_not_called()
