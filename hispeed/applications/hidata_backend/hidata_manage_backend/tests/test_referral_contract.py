import pytest
from pydantic import ValidationError

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()
from applications.hidata_backend.hidata_common_backend.src.service.referral_service import (
    DEFAULT_RATES,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.referral_controller import (
    CommissionPolicyInput,
    ReferralCompanyInput,
    router,
)


def test_company_url_rejects_credentials_queries_and_wrong_application():
    for url in [
        "https://user:secret@example.com/login",
        "https://example.com/admin",
        "https://example.com/login?x=1",
    ]:
        with pytest.raises(ValidationError):
            ReferralCompanyInput(
                company_name="QA", recipient_user_id=1, landing_url=url
            )
    value = ReferralCompanyInput(
        company_name="QA", recipient_user_id=1, landing_url="https://example.com/login"
    )
    assert value.landing_url.endswith("/login")


def test_policy_has_exact_finite_percentage_set():
    assert CommissionPolicyInput(revision=0, rates=DEFAULT_RATES)
    for rates in [
        {},
        {**DEFAULT_RATES, "basic-monthly": "101"},
        {**DEFAULT_RATES, "basic-monthly": "NaN"},
    ]:
        with pytest.raises(ValidationError):
            CommissionPolicyInput(revision=0, rates=rates)


def test_every_management_referral_route_has_admin_dependency():
    assert len(router.routes) == 10
    for route in router.routes:
        from applications.hidata_backend.hidata_manage_backend.src.utils.security import (
            require_admin,
        )

        assert any(
            dependency.call is require_admin
            for dependency in route.dependant.dependencies
        ), route.path


@pytest.mark.parametrize(
    "password",
    [
        "short",
        "alllowercaseletters",
        "MissingSymbol123",
        "NOLOWERCASE123!",
        "NoNumbersPresent!",
    ],
)
def test_channel_account_requires_strong_password(password):
    from applications.hidata_backend.hidata_manage_backend.src.controller.referral_controller import (
        ChannelPasswordInput,
    )

    with pytest.raises(ValidationError):
        ChannelPasswordInput(password=password)


def test_channel_account_provision_uses_target_user_service_and_zero_account(
    monkeypatch,
):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from unittest.mock import Mock

    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
        UserPointAccount,
    )
    from applications.hidata_backend.hidata_manage_backend.src.controller import (
        referral_controller as controller,
    )
    from applications.hidata_backend.hidata_manage_backend.src.service.user_service import (
        UserManageService,
    )

    monkeypatch.setattr(controller.transaction, "atomic", nullcontext)
    invite = Mock(return_value={"id": 17})
    reset = Mock()
    points = Mock()
    audit = Mock()
    create = Mock()
    create.__wrapped__ = Mock(return_value=controller.success_response({"company": "created"}))
    monkeypatch.setattr(UserManageService, "invite_user", invite)
    monkeypatch.setattr(UserManageService, "reset_user_password", reset)
    monkeypatch.setattr(UserPointAccount.objects, "get_or_create", points)
    monkeypatch.setattr(controller, "audit", audit)
    monkeypatch.setattr(controller, "create_referral_company", create)
    body = controller.ChannelProvisionInput(
        account="partner_qa",
        password="StrongPassword123!",
        company_name="QA",
        landing_url="https://example.com/login",
    )
    result = controller.provision_channel_account.__wrapped__(
        body, SimpleNamespace(user_id=1)
    )
    assert result.data == {"company": "created"}
    assert invite.call_args.kwargs["role"] == "user"
    assert invite.call_args.kwargs["initial_points"] == 0
    reset.assert_called_once_with(17, "StrongPassword123!")
    points.assert_called_once_with(
        user_id=17, defaults={"balance": 0, "frozen_balance": 0}
    )
    assert "StrongPassword" not in str(audit.call_args)


def test_channel_password_reset_rejects_privileged_account(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from unittest.mock import Mock

    from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
        BusinessException,
    )
    from applications.hidata_backend.hidata_manage_backend.src.controller import (
        referral_controller as controller,
    )

    monkeypatch.setattr(controller.transaction, "atomic", nullcontext)
    config = Mock()
    config.filter.return_value.first.return_value = SimpleNamespace(
        config_value={"recipient_user_id": 7}
    )
    users = Mock()
    users.filter.return_value.first.return_value = None
    monkeypatch.setattr(
        controller.SystemConfig.objects, "select_for_update", Mock(return_value=config)
    )
    monkeypatch.setattr(
        controller.User.objects, "select_for_update", Mock(return_value=users)
    )
    with pytest.raises(BusinessException) as error:
        controller.reset_channel_password.__wrapped__(
            "QA",
            controller.ChannelPasswordInput(password="StrongPassword123!"),
            SimpleNamespace(user_id=1),
        )
    assert error.value.status_code == 422
    users.filter.assert_called_once_with(id=7, role="user", status=1)


@pytest.fixture(autouse=True)
def block_database(monkeypatch):
    from django.db.backends.base.base import BaseDatabaseWrapper

    def blocked(*args, **kwargs):
        raise AssertionError("No database access in contract tests")

    monkeypatch.setattr(BaseDatabaseWrapper, "ensure_connection", blocked)


