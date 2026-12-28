import unittest
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.hidata_manage_backend.src.service.user_service import UserManageService


SERVICE = "applications.hidata_backend.hidata_manage_backend.src.service.user_service"


class UserConsumptionTest(unittest.TestCase):
    @patch(f"{SERVICE}.GenerateTask")
    @patch(f"{SERVICE}.User")
    def test_shanghai_full_day_range_and_summary_are_independent_of_page(self, users, tasks):
        users.objects.exclude.return_value.filter.return_value.exists.return_value = True
        query = tasks.objects.filter.return_value.exclude.return_value
        query.aggregate.return_value = {"points": 880, "count": 21}
        ordered = query.select_related.return_value.order_by.return_value
        ordered.__getitem__ = Mock(return_value=[SimpleNamespace(
            id=42, task_id="GT-42", title="插画", task_type="text_to_image",
            user_id=7, user=SimpleNamespace(account="designer", username="设计师"),
            model=SimpleNamespace(name="图像模型"), cost_point=80,
            finished_at=datetime(2026, 10, 30, 15, 59, 59, 999999, tzinfo=timezone.utc),
        )])

        result = UserManageService.get_user_consumption(
            7, start_date=date(2026, 10, 1), end_date=date(2026, 10, 30), offset=20, limit=20,
        )

        filters = tasks.objects.filter.call_args.kwargs
        self.assertEqual(filters["user_id"], 7)
        self.assertEqual(filters["status"], "success")
        self.assertEqual(filters["finished_at__gte"].astimezone(timezone.utc), datetime(2026, 9, 30, 16, tzinfo=timezone.utc))
        self.assertEqual(filters["finished_at__lt"].astimezone(timezone.utc), datetime(2026, 10, 30, 16, tzinfo=timezone.utc))
        tasks.objects.filter.return_value.exclude.assert_called_once_with(task_type="workflow_snapshot")
        query.select_related.return_value.order_by.assert_called_once_with("-finished_at", "-id")
        ordered.__getitem__.assert_called_once_with(slice(20, 40))
        self.assertEqual(result["total"], 21)
        self.assertEqual(result["summary"]["total_consumed_points"], 880)
        self.assertEqual(result["items"][0]["cost_point"], 80)
        self.assertEqual(result["items"][0]["user_id"], 7)
        self.assertEqual(result["items"][0]["finished_at"], "2026-10-30 23:59:59")

    @patch(f"{SERVICE}.GenerateTask")
    @patch(f"{SERVICE}.User")
    def test_empty_range_returns_zero(self, users, tasks):
        users.objects.exclude.return_value.filter.return_value.exists.return_value = True
        query = tasks.objects.filter.return_value.exclude.return_value
        query.aggregate.return_value = {"points": None, "count": 0}
        query.select_related.return_value.order_by.return_value.__getitem__ = Mock(return_value=[])
        result = UserManageService.get_user_consumption(7, start_date=date(2026, 10, 30), end_date=date(2026, 10, 30))
        self.assertEqual(result, {"total": 0, "summary": {"total_consumed_points": 0}, "items": []})

    @patch(f"{SERVICE}.GenerateTask")
    @patch(f"{SERVICE}.User")
    def test_all_users_summary_and_details_preserve_user_identity(self, users, tasks):
        query = tasks.objects.filter.return_value.exclude.return_value
        query.aggregate.return_value = {"points": 120, "count": 2}
        query.select_related.return_value.order_by.return_value.__getitem__ = Mock(return_value=[
            SimpleNamespace(
                id=user_id, task_id=f"GT-{user_id}", title="", task_type="text_to_image",
                user_id=user_id, user=SimpleNamespace(account=f"user{user_id}", username=""),
                model=None, cost_point=60, finished_at=None,
            ) for user_id in [7, 8]
        ])
        result = UserManageService.get_user_consumption(start_date=date(2026, 10, 1), end_date=date(2026, 10, 30))
        users.objects.exclude.assert_not_called()
        self.assertNotIn("user_id", tasks.objects.filter.call_args.kwargs)
        self.assertEqual(result["summary"]["total_consumed_points"], 120)
        self.assertEqual([item["account"] for item in result["items"]], ["user7", "user8"])

    @patch(f"{SERVICE}.GenerateTask")
    @patch(f"{SERVICE}.User")
    def test_invalid_range_and_missing_user_never_query_consumption(self, users, tasks):
        with self.assertRaises(BusinessException):
            UserManageService.get_user_consumption(7, start_date=date(2026, 10, 30), end_date=date(2026, 10, 1))
        users.objects.exclude.assert_not_called()
        users.objects.exclude.return_value.filter.return_value.exists.return_value = False
        with self.assertRaises(BusinessException):
            UserManageService.get_user_consumption(7, start_date=date(2026, 10, 1), end_date=date(2026, 10, 30))
        tasks.objects.filter.assert_not_called()

    @patch(f"{SERVICE}.GenerateTask")
    @patch(f"{SERVICE}.User")
    def test_usage_uses_submission_date_and_does_not_filter_out_failed_calls(self, users, tasks):
        users.objects.exclude.return_value.filter.return_value.exists.return_value = True
        UserManageService.consumption_tasks(7, start_date=date(2026, 11, 16), end_date=date(2026, 11, 16), mode='usage')
        filters = tasks.objects.filter.call_args.kwargs
        self.assertNotIn('status', filters)
        self.assertEqual(filters['submitted_at__gte'].astimezone(timezone.utc), datetime(2026, 11, 15, 16, tzinfo=timezone.utc))
        self.assertEqual(filters['submitted_at__lt'].astimezone(timezone.utc), datetime(2026, 11, 16, 16, tzinfo=timezone.utc))
