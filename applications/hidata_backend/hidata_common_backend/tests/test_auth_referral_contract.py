# ruff: noqa: E402
from inspect import unwrap
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from fastapi import Request, Response

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()
from applications.hidata_backend.hidata_common_backend.src.controller import (
    auth_controller as controller,
)
from applications.hidata_backend.hidata_common_backend.src.schema.auth_schema import (
    AuthLoginRequest,
    AuthRegisterRequest,
)


def test_register_forwards_validated_referral_to_domain_registration(monkeypatch):
    register = Mock(return_value=SimpleNamespace(id=91))
    monkeypatch.setattr(controller.UserService, "register", register)
    monkeypatch.setattr(
        controller.UserService,
        "login",
        lambda request, **kwargs: SimpleNamespace(user=object(), token="test"),
    )
    monkeypatch.setattr(controller, "_build_session", lambda *args, **kwargs: {})
    request = AuthRegisterRequest(
        account="referral-test", password="Password123!", referral_code="DEMO-123"
    )
    unwrap(controller.register)(
        request, Response(), Request({"type": "http", "headers": []})
    )
    assert register.call_args.args[0].referral_code == "DEMO-123"


@pytest.mark.parametrize('address, expected', [
    ('192.0.2.10', '192.0.2.10'),
    ('2001:db8::1', '2001:db8::1'),
    ('invalid', None),
])
def test_password_login_uses_validated_client_ip_not_forwarded_header(monkeypatch, address, expected):
    login = Mock(return_value=SimpleNamespace(user=object(), token='test'))
    monkeypatch.setattr(controller.UserService, 'login', login)
    monkeypatch.setattr(controller, '_build_session', lambda *args: {})
    request = Request({'type': 'http', 'client': (address, 1234),
                       'headers': [(b'x-forwarded-for', b'192.0.2.99')]})
    unwrap(controller.login)(AuthLoginRequest(account='ip_test', password='sample-password'), Response(), request)
    assert login.call_args.kwargs['client_ip'] == expected


def test_existing_login_clients_receive_explicit_no_mfa_flag(monkeypatch):
    from datetime import datetime, timezone
    from applications.hidata_backend.hidata_common_backend.src.schema.users_schema import UserResponseSchema
    monkeypatch.setattr(controller.settings, "AUTH_SESSIONS_ENABLED", False)
    monkeypatch.setattr(controller, "set_auth_cookies", lambda *args: None)
    user = UserResponseSchema(id=91, account="existing-client", role="user", status=1, created_at=datetime.now(timezone.utc))
    session = controller._build_session(user, "offline-token", Response()).model_dump(mode="json")
    assert session["mfa_required"] is False
    assert session["authenticated"] is True
    assert session["user"]["id"] == 91
