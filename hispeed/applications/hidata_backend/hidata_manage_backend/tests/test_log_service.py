import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()

from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
    GenerateTask,
)
from applications.hidata_backend.hidata_manage_backend.src.service.log_service import (
    LogService,
)


class LogServiceStatusTest(unittest.TestCase):
    def test_detail_serializes_actual_target_entity_without_source_only_fields(self):
        task = GenerateTask(
            id=1,
            task_id="GT-test",
            task_type="text_to_image",
            status="pending",
            quoted_point=10,
            cost_point=0,
            result_summary={"_provider_job": {"phase": "unknown"}},
        )
        from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
            User,
        )

        task.user = User(id=1, account="test", username="test")
        with patch.object(LogService, "_preview", return_value=("", "", "image")):
            result = LogService._serialize(task)
        self.assertEqual(result["execution_stage"], "unknown")
        self.assertIsNone(result["attempt_count"])
        self.assertEqual(result["provider_succeeded_time"], "")

    def test_admin_generation_query_registers_all_related_models(self):
        query = GenerateTask.objects.select_related(
            "user",
            "model",
        ).filter(id=11779)

        self.assertIn("generate_tasks", str(query.query))

    def test_admin_log_preview_uses_authenticated_media_endpoint(self):
        file_record = SimpleNamespace(
            id=73,
            status=1,
            public_url=None,
        )
        output = SimpleNamespace(
            file=file_record,
            output_type="video",
        )
        task = SimpleNamespace(
            task_type="video_generation",
            outputs=SimpleNamespace(
                all=lambda: [output],
            ),
        )

        self.assertEqual(
            LogService._preview(task),
            (
                "/api/admin/logs/media/73",
                "/api/admin/logs/media/73?thumbnail=true",
                "video",
            ),
        )

    def test_admin_log_preview_ignores_inactive_file(self):
        output = SimpleNamespace(
            file=SimpleNamespace(
                id=73,
                status=2,
                public_url=None,
            ),
            output_type="image",
        )
        task = SimpleNamespace(
            task_type="image_generation",
            outputs=SimpleNamespace(
                all=lambda: [output],
            ),
        )

        self.assertEqual(
            LogService._preview(task),
            ("", "", "image"),
        )

    def test_admin_log_list_item_omits_heavy_detail_fields(self):
        task = SimpleNamespace(
            id=91,
            user_id=7,
            user=SimpleNamespace(account="demo", username="管理员"),
            task_type="image_generation",
            model=SimpleNamespace(code="image-model"),
            cost_point=12,
            submitted_at=datetime(2026, 8, 7, 2, 0, tzinfo=timezone.utc),
            status="success",
            prompt="a" * 5000,
            error_message="b" * 5000,
            outputs=SimpleNamespace(all=list),
        )

        result = LogService._serialize_list_item(task)

        self.assertEqual(result["id"], 91)
        self.assertEqual(result["status"], "success")
        self.assertNotIn("prompt", result)
        self.assertNotIn("raw_error", result)
        self.assertNotIn("failure_guidance", result)
        self.assertNotIn("preview_url", result)

    def test_admin_summary_uses_short_redis_cache(self):
        cached = {
            "success": "3",
            "running": 2,
            "failed": 1,
            "cost_point": "99",
        }
        with (
            patch.object(LogService, "_cached_json", return_value=cached),
            patch.object(LogService, "_base_query") as base_query,
        ):
            result = LogService.task_summary("", None)

        self.assertEqual(
            result,
            {
                "success": 3,
                "running": 2,
                "failed": 1,
                "cost_point": 99,
            },
        )
        base_query.assert_not_called()

    def test_admin_log_status_mapping(self):
        cases = [
            ("success", "success"),
            ("succeeded", "success"),
            ("pending", "running"),
            ("processing", "running"),
            ("running", "running"),
            ("failed", "failed"),
            ("cancelled", "failed"),
        ]

        for raw_status, expected in cases:
            with self.subTest(raw_status=raw_status):
                self.assertEqual(
                    LogService._status(raw_status),
                    expected,
                )

    def test_admin_log_prefers_provider_raw_failure_snapshot(self):
        now = datetime(2026, 8, 7, 2, 0, tzinfo=timezone.utc)
        task = SimpleNamespace(
            id=92,
            task_id="GT-92",
            user_id=7,
            user=SimpleNamespace(account="demo", username="管理员"),
            task_type="text_to_image",
            prompt="test",
            model=SimpleNamespace(code="wavespeed-model"),
            quoted_point=20,
            cost_point=0,
            submitted_at=now,
            started_at=now,
            provider_succeeded_at=None,
            finished_at=now,
            execution_stage="provider_pending",
            provider_task_id="provider-task-model-92",
            attempt_count=1,
            status="failed",
            error_code="CONTENT_POLICY_VIOLATION",
            error_message="生成被内容审核拦截",
            provider_result_snapshot={
                "provider_error": {
                    "message": '{"code":1200,"error":"provider raw"}',
                    "provider_error_code": "1200",
                    "provider_task_id": "provider-task-92",
                    "aiend_error_code": "AIEND_HTTP_422",
                    "http_status": 422,
                },
            },
            outputs=SimpleNamespace(all=list),
        )

        result = LogService._serialize(task)

        self.assertEqual(result["task_id"], "GT-92")
        self.assertNotIn("task_no", result)
        self.assertEqual(
            result["raw_error"],
            '{"code":1200,"error":"provider raw"}',
        )
        self.assertEqual(result["provider_http_status"], 422)
        self.assertEqual(result["provider_task_id"], "provider-task-92")
        self.assertEqual(result["aiend_error_code"], "AIEND_HTTP_422")

    def test_admin_log_uses_durable_task_id_when_error_snapshot_lost_it(self):
        now = datetime(2026, 8, 17, 8, 29, tzinfo=timezone.utc)
        task = SimpleNamespace(
            id=11728,
            task_id="GT-11728",
            user_id=7,
            user=SimpleNamespace(account="demo", username="管理员"),
            task_type="image_to_image",
            prompt="test",
            model=SimpleNamespace(code="gpt-image-2-image-edit"),
            quoted_point=110,
            cost_point=0,
            submitted_at=now,
            started_at=now,
            provider_succeeded_at=None,
            finished_at=now,
            execution_stage="provider_submitted",
            provider_task_id="wavespeed-completed-11728",
            attempt_count=2,
            status="failed",
            error_code="AIEND_HTTP_400",
            error_message="WaveSpeed任务查询暂时不可用",
            provider_result_snapshot={
                "provider_error": {
                    "message": "WaveSpeed任务查询暂时不可用",
                    "provider_task_id": "",
                    "aiend_error_code": "AIEND_HTTP_400",
                    "http_status": 400,
                },
            },
            outputs=SimpleNamespace(all=list),
        )

        result = LogService._serialize(task)

        self.assertEqual(
            result["provider_task_id"],
            "wavespeed-completed-11728",
        )

    def test_admin_log_classifies_hidden_provider_configuration_error(self):
        now = datetime(2026, 8, 17, 12, 25, tzinfo=timezone.utc)
        task = SimpleNamespace(
            id=11779,
            task_id="GT-11779",
            user_id=30,
            user=SimpleNamespace(account="hms_cyy", username="hms_cyy"),
            task_type="video_to_video",
            prompt="test",
            model=SimpleNamespace(code="happyhorse-1-0-video-edit"),
            quoted_point=20,
            cost_point=0,
            submitted_at=now,
            started_at=now,
            provider_succeeded_at=None,
            finished_at=now,
            execution_stage="provider_pending",
            provider_task_id=None,
            attempt_count=3,
            status="failed",
            error_code="AIEND_HTTP_500",
            error_message="AI生成服务执行失败",
            provider_result_snapshot={
                "provider_error": {
                    "message": (
                        '{"exception_type":"RuntimeError","message":'
                        '"视频模型环境变量未配置：'
                        'ALIBAILIAN_HAPPYHORSE_1_0_VIDEO_EDIT_MODEL"}'
                    ),
                    "aiend_error_code": "AIEND_HTTP_500",
                    "http_status": 500,
                },
            },
            outputs=SimpleNamespace(all=list),
        )

        result = LogService._serialize(task)

        self.assertEqual(
            result["error_code"],
            "PROVIDER_MODEL_NOT_CONFIGURED",
        )
        self.assertIn("模型尚未完成服务配置", result["root_error"])
        self.assertIn("环境变量未配置", result["raw_error"])

    def test_admin_log_summary_uses_grouped_status_rows(self):
        self.assertEqual(
            LogService._summary_from_groups(
                [
                    {
                        "status": "success",
                        "task_count": 3,
                        "cost_point": 120,
                    },
                    {
                        "status": "processing",
                        "task_count": 2,
                        "cost_point": 10,
                    },
                    {
                        "status": "failed",
                        "task_count": 4,
                        "cost_point": None,
                    },
                ]
            ),
            {
                "success": 3,
                "running": 2,
                "failed": 4,
                "cost_point": 130,
            },
        )

    def test_admin_log_time_uses_shanghai_utc_plus_eight(self):
        submitted_at = datetime(
            2026,
            7,
            27,
            7,
            51,
            57,
            tzinfo=timezone.utc,
        )

        self.assertEqual(
            LogService._format_shanghai_time(submitted_at),
            "2026-07-27 15:51:57",
        )

    def test_admin_log_duration_exposes_queue_bottleneck(self):
        submitted_at = datetime(
            2026,
            8,
            4,
            7,
            54,
            55,
            tzinfo=timezone.utc,
        )
        started_at = datetime(
            2026,
            8,
            4,
            8,
            1,
            55,
            tzinfo=timezone.utc,
        )

        self.assertEqual(
            LogService._duration_seconds(
                submitted_at,
                started_at,
            ),
            420.0,
        )
        self.assertIsNone(
            LogService._duration_seconds(
                submitted_at,
                None,
            )
        )
