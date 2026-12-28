"""A prepaid user must not lose production access after the domain split."""
from unittest.mock import Mock

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_common_backend.src.service import generation_entitlement_service as access
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService


def test_prepaid_user_can_query_and_submit_without_subscription(monkeypatch):
    monkeypatch.setattr(GenerateService, '_validate_active_user', Mock())
    monkeypatch.setattr(access.GenerationMapper, 'count_user_active_tasks', lambda _: 2)
    monkeypatch.setattr(access.GenerationMapper, 'count_user_submitted_tasks', lambda **_: 7)
    quota = GenerateService.get_generation_quota(4)
    assert quota.can_submit and quota.active_tasks == 2
    assert quota.submitted_tasks_today == 7
    assert quota.plan_code == 'open_access'
    assert GenerateService._validate_generation_entitlement(4)['access_mode'] == 'open'
