from __future__ import annotations

from datetime import timedelta
from typing import Any

from django.db.models import Count
from django.db.models import Sum as DSum
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    Order,
    PointTransaction,
)
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
    GenerateTask,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_manage_backend.src.service.log_service import (
    LogService,
)


class DashboardManageService:
    @staticmethod
    def dashboard_summary() -> dict[str, Any]:
        """只读聚合统计，不写任何数据。"""
        now = timezone.now()
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        week_start = today_start - timedelta(days=6)

        total_users = User.objects.exclude(status=3).count()
        total_orders = Order.objects.count()
        paid_orders = Order.objects.filter(status="paid").count()
        refunded_orders = Order.objects.filter(status="refunded").count()
        order_amount = (
            Order.objects.filter(status__in=["paid", "refunded"]).aggregate(
                t=DSum("amount")
            )["t"]
            or 0
        )
        total_points = (
            PointTransaction.objects.filter(change_amount__gt=0).aggregate(
                t=DSum("change_amount")
            )["t"]
            or 0
        )
        today_orders = Order.objects.filter(created_at__gte=today_start).count()
        week_orders = Order.objects.filter(created_at__gte=week_start).count()

        task_counts = dict(
            GenerateTask.objects.values("status")
            .annotate(c=Count("id"))
            .values_list("status", "c")
        )
        success_tasks = sum(
            v for k, v in task_counts.items() if k in LogService.SUCCESS
        )

        return {
            "total_users": total_users,
            "total_orders": total_orders,
            "paid_orders": paid_orders,
            "refunded_orders": refunded_orders,
            "order_amount": float(order_amount),
            "total_points_issued": float(total_points),
            "today_orders": today_orders,
            "week_orders": week_orders,
            "success_tasks": success_tasks,
            "task_total": sum(task_counts.values()),
        }
