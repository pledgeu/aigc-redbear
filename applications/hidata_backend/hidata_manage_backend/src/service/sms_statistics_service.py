"""Read-only Tencent Cloud SMS usage and package statistics for admins."""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
from threading import Lock
import time
from zoneinfo import ZoneInfo

from applications.hidata_backend.hidata_common_backend.src.provider.sms.tencent_sms import (
    SmsConfig,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


logger = logging.getLogger(__name__)
SHANGHAI = ZoneInfo("Asia/Shanghai")


class TencentSmsStatisticsService:
    """Aggregate Tencent's official counters without exposing credentials."""

    _cache: dict | None = None
    _cache_deadline = 0.0
    _cache_lock = Lock()
    _cache_seconds = 60

    @classmethod
    def snapshot(cls, *, refresh: bool = False) -> dict:
        now_monotonic = time.monotonic()
        if not refresh and cls._cache is not None and now_monotonic < cls._cache_deadline:
            return cls._cache

        with cls._cache_lock:
            now_monotonic = time.monotonic()
            if not refresh and cls._cache is not None and now_monotonic < cls._cache_deadline:
                return cls._cache
            value = cls._fetch()
            cls._cache = value
            cls._cache_deadline = time.monotonic() + cls._cache_seconds
            return value

    @staticmethod
    def _client(config: SmsConfig):
        if not config.secret_id or not config.secret_key or not config.app_id:
            raise BusinessException("腾讯云短信统计尚未配置完整", 503)

        from tencentcloud.common import credential
        from tencentcloud.common.profile.client_profile import ClientProfile
        from tencentcloud.common.profile.http_profile import HttpProfile
        from tencentcloud.sms.v20210111 import sms_client

        profile = HttpProfile(endpoint="sms.tencentcloudapi.com", reqTimeout=10)
        return sms_client.SmsClient(
            credential.Credential(config.secret_id, config.secret_key),
            config.region,
            ClientProfile(httpProfile=profile),
        )

    @classmethod
    def _fetch(cls) -> dict:
        config = SmsConfig.load()
        now = datetime.now(SHANGHAI)
        try:
            client = cls._client(config)
            packages = cls._fetch_packages(client, config.app_id, now)
            send_statistics = {
                "today": cls._fetch_send_statistics(
                    client, config.app_id, now.replace(hour=0, minute=0, second=0, microsecond=0), now
                ),
                "last_7_days": cls._fetch_send_statistics(
                    client,
                    config.app_id,
                    (now - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0),
                    now,
                ),
                "last_30_days": cls._fetch_send_statistics(
                    client,
                    config.app_id,
                    (now - timedelta(days=29)).replace(hour=0, minute=0, second=0, microsecond=0),
                    now,
                ),
            }
        except BusinessException:
            raise
        except Exception as exc:
            logger.warning(
                "Tencent SMS statistics failed type=%s code=%s",
                type(exc).__name__,
                exc.get_code() if hasattr(exc, "get_code") else "transport_or_sdk_error",
            )
            raise BusinessException(
                "腾讯云短信统计读取失败，请检查子账号的短信只读权限或稍后重试",
                502,
            ) from None

        active_packages = [item for item in packages if item["status"] == "active"]
        purchased_packages = [item for item in active_packages if item["type"] == "purchased"]
        gift_packages = [item for item in active_packages if item["type"] == "gift"]

        def total(items: list[dict], field: str) -> int:
            return sum(int(item[field]) for item in items)

        summary = {
            "active_package_count": len(active_packages),
            "package_count": len(packages),
            "active_amount": total(active_packages, "amount"),
            "active_used": total(active_packages, "used"),
            "remaining": total(active_packages, "remaining"),
            "purchased_amount": total(purchased_packages, "amount"),
            "purchased_used": total(purchased_packages, "used"),
            "purchased_remaining": total(purchased_packages, "remaining"),
            "gift_amount": total(gift_packages, "amount"),
            "gift_remaining": total(gift_packages, "remaining"),
            "historical_used": total(packages, "used"),
        }
        return {
            "provider": "腾讯云短信",
            "sdk_app_id": cls._mask_app_id(config.app_id),
            "updated_at": now.isoformat(timespec="seconds"),
            "cache_seconds": cls._cache_seconds,
            "package_summary": summary,
            "send_statistics": send_statistics,
            "packages": packages,
        }

    @staticmethod
    def _fetch_send_statistics(client, app_id: str, begin: datetime, end: datetime) -> dict:
        from tencentcloud.sms.v20210111 import models

        request = models.SendStatusStatisticsRequest()
        request.BeginTime = begin.strftime("%Y%m%d%H")
        request.EndTime = end.strftime("%Y%m%d%H")
        request.SmsSdkAppId = app_id
        request.Limit = 0
        request.Offset = 0
        response = client.SendStatusStatistics(request)
        statistics = response.SendStatusStatistics
        return {
            # JavaScript Date requires minutes in an ISO date-time. Keep the
            # Tencent request hour-based, but return complete timestamps to UI.
            "begin_time": begin.isoformat(timespec="seconds"),
            "end_time": end.isoformat(timespec="seconds"),
            "request_count": int(statistics.RequestCount or 0),
            "success_count": int(statistics.RequestSuccessCount or 0),
            "fee_count": int(statistics.FeeCount or 0),
        }

    @classmethod
    def _fetch_packages(cls, client, app_id: str, now: datetime) -> list[dict]:
        from tencentcloud.sms.v20210111 import models

        result = []
        offset = 0
        page_size = 500
        while offset < 10_000:
            request = models.SmsPackagesStatisticsRequest()
            request.SmsSdkAppId = app_id
            request.Limit = page_size
            request.Offset = offset
            request.BeginTime = "2015010100"
            request.EndTime = now.strftime("%Y%m%d%H")
            response = client.SmsPackagesStatistics(request)
            rows = response.SmsPackagesStatisticsSet or []
            result.extend(cls._serialize_package(row, now) for row in rows)
            if len(rows) < page_size:
                break
            offset += page_size

        result.sort(
            key=lambda item: (item["status"] == "active", item["created_at"]),
            reverse=True,
        )
        return result

    @staticmethod
    def _serialize_package(row, now: datetime) -> dict:
        amount = int(row.PackageAmount or 0)
        used = min(max(int(row.CurrentUsage or 0), 0), amount)
        now_timestamp = int(now.timestamp())
        effective_timestamp = int(row.PackageEffectiveTime or 0)
        expired_timestamp = int(row.PackageExpiredTime or 0)
        if used >= amount:
            status = "exhausted"
        elif expired_timestamp and now_timestamp >= expired_timestamp:
            status = "expired"
        elif effective_timestamp and now_timestamp < effective_timestamp:
            status = "upcoming"
        else:
            status = "active"
        return {
            "id": str(row.PackageId or ""),
            "type": "purchased" if int(row.PackageType or 0) == 1 else "gift",
            "amount": amount,
            "used": used,
            "remaining": max(amount - used, 0),
            "status": status,
            "created_at": TencentSmsStatisticsService._timestamp(int(row.PackageCreateTime or 0)),
            "effective_at": TencentSmsStatisticsService._timestamp(effective_timestamp),
            "expires_at": TencentSmsStatisticsService._timestamp(expired_timestamp),
        }

    @staticmethod
    def _timestamp(value: int) -> str:
        if not value:
            return ""
        return datetime.fromtimestamp(value, SHANGHAI).isoformat(timespec="seconds")

    @staticmethod
    def _mask_app_id(value: str) -> str:
        if len(value) <= 4:
            return value
        return f"***{value[-4:]}"
