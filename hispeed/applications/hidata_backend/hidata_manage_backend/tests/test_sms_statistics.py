from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_manage_backend.src.service.sms_statistics_service import (
    SHANGHAI, SmsConfig, TencentSmsStatisticsService as Service,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

NOW = datetime(2026, 10, 20, 12, tzinfo=SHANGHAI)


def package(**changes):
    fields = dict(PackageId=1, PackageAmount=10000, CurrentUsage=125,
                  PackageType=1, PackageCreateTime=int((NOW - timedelta(days=2)).timestamp()),
                  PackageEffectiveTime=int((NOW - timedelta(days=1)).timestamp()),
                  PackageExpiredTime=int((NOW + timedelta(days=365)).timestamp()))
    fields.update(changes)
    return SimpleNamespace(**fields)


@pytest.mark.parametrize('changes,status,remaining', [
    ({}, 'active', 9875),
    ({'CurrentUsage': 10000}, 'exhausted', 0),
    ({'PackageExpiredTime': int((NOW - timedelta(seconds=1)).timestamp())}, 'expired', 9875),
    ({'PackageEffectiveTime': int((NOW + timedelta(days=1)).timestamp())}, 'upcoming', 9875),
])
def test_official_package_counts_and_validity(changes, status, remaining):
    value = Service._serialize_package(package(**changes), NOW)
    assert value['status'] == status
    assert value['remaining'] == remaining
    assert value['amount'] == 10000
    assert value['type'] == 'purchased'


def test_snapshot_sums_only_available_packages_and_preserves_official_send_counts(monkeypatch):
    monkeypatch.setattr(SmsConfig, 'load', lambda: SimpleNamespace(app_id='1400001234'))
    client = Mock()
    monkeypatch.setattr(Service, '_client', lambda _: client)
    packages = [dict(status=status, type=kind, amount=amount, used=used, remaining=remaining)
                for status, kind, amount, used, remaining in [
                    ('active', 'purchased', 10000, 125, 9875),
                    ('active', 'gift', 100, 20, 80),
                    ('expired', 'purchased', 500, 10, 490),
                    ('exhausted', 'purchased', 200, 200, 0),
                ]]
    monkeypatch.setattr(Service, '_fetch_packages', lambda *args: packages)
    client.SendStatusStatistics.return_value = SimpleNamespace(SendStatusStatistics=SimpleNamespace(
        RequestCount=20, RequestSuccessCount=18, FeeCount=24))
    result = Service._fetch()
    summary = result['package_summary']
    assert summary['remaining'] == 9955
    assert summary['purchased_remaining'] == 9875
    assert summary['historical_used'] == 355
    assert result['sdk_app_id'] == '***1234'
    assert client.SendStatusStatistics.call_count == 3
    for value in result['send_statistics'].values():
        assert (value['request_count'], value['success_count'], value['fee_count']) == (20, 18, 24)


def test_cache_refresh_and_failed_refresh_preserve_last_success(monkeypatch):
    monkeypatch.setattr(Service, '_cache', None)
    monkeypatch.setattr(Service, '_cache_deadline', 0)
    fetch = Mock(side_effect=[{'remaining': 10000}, {'remaining': 9999}, BusinessException('unavailable', 502)])
    monkeypatch.setattr(Service, '_fetch', fetch)
    assert Service.snapshot() == {'remaining': 10000}
    assert Service.snapshot() == {'remaining': 10000}
    assert fetch.call_count == 1
    assert Service.snapshot(refresh=True) == {'remaining': 9999}
    with pytest.raises(BusinessException): Service.snapshot(refresh=True)
    assert Service._cache == {'remaining': 9999}


def test_statistics_keep_provider_hour_precision_but_return_browser_timestamps():
    requests = []

    def send_statistics(request):
        requests.append(request)
        return SimpleNamespace(SendStatusStatistics=SimpleNamespace(
            RequestCount=5, RequestSuccessCount=3, FeeCount=3,
        ))

    result = Service._fetch_send_statistics(
        SimpleNamespace(SendStatusStatistics=send_statistics),
        'test-app',
        datetime(2026, 10, 20, tzinfo=SHANGHAI),
        datetime(2026, 10, 20, 15, 30, tzinfo=SHANGHAI),
    )
    assert requests[0].BeginTime == '2026102000'
    assert requests[0].EndTime == '2026102015'
    assert result['begin_time'] == '2026-10-20T00:00:00+08:00'
    assert result['end_time'] == '2026-10-20T15:30:00+08:00'
    assert (result['request_count'], result['success_count'], result['fee_count']) == (5, 3, 3)


def test_package_remaining_uses_provider_usage_and_missing_dates_stay_empty():
    result = Service._serialize_package(
        SimpleNamespace(PackageAmount=10000, CurrentUsage=3, PackageEffectiveTime=0,
                        PackageExpiredTime=0, PackageCreateTime=0, PackageType=1, PackageId=123),
        datetime(2026, 10, 20, tzinfo=SHANGHAI),
    )
    assert result['remaining'] == 9997
    assert result['used'] == 3
    assert result['effective_at'] == result['expires_at'] == ''
