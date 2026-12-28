"""Consumption is based on the recorded settlement, including reconciled chats."""

from django.db.models import Q


CHAT_BILLED = "CHAT_INTERRUPTED_BILLED"
CHAT_REFUNDED = "CHAT_INTERRUPTED_REFUNDED"


def charged_tasks_filter() -> Q:
    """Keep this reporting scope in sync with displayed_cost_point."""
    return Q(status="success") | Q(
        status="failed", error_code=CHAT_BILLED, cost_point__gt=0
    )


def displayed_cost_point(task) -> int:
    if task.status == "success":
        return task.cost_point
    if (
        task.status == "failed"
        and getattr(task, "error_code", None) == CHAT_BILLED
        and task.cost_point > 0
    ):
        return task.cost_point
    return 0
