# ruff: noqa: E402
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()
from applications.hidata_backend.hidata_common_backend.src.service import (
    channel_reporting_service as service,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


def test_company_scope_uses_authenticated_recipient_and_rejects_other_owner(
    monkeypatch,
):
    query = Mock()
    query.filter.return_value.first.return_value = None
    monkeypatch.setattr(service.SystemConfig, "objects", query)
    with pytest.raises(BusinessException) as error:
        service.require_company(91, "OTHER")
    assert error.value.status_code == 403
    query.filter.assert_called_once_with(
        config_key="referral.company.OTHER", config_value__recipient_user_id=91
    )


def test_company_public_shape_excludes_recipient_account_and_policy():
    row = SimpleNamespace(
        status=2,
        config_value={
            "code": "QA",
            "company_name": "QA",
            "recipient_user_id": 123,
            "landing_url": "https://example.com/login",
            "private": "secret",
        },
    )
    value = service.public_company(row)
    assert value["promotion_url"] == "https://example.com/login/QA"
    assert value["enabled"] is False
    assert "123" not in str(value) and "secret" not in str(value)


def test_channel_me_does_not_expose_global_commission_policy(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.controller import (
        channel_controller,
    )

    monkeypatch.setattr(service, "companies_for_user", lambda user_id: [])
    result = channel_controller.channel_me.__wrapped__(91)
    assert result.data == {"companies": []}
