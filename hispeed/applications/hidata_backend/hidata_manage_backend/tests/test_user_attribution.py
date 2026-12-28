from types import SimpleNamespace
import pytest
from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_manage_backend.src.service.user_service import UserManageService


def serialize(metadata=None, inviter=None, registered=False):
    user = SimpleNamespace(id=7, account='qa', username='', role='user', status=1,
        created_at=None, last_login_at=None, admin_metadata=metadata or {},
        admin_inviter_id=inviter, admin_invited_at_registration=registered,
        admin_inviter_code='P-TEST')
    return UserManageService.serialize_user(user, email='')


def test_company_invite_is_distinct_from_editable_profile_company():
    result = serialize({'referral': {'channel_code': 'QA', 'channel_name': '测试公司', 'recipient_user_id': 9, 'bound_at': '2026-11-16T01:00:00Z'}})
    assert result['registration_source'] == 'company'
    assert result['referral_company'] == '测试公司'
    assert result['referral_code'] == 'QA'
    assert result['referral_recipient_user_id'] == 9


@pytest.mark.parametrize('inviter,registered,source', [(9, True, 'personal'), (9, False, 'unrecorded'), (None, True, 'unrecorded')])
def test_existing_login_invitation_is_not_claimed_as_registration(inviter, registered, source):
    result = serialize(inviter=inviter, registered=registered)
    assert result['registration_source'] == source
    assert result['referral_code'] == ('P-TEST' if source == 'personal' else '')


def test_historical_missing_metadata_is_explicitly_unrecorded():
    assert serialize()['registration_source'] == 'unrecorded'
