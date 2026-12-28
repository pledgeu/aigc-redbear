import unittest
from datetime import date, datetime, timezone
from unittest.mock import patch

from openpyxl import load_workbook

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_manage_backend.src.service.consumption_export_service import export_user_consumption


EXPORT = "applications.hidata_backend.hidata_manage_backend.src.service.consumption_export_service"


class ConsumptionExportTest(unittest.TestCase):
    @patch(f"{EXPORT}.UserManageService.consumption_tasks")
    def test_full_export_reconciles_summary_and_preserves_literal_text(self, query):
        records = [
            (datetime(2026, 10, 30, 15, 59, 59, tzinfo=timezone.utc),
             123456789012345678, '=HYPERLINK("test")', "昵称", f"GT-{i}", "=1+1\x00", "text_to_image", "图像模型", i, "success", None, {"size": "1024x1024"}, "提示词", "")
            for i in range(25)
        ]
        query.return_value.order_by.return_value.values_list.return_value.iterator.return_value = iter(records)
        with export_user_consumption(start_date=date(2026, 10, 1), end_date=date(2026, 10, 30)) as output:
            workbook = load_workbook(output)
        self.assertEqual(workbook.sheetnames, ["消耗汇总", "消耗明细", "模型汇总"])
        summary, details = workbook.worksheets[:2]
        self.assertEqual(summary["B7"].value, sum(range(25)))
        self.assertEqual(summary["B8"].value, 25)
        self.assertEqual(summary["B9"].value, 1)
        self.assertEqual(summary["D13"].value, 25)
        self.assertEqual(summary["E13"].value, sum(range(25)))
        self.assertEqual(details.max_row, 26)
        self.assertEqual(details["A2"].value, "2026-10-30 23:59:59")
        self.assertEqual(details["B2"].value, "123456789012345678")
        self.assertEqual(details["C2"].data_type, "s")
        self.assertEqual(details["F2"].value, "=1+1")
        self.assertEqual(details["F2"].data_type, "s")
        self.assertEqual(details["I26"].value, 24)
        self.assertEqual(details.freeze_panes, "A2")
        query.assert_called_once_with(None, start_date=date(2026, 10, 1), end_date=date(2026, 10, 30))
        workbook.close()

    @patch(f"{EXPORT}.UserManageService.consumption_tasks")
    def test_empty_user_export_still_contains_scope_and_headers(self, query):
        query.return_value.order_by.return_value.values_list.return_value.iterator.return_value = iter([])
        with export_user_consumption(user_id=7, start_date=date(2026, 10, 1), end_date=date(2026, 10, 30)) as output:
            workbook = load_workbook(output)
        self.assertEqual(workbook["消耗汇总"]["B2"].value, "指定用户 #7")
        self.assertEqual(workbook["消耗汇总"]["B7"].value, 0)
        self.assertEqual(workbook["消耗明细"].max_row, 1)
        query.assert_called_once_with(7, start_date=date(2026, 10, 1), end_date=date(2026, 10, 30))
        workbook.close()

    @patch(f"{EXPORT}.DETAIL_ROWS_PER_SHEET", 2)
    @patch(f"{EXPORT}.UserManageService.consumption_tasks")
    def test_sheet_rollover_keeps_every_record_and_user_subtotal(self, query):
        records = [(None, user_id, f"user{user_id}", "", str(index), "", "text_to_image", "", 10, "success", None, {}, "", "")
                   for index, user_id in enumerate([7, 8, 7])]
        query.return_value.order_by.return_value.values_list.return_value.iterator.return_value = iter(records)
        with export_user_consumption(start_date=date(2026, 10, 1), end_date=date(2026, 10, 30)) as output:
            workbook = load_workbook(output)
        self.assertEqual(workbook.sheetnames, ["消耗汇总", "消耗明细", "消耗明细2", "模型汇总"])
        self.assertEqual(workbook["消耗汇总"]["E13"].value, 20)
        self.assertEqual(workbook["消耗汇总"]["E14"].value, 10)
        self.assertEqual(workbook["消耗明细2"]["E2"].value, "2")
        self.assertEqual(workbook["消耗汇总"]["B7"].value, 30)
        workbook.close()

    @patch(f"{EXPORT}.UserManageService.consumption_tasks")
    def test_usage_export_counts_all_calls_but_only_successful_cost_and_keeps_long_params(self, query):
        import json
        long_value = '参数' * 20000
        records = [(None, 7, '=unsafe', '', f'GT-{index}', '', 'text_to_image', '模型A', 80,
                    status, None, {'note': long_value} if index == 0 else {'seed': 42}, '=1+1', '')
                   for index, status in enumerate(['success', 'failed', 'processing'])]
        query.return_value.order_by.return_value.values_list.return_value.iterator.return_value = iter(records)
        with export_user_consumption(user_id=7, start_date=date(2026, 11, 16), end_date=date(2026, 11, 16), mode='usage') as output:
            workbook = load_workbook(output)
        self.assertEqual(workbook['消耗汇总']['B7'].value, 80)
        self.assertEqual(workbook['消耗汇总']['B8'].value, 3)
        self.assertEqual(workbook['调用明细']['I3'].value, 0)
        self.assertEqual(workbook['调用明细']['I4'].value, 0)
        self.assertEqual(workbook['模型汇总']['C2'].value, 3)
        self.assertEqual(workbook['模型汇总']['D2'].value, 1)
        self.assertEqual(workbook['调用明细']['M2'].data_type, 's')
        restored = ''.join(row[3] for row in list(workbook['长文本参数'].values)[1:])
        self.assertEqual(json.loads(restored), {'note': long_value})
        query.assert_called_once_with(7, start_date=date(2026, 11, 16), end_date=date(2026, 11, 16), mode='usage')
        workbook.close()
