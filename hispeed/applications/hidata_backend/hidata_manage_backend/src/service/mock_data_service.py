from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MockAdminResult:
    data: Any
    message: str = "mock success"
    status_code: int = 200


class AdminMockDataService:
    @staticmethod
    def resolve(
        method: str, path: str, payload: Any | None = None
    ) -> MockAdminResult | None:
        method = method.upper()
        if method == "GET":
            return AdminMockDataService._resolve_get(path)
        if method in {"POST", "PUT", "PATCH", "DELETE"}:
            return AdminMockDataService._resolve_write(method, path, payload)
        return None

    @staticmethod
    def _resolve_get(path: str) -> MockAdminResult | None:
        exact_routes: dict[str, Any] = {
            "/api/admin/auth/me": {
                "id": 1,
                "account": "mock_admin",
                "username": "Mock Admin",
                "role": "super_admin",
            },
            "/api/admin/logs/health": {"status": "ok", "mode": "mock"},
            "/api/admin/logs/tasks": {
                "items": [
                    {
                        "id": 1001,
                        "user_id": 31,
                        "account": "demo_user",
                        "username": "Demo User",
                        "task_type": "image_generation",
                        "model": "gpt-image-mock",
                        "cost_point": 12,
                        "submitted_time": "2026-09-09 10:12:30",
                        "status": "success",
                        "preview_thumbnail_url": "/api/admin/logs/media/9001?thumbnail=true",
                        "preview_type": "image",
                    },
                    {
                        "id": 1002,
                        "user_id": 32,
                        "account": "ops_user",
                        "username": "Ops User",
                        "task_type": "video_generation",
                        "model": "mock-video-v1",
                        "cost_point": 20,
                        "submitted_time": "2026-09-09 10:18:05",
                        "status": "running",
                        "preview_thumbnail_url": "",
                        "preview_type": "video",
                    },
                ],
                "total": 2,
                "limit": 50,
                "offset": 0,
            },
            "/api/admin/logs/summary": {
                "success": 18,
                "running": 2,
                "failed": 1,
                "cost_point": 386,
            },
            "/api/admin/logs/users": [
                {
                    "user_id": 31,
                    "account": "demo_user",
                    "username": "Demo User",
                    "task_count": 12,
                }
            ],
            "/api/admin/logs/client": {
                "items": [
                    {
                        "id": 1,
                        "received_at": "2026-09-10T08:00:00+00:00",
                        "timestamp": "2026-09-10T08:00:00.000Z",
                        "level": "info",
                        "service": "hidata_manage_frontend",
                        "environment": "development",
                        "event": "route_transition",
                        "request_id": "web_mock_route",
                        "page_path": "/admin/system/logs",
                        "message": "",
                        "fields": {"from_path": "/", "to_path": "/system/logs"},
                    },
                    {
                        "id": 2,
                        "received_at": "2026-09-10T08:00:01+00:00",
                        "timestamp": "2026-09-10T08:00:01.000Z",
                        "level": "warn",
                        "service": "hidata_manage_frontend",
                        "environment": "development",
                        "event": "frontend_request_rejected",
                        "request_id": "web_mock_401",
                        "page_path": "/admin/system/logs",
                        "message": "",
                        "fields": {
                            "url": "/api/admin/logs/tasks",
                            "status_code": 401,
                        },
                    },
                ],
                "total": 2,
                "limit": 50,
                "offset": 0,
                "summary": {
                    "total": 2,
                    "errors": 0,
                    "warnings": 1,
                    "services": [{"service": "hidata_manage_frontend", "count": 2}],
                    "levels": {"info": 1, "warn": 1},
                },
            },
            "/api/admin/users": {
                "items": [
                    {
                        "id": 31,
                        "account": "demo_user",
                        "username": "Demo User",
                        "email": "demo@example.com",
                        "role": "user",
                        "points_balance": 1888,
                        "disabled": False,
                        "created_at": "2026-09-01 09:30:00",
                        "last_login_at": "2026-09-09 10:00:00",
                    }
                ],
                "total": 1,
            },
            "/api/admin/users/31": {
                "id": 31,
                "account": "demo_user",
                "username": "Demo User",
                "email": "demo@example.com",
                "phone": "13800000000",
                "company": "Mock Studio",
                "role": "user",
                "points_balance": 1888,
                "frozen_points": 120,
                "disabled": False,
                "created_at": "2026-09-01 09:30:00",
                "last_login_at": "2026-09-09 10:00:00",
                "recent_transactions": [
                    {
                        "id": 7001,
                        "account": "demo_user",
                        "change": 100,
                        "balance": 1888,
                        "reason": "Mock adjustment",
                        "created_at": "2026-09-09 10:10:00",
                    }
                ],
            },
            "/api/admin/system/configs": [
                {
                    "key": "admin.notice",
                    "value": "Mock admin notice",
                    "description": "Local preview value",
                    "updated_at": "2026-09-09 10:00:00",
                }
            ],
            "/api/admin/billing/plans": {
                "items": [
                    {
                        "code": "pro",
                        "name": "Pro",
                        "description": "Mock paid plan",
                        "points": 3000,
                        "price": 499.0,
                        "currency": "CNY",
                        "max_concurrent_tasks": 10,
                        "max_tasks_per_day": 100,
                        "enabled": True,
                        "created_at": "2026-09-01 09:00:00",
                        "updated_at": "2026-09-09 09:00:00",
                    }
                ],
                "total": 1,
            },
            "/api/admin/billing/point-transactions": {
                "items": [
                    {
                        "id": 7001,
                        "account": "demo_user",
                        "change": 100,
                        "balance": 1888,
                        "reason": "Mock adjustment",
                        "created_at": "2026-09-09 10:10:00",
                    }
                ],
                "total": 1,
            },
            "/api/admin/billing/orders": {
                "items": [
                    {
                        "order_no": "MOCK20260909001",
                        "account": "demo_user",
                        "amount": 499.0,
                        "status": "paid",
                        "points": 3000,
                        "subject": "Pro Mock Plan",
                        "order_type": "plan_purchase",
                        "currency": "CNY",
                        "credited_points": 3000,
                        "settlement_status": "credited",
                        "payments": [
                            {
                                "payment_no": "PMOCK20260909001",
                                "channel": "alipay",
                                "amount": "499.00",
                                "currency": "CNY",
                                "status": "success",
                                "third_party_trade_no": "ALI_MOCK_20260909001",
                                "created_at": "2026-09-09 09:50:10",
                                "paid_at": "2026-09-09 09:51:00",
                                "notified_at": "2026-09-09 09:51:03",
                                "failure_code": "",
                                "failure_message": "",
                                "last_checked_at": "2026-09-09T10:00:00+08:00",
                                "sync_error": "",
                                "settlement_source": "alipay.trade.query",
                            }
                        ],
                        "transactions": [
                            {
                                "transaction_no": "TXN-MOCK-001",
                                "type": "order_grant",
                                "change": 3000,
                                "balance_after": 1888,
                                "created_at": "2026-09-09 09:51:05",
                            }
                        ],
                        "created_at": "2026-09-09 09:50:00",
                        "paid_at": "2026-09-09 09:51:00",
                    }
                ],
                "total": 1,
                "summary": {
                    "orders": 1,
                    "payments": 1,
                    "paid_amount": "499.00",
                    "pending_credit": 0,
                },
            },
            "/api/admin/system/operations": {
                "items": [
                    {
                        "id": 8101,
                        "account": "mock_admin",
                        "action": "plan.update",
                        "detail": "Mock operation record",
                        "created_at": "2026-09-09 10:20:00",
                    }
                ],
                "total": 1,
            },
            "/api/admin/aiproviders": {
                "items": [
                    {
                        "id": 1,
                        "code": "mock-provider",
                        "name": "Mock Provider",
                        "provider_type": "image",
                        "enabled": True,
                    }
                ],
                "total": 1,
            },
            "/api/admin/aimodels": {
                "items": [
                    {
                        "id": 1,
                        "code": "gpt-image-mock",
                        "name": "GPT Image Mock",
                        "model_type": "image",
                        "provider_code": "mock-provider",
                        "provider_name": "Mock Provider",
                        "input_types": ["text"],
                        "output_types": ["image"],
                        "default_params": {"size": "1024x1024"},
                        "pricing_config": {"per_task": 12},
                        "enabled": True,
                        "created_at": "2026-09-01 09:00:00",
                    }
                ],
                "total": 1,
            },
            "/api/admin/dashboard/summary": {
                "total_users": 128,
                "total_orders": 36,
                "paid_orders": 32,
                "refunded_orders": 1,
                "order_amount": 15968.0,
                "total_points_issued": 96000.0,
                "today_orders": 4,
                "week_orders": 18,
                "success_tasks": 245,
                "task_total": 263,
                "today_revenue": 2495.0,
                "active_users": 42,
                "today_tasks": 31,
                "success_rate": 93.2,
                "daily_trend": [
                    {"label": "09-03", "revenue": 399, "tasks": 22, "users": 8},
                    {"label": "09-04", "revenue": 899, "tasks": 36, "users": 15},
                    {"label": "09-05", "revenue": 499, "tasks": 27, "users": 11},
                    {"label": "09-06", "revenue": 1298, "tasks": 49, "users": 19},
                    {"label": "09-07", "revenue": 699, "tasks": 30, "users": 10},
                    {"label": "09-08", "revenue": 1598, "tasks": 55, "users": 21},
                    {"label": "09-09", "revenue": 2495, "tasks": 61, "users": 24},
                ],
                "type_distribution": {
                    "image": 128,
                    "video": 64,
                    "audio": 22,
                    "text": 49,
                },
                "alerts": {
                    "failed_tasks": 1,
                    "stale_tasks": 2,
                    "disabled_providers": 0,
                    "total": 3,
                },
            },
        }
        if path in exact_routes:
            return MockAdminResult(exact_routes[path])
        if path.startswith("/api/admin/logs/tasks/"):
            return MockAdminResult(
                AdminMockDataService._task_detail(path.rsplit("/", 1)[-1])
            )
        return None

    @staticmethod
    def _resolve_write(
        method: str, path: str, payload: Any | None
    ) -> MockAdminResult | None:
        body = payload if isinstance(payload, dict) else {}
        if path == "/api/admin/users/invite" and method == "POST":
            account = str(body.get("account") or "invited_user")
            return MockAdminResult(
                {
                    "id": 99,
                    "account": account,
                    "username": body.get("username") or account,
                    "email": body.get("email") or "",
                    "role": body.get("role") or "user",
                    "points_balance": int(body.get("initial_points") or 0),
                    "disabled": False,
                    "created_at": "2026-09-09 10:30:00",
                    "last_login_at": "",
                },
                "mock invite success",
            )
        if path.startswith("/api/admin/users/") and path.endswith("/toggle"):
            return MockAdminResult({"disabled": False}, "mock user toggle success")
        if path.startswith("/api/admin/users/") and path.endswith("/password"):
            user_id = path.split("/")[-2]
            return MockAdminResult({"id": int(user_id)}, "mock password reset success")
        if path == "/api/admin/system/configs" and method == "PUT":
            return MockAdminResult(
                {
                    "key": body.get("key") or "mock.key",
                    "value": body.get("value") or "",
                    "description": "Mock saved config",
                    "updated_at": "2026-09-09 10:30:00",
                },
                "mock save success",
            )
        if path == "/api/admin/billing/point-transactions/adjust" and method == "POST":
            return MockAdminResult(
                {
                    "id": 7002,
                    "account": body.get("account") or "demo_user",
                    "change": int(body.get("change_amount") or 1),
                    "balance": 1889,
                    "reason": body.get("reason") or "Mock adjustment",
                    "created_at": "2026-09-09 10:30:00",
                },
                "mock adjust success",
            )
        if path == "/api/admin/billing/plans" and method == "POST":
            return MockAdminResult(
                AdminMockDataService._mock_plan(body),
                "mock plan create success",
            )
        if path.startswith("/api/admin/billing/plans/") and method == "PUT":
            return MockAdminResult(
                AdminMockDataService._mock_plan(body, path.split("/")[-1]),
                "mock plan update success",
            )
        if path.startswith("/api/admin/billing/payments/") and path.endswith(
            "/reconcile"
        ):
            return MockAdminResult(
                {"settlement_status": "credited", "credited_points": 3000},
                "mock reconcile success",
            )
        if path.startswith("/api/admin/billing/plans/") and path.endswith("/toggle"):
            return MockAdminResult(
                {
                    "code": path.split("/")[-2],
                    "name": "Pro",
                    "description": "Mock paid plan",
                    "points": 3000,
                    "price": 499.0,
                    "currency": "CNY",
                    "max_concurrent_tasks": 10,
                    "max_tasks_per_day": 100,
                    "enabled": False,
                },
                "mock plan toggle success",
            )
        if path == "/api/admin/aiproviders" and method == "POST":
            return MockAdminResult(
                AdminMockDataService._mock_provider(body),
                "mock provider create success",
            )
        if path.startswith("/api/admin/aiproviders/") and method == "PUT":
            return MockAdminResult(
                AdminMockDataService._mock_provider(body, path.split("/")[-1]),
                "mock provider update success",
            )
        if path.startswith("/api/admin/aiproviders/") and path.endswith("/toggle"):
            return MockAdminResult(
                AdminMockDataService._mock_provider(
                    {"name": "Mock Provider", "provider_type": "image"},
                    path.split("/")[-2],
                    enabled=False,
                ),
                "mock provider toggle success",
            )
        if path == "/api/admin/aimodels" and method == "POST":
            return MockAdminResult(
                AdminMockDataService._mock_model(body),
                "mock model create success",
            )
        if path.startswith("/api/admin/aimodels/") and method == "PUT":
            return MockAdminResult(
                AdminMockDataService._mock_model(body, path.split("/")[-1]),
                "mock model update success",
            )
        if path.startswith("/api/admin/aimodels/") and path.endswith("/toggle"):
            return MockAdminResult(
                AdminMockDataService._mock_model(
                    {
                        "name": "GPT Image Mock",
                        "model_type": "image",
                        "provider_code": "mock-provider",
                        "input_types": ["text"],
                        "output_types": ["image"],
                    },
                    path.split("/")[-2],
                    enabled=False,
                ),
                "mock model toggle success",
            )
        dynamic_prefixes = (
            "/api/admin/users/",
            "/api/admin/billing/plans",
            "/api/admin/billing/orders/",
            "/api/admin/content/",
            "/api/admin/aiproviders",
            "/api/admin/aimodels",
        )
        if path.startswith(dynamic_prefixes):
            return MockAdminResult({"mock": True, "method": method, "path": path})
        return None

    @staticmethod
    def _mock_plan(body: dict[str, Any], code: str | None = None) -> dict[str, Any]:
        return {
            "code": code or str(body.get("code") or "mock-plan"),
            "name": body.get("name") or "Mock Plan",
            "description": body.get("description") or "Mock plan for admin preview",
            "points": int(body.get("monthly_points") or body.get("points") or 0),
            "price": float(body.get("price_amount") or body.get("price") or 0),
            "currency": body.get("currency") or "CNY",
            "max_concurrent_tasks": int(body.get("max_concurrent_tasks") or 10),
            "max_tasks_per_day": body.get("max_tasks_per_day"),
            "enabled": True,
            "created_at": "2026-09-09 10:30:00",
            "updated_at": "2026-09-09 10:30:00",
        }

    @staticmethod
    def _mock_provider(
        body: dict[str, Any],
        code: str | None = None,
        *,
        enabled: bool = True,
    ) -> dict[str, Any]:
        return {
            "id": 2,
            "code": code or str(body.get("code") or "mock-provider"),
            "name": body.get("name") or "Mock Provider",
            "provider_type": body.get("provider_type") or "image",
            "enabled": enabled,
        }

    @staticmethod
    def _mock_model(
        body: dict[str, Any],
        code: str | None = None,
        *,
        enabled: bool = True,
    ) -> dict[str, Any]:
        output_types = body.get("output_types") or ["image"]
        return {
            "id": 2,
            "code": code or str(body.get("code") or "mock-model"),
            "name": body.get("name") or "Mock Model",
            "model_type": body.get("model_type") or "image",
            "provider_code": body.get("provider_code") or "mock-provider",
            "provider_name": "Mock Provider",
            "input_types": body.get("input_types") or ["text"],
            "output_types": output_types,
            "default_params": body.get("default_params") or {},
            "pricing_config": body.get("pricing_config") or {},
            "enabled": enabled,
            "created_at": "2026-09-09 10:30:00",
        }

    @staticmethod
    def _task_detail(task_id: str) -> dict[str, Any]:
        return {
            "id": 1001,
            "task_id": task_id or "GT-MOCK-1001",
            "user_id": 31,
            "account": "demo_user",
            "username": "Demo User",
            "task_type": "image_generation",
            "prompt": "A clean product preview for local admin testing",
            "model": "gpt-image-mock",
            "quoted_point": 12,
            "cost_point": 12,
            "refunded_point": 0,
            "billing_status": "charged",
            "submitted_time": "2026-09-09 10:12:30",
            "started_time": "2026-09-09 10:12:35",
            "provider_succeeded_time": "2026-09-09 10:12:48",
            "finished_time": "2026-09-09 10:12:50",
            "queue_duration_seconds": 5,
            "provider_duration_seconds": 13,
            "persistence_duration_seconds": 2,
            "total_duration_seconds": 20,
            "execution_stage": "finished",
            "attempt_count": 1,
            "timezone": "Asia/Shanghai",
            "utc_offset": "UTC+8",
            "raw_status": "success",
            "status": "success",
            "root_error": "",
            "error_code": "",
            "provider_error_code": "",
            "provider_http_status": None,
            "provider_task_id": "provider-mock-1001",
            "aiend_error_code": "",
            "failure_category": "",
            "failure_guidance": "",
            "raw_error": "",
            "preview_url": "/api/admin/logs/media/9001",
            "preview_thumbnail_url": "/api/admin/logs/media/9001?thumbnail=true",
            "preview_type": "image",
            "progress": 100,
            "output_count": 1,
            "outputs": [
                {
                    "file_id": 9001,
                    "output_type": "image",
                    "url": "/api/admin/logs/media/9001",
                }
            ],
            "token_usage": {
                "reported": True,
                "input_tokens": 128,
                "output_tokens": 64,
                "cached_tokens": 0,
                "reasoning_tokens": 0,
                "total_tokens": 192,
            },
            "usage_metrics": {"provider_cost": 0.012, "unit": "task"},
            "media_parameters": [
                {"key": "size", "label": "Size", "value": "1024x1024"},
                {"key": "quality", "label": "Quality", "value": "standard"},
            ],
            "platform_timings": {
                "queue_seconds": 5,
                "provider_seconds": 13,
                "persist_seconds": 2,
            },
            "request_payload": {
                "prompt": "A clean product preview for local admin testing",
                "model": "gpt-image-mock",
                "size": "1024x1024",
            },
            "provider_snapshot": {
                "provider": "mock-provider",
                "request_id": "mock-request-1001",
            },
            "execution_logs": [
                {
                    "time": "2026-09-09 10:12:30",
                    "stage": "submitted",
                    "level": "info",
                    "message": "Task accepted by admin mock pipeline",
                    "detail": {"task_id": task_id},
                },
                {
                    "time": "2026-09-09 10:12:48",
                    "stage": "provider_succeeded",
                    "level": "success",
                    "message": "Mock provider returned generated media",
                },
                {
                    "time": "2026-09-09 10:12:50",
                    "stage": "completed",
                    "level": "success",
                    "message": "Result persisted for admin preview",
                },
            ],
        }
