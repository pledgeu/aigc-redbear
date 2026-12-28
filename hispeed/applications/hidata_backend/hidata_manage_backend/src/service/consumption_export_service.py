import json
from datetime import date
from tempfile import SpooledTemporaryFile
from typing import BinaryIO

from django.utils import timezone
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from applications.hidata_backend.hidata_manage_backend.src.service.common_service import AdminCommonService
from applications.hidata_backend.hidata_manage_backend.src.service.user_service import UserManageService


# Reserve one row for column headers in each Excel detail worksheet.
DETAIL_ROWS_PER_SHEET = 1_048_575
DETAIL_HEADERS = ["完成时间（北京时间）", "用户ID", "账号", "昵称", "任务编号", "任务标题", "任务类型", "模型", "消耗积分", "状态", "提交时间（北京时间）", "模型参数（JSON）", "提示词", "负向提示词"]
USER_HEADERS = ["用户ID", "账号", "昵称", "成功任务数", "消耗积分"]
TASK_LABELS = {
    "text_to_image": "文生图", "image_to_image": "图生图", "text_to_video": "文生视频",
    "image_to_video": "图生视频", "video_to_video": "视频生成", "text_to_audio": "音频生成",
    "text_to_speech": "语音合成", "text_to_text": "文本生成", "image_edit": "图片编辑",
}


def _append(sheet, values, *, header=False):
    cells = []
    for value in values:
        if isinstance(value, str):
            value = ILLEGAL_CHARACTERS_RE.sub("", value)
        cell = WriteOnlyCell(sheet, value=value)
        if isinstance(value, str):
            # Accounts, titles and task numbers are literal text, including
            # values starting with '='. Never interpret user content as formulas.
            cell.data_type = "s"
        if header:
            cell.font = Font(name="Calibri", bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="203864")
        elif isinstance(value, int):
            cell.number_format = "#,##0"
        cell.alignment = Alignment(vertical="top", wrap_text=True)
        cells.append(cell)
    sheet.append(cells)


def _sheet(workbook, name, widths, freeze_panes):
    sheet = workbook.create_sheet(name)
    sheet.freeze_panes = freeze_panes
    sheet.sheet_view.showGridLines = False
    for index, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    return sheet