@pytest.mark.parametrize("sessions_enabled", [False, True])
def test_password_reset_audits_without_secret_and_revokes_sessions(
    monkeypatch, sessions_enabled
):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from unittest.mock import Mock

    from applications.hidata_backend.hidata_common_backend.src.config.settings import (
        settings,
    )
    from applications.hidata_backend.hidata_common_backend.src.service.auth_session_service import (
        AuthSessionService,
    )
    from applications.hidata_backend.hidata_manage_backend.src.controller import (
        referral_controller as controller,
    )
    from applications.hidata_backend.hidata_manage_backend.src.service.user_service import (
        UserManageService,
    )

    monkeypatch.setattr(settings, "AUTH_SESSIONS_ENABLED", sessions_enabled)
    monkeypatch.setattr(controller.transaction, "atomic", nullcontext)
    config = Mock()
    config.filter.return_value.first.return_value = SimpleNamespace(
        config_value={"recipient_user_id": 7}
    )
    users = Mock()
    users.filter.return_value.first.return_value = SimpleNamespace(id=7)
    monkeypatch.setattr(
        controller.SystemConfig.objects, "select_for_update", Mock(return_value=config)
    )
    monkeypatch.setattr(
        controller.User.objects, "select_for_update", Mock(return_value=users)
    )
    reset, revoke, audit = Mock(), Mock(), Mock()
    monkeypatch.setattr(UserManageService, "reset_user_password", reset)
    monkeypatch.setattr(AuthSessionService, "revoke_all", revoke)
    monkeypatch.setattr(controller, "audit", audit)
    controller.reset_channel_password.__wrapped__(
        "QA",
        controller.ChannelPasswordInput(password="StrongPassword123!"),
        SimpleNamespace(user_id=1),
    )
    reset.assert_called_once_with(7, "StrongPassword123!")
    if sessions_enabled:
        revoke.assert_called_once_with(7, "admin_channel_password_reset")
    else:
        revoke.assert_not_called()
    assert "StrongPassword" not in str(audit.call_args)


def test_generated_channel_credentials_are_inside_response_data(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from unittest.mock import Mock
    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import UserPointAccount
    from applications.hidata_backend.hidata_manage_backend.src.controller import referral_controller as controller
    from applications.hidata_backend.hidata_manage_backend.src.service.user_service import UserManageService
    monkeypatch.setattr(controller.transaction, "atomic", nullcontext)
    monkeypatch.setattr(UserManageService, "invite_user", Mock(return_value={"id": 17}))
    monkeypatch.setattr(UserManageService, "reset_user_password", Mock())
    monkeypatch.setattr(UserPointAccount.objects, "get_or_create", Mock())
    monkeypatch.setattr(controller, "audit", Mock())
    create = Mock()
    create.__wrapped__ = Mock(return_value=controller.success_response({"code": "SCHOOL"}))
    monkeypatch.setattr(controller, "create_referral_company", create)
    response = controller.provision_channel_account.__wrapped__(
        controller.ChannelProvisionInput(company_name="学校", landing_url="https://example.com/login"),
        SimpleNamespace(user_id=1),
    )
    assert response.success and response.data["code"] == "SCHOOL"
    credentials = response.data["channel_credentials"]
    assert credentials["show_once"] is True
    assert credentials["account"].startswith("company_")
    controller.ChannelPasswordInput(password=credentials["temporary_password"])


def test_named_school_account_with_generated_password_is_supported(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.utils import admin_access
    from applications.hidata_backend.hidata_manage_backend.src.controller.referral_controller import ChannelProvisionInput
    monkeypatch.setattr(admin_access, "ADMIN_ACCOUNTS", {"hms_cjk", "hms_ljy", "hms_hhw", "HiSpeed_Admin"})
    body = ChannelProvisionInput(account='demo_school', company_name='学校', landing_url='https://example.com/login')
    assert body.account == 'demo_school' and body.password is None
    for name in ['hms_cjk', 'hms_ljy', 'HMS_HHW', 'hispeed_admin']:
        with pytest.raises(ValidationError, match='平台管理员账号'):
            ChannelProvisionInput(account=name, company_name='学校', landing_url='https://example.com/login')


def test_legacy_company_create_forwards_custom_account_and_generated_password(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from applications.hidata_backend.hidata_manage_backend.src.controller import referral_controller as controller

    provision = Mock()
    provision.__wrapped__ = Mock(return_value=controller.success_response({"code": "AB123"}))
    monkeypatch.setattr(controller, "provision_channel_account", provision)
    result = controller.create_referral_company.__wrapped__(
        controller.ReferralCompanyInput(
            account="demouni", company_name="示例学院", landing_url="https://example.com/login"
        ),
        SimpleNamespace(user_id=1),
    )
    forwarded = provision.__wrapped__.call_args.args[0]
    assert forwarded.account == "demouni" and forwarded.password is None
    assert result.data["code"] == "AB123"


def test_old_open_edit_forms_accept_unused_empty_account():
    from applications.hidata_backend.hidata_manage_backend.src.controller.referral_controller import ReferralCompanyUpdate
    body = ReferralCompanyUpdate(
        account="", company_name="旧客户端", recipient_user_id=4,
        landing_url="https://example.com/login", revision=2,
    )
    assert body.account is None and body.recipient_user_id == 4