def export_user_consumption(
    *, start_date: date, end_date: date, user_id: int | None = None, mode: str = "consumption",
) -> BinaryIO:
    options = {"mode": mode} if mode != "consumption" else {}
    tasks = UserManageService.consumption_tasks(user_id, start_date=start_date, end_date=end_date, **options)
    usage = mode == "usage"
    detail_name = "调用明细" if usage else "消耗明细"
    widths = [24, 22, 26, 24, 38, 42, 24, 28, 16, 16, 24, 60, 60, 60]
    workbook = Workbook(write_only=True)
    summary = _sheet(workbook, "消耗汇总", [24, 32, 28, 20, 20], "A13")
    summary.row_dimensions[1].height = 25
    summary.row_dimensions[5].height = 30
    summary.row_dimensions[10].height = 75
    details = _sheet(workbook, detail_name, widths, "A2")
    long_text = None
    by_model = {}
    _append(details, DETAIL_HEADERS, header=True)
    by_user = {}
    total_points = 0
    total_tasks = 0
    detail_row_count = 0
    detail_sheet_number = 1
    rows = tasks.order_by("-submitted_at" if usage else "-finished_at", "-id").values_list(
        "finished_at", "user_id", "user__account", "user__username", "task_id",
        "title", "task_type", "model__name", "cost_point",
        "status", "submitted_at", "params", "prompt", "negative_prompt",
    ).iterator(chunk_size=2000)

    # Build totals from the exact records written to the details, so concurrent
    # settlements cannot make the exported summary disagree with the workbook.
    for finished_at, owner_id, account, username, task_no, title, task_type, model, cost, status, submitted_at, params, prompt, negative_prompt in rows:
        if detail_row_count == DETAIL_ROWS_PER_SHEET:
            details.auto_filter.ref = f"A1:N{detail_row_count + 1}"
            detail_sheet_number += 1
            details = _sheet(workbook, f"{detail_name}{detail_sheet_number}", widths, "A2")
            _append(details, DETAIL_HEADERS, header=True)
            detail_row_count = 0
        points = int(cost or 0) if status == "success" else 0
        texts = [json.dumps(params or {}, ensure_ascii=False, sort_keys=True), prompt or "", negative_prompt or ""]
        for index, value in enumerate(texts):
            if len(value) > 30000:
                if long_text is None:
                    long_text = _sheet(workbook, "长文本参数", [38, 24, 12, 100], "A2")
                    _append(long_text, ["任务编号", "字段", "分段", "内容（按分段顺序拼接）"], header=True)
                for offset in range(0, len(value), 30000):
                    _append(long_text, [task_no, DETAIL_HEADERS[index + 11], offset // 30000 + 1, value[offset:offset + 30000]])
                texts[index] = "完整内容见「长文本参数」工作表，任务编号：" + task_no
        model_summary = by_model.setdefault((model or "未记录模型", task_type), [model or "未记录模型", TASK_LABELS.get(task_type, task_type), 0, 0, 0])
        model_summary[2] += 1
        model_summary[3] += int(status == "success")
        model_summary[4] += points
        _append(details, [
            AdminCommonService.format_time(finished_at), str(owner_id), account or "", username or "",
            task_no, title or "", TASK_LABELS.get(task_type, task_type), model or "", points,
            {"success": "成功", "failed": "失败", "pending": "排队中", "processing": "进行中", "cancelled": "已取消"}.get(status, status),
            AdminCommonService.format_time(submitted_at), *texts,
        ])
        user_summary = by_user.setdefault(owner_id, [str(owner_id), account or "", username or "", 0, 0])
        user_summary[3] += 1
        user_summary[4] += points
        total_points += points
        total_tasks += 1
        detail_row_count += 1
    details.auto_filter.ref = f"A1:N{detail_row_count + 1}"

    _append(summary, ["HiSpeed 积分消耗汇总", "", "", "", ""], header=True)
    for row in [
        ["统计对象", "全部用户" if user_id is None else f"指定用户 #{user_id}"],
        ["开始日期", start_date.isoformat()],
        ["结束日期", end_date.isoformat()],
        ["时区", "北京时间（含起止日期全天）"],
        ["导出时间", AdminCommonService.format_time(timezone.now())],
        ["消耗积分合计", total_points],
        ["调用次数" if usage else "成功任务数", total_tasks],
        ["涉及用户数", len(by_user)],
        ["统计口径", "按提交时间统计全部任务，每个任务计一次调用（不含供应商重试）；仅成功任务计入实际结算积分，不含工作流快照。" if usage else "按任务完成时间统计成功任务的实际结算积分，不含冻结、失败退款、管理员扣减及工作流快照。"],
        [],
    ]:
        _append(summary, row)
    _append(summary, [*USER_HEADERS[:3], "调用次数" if usage else "成功任务数", USER_HEADERS[4]], header=True)
    for user_summary in sorted(by_user.values(), key=lambda row: (-row[4], row[0])):
        _append(summary, user_summary)
    summary.auto_filter.ref = f"A12:E{12 + len(by_user)}"

    models = _sheet(workbook, "模型汇总", [32, 24, 18, 18, 20], "A2")
    _append(models, ["模型", "任务类型", "调用次数", "成功次数", "消耗积分"], header=True)
    for row in sorted(by_model.values(), key=lambda row: (-row[4], row[0])):
        _append(models, row)

    output = SpooledTemporaryFile(max_size=8 * 1024 * 1024, mode="w+b")
    try:
        workbook.save(output)
        output.seek(0)
        return output
    except BaseException:
        output.close()
        raise
    finally:
        workbook.close()
