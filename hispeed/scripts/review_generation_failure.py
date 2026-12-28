"""Read one generation failure by internal primary key without releasing or replaying it."""
import argparse
import json


def read_review(task_pk: int) -> dict:
    from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask

    production = hasattr(GenerateTask, "provider_result_snapshot")
    fields = ("execution_stage", "provider_result_snapshot", "next_retry_at") if production else ("result_summary",)
    row = GenerateTask.objects.filter(pk=task_pk).values("id", "status", "provider_task_id", *fields).first()
    if not row:
        raise LookupError("未找到任务")
    if production:
        snapshot = row["provider_result_snapshot"] or {}
        job = snapshot.get("_provider_route") or {}
        stage = row["execution_stage"]
        retry = row["next_retry_at"] is not None
    else:
        job = (row["result_summary"] or {}).get("_provider_job") or {}
        stage = job.get("phase")
        retry = bool(job.get("next_poll_at"))
    failures = job.get("delivery_failures", 0)
    manual = bool(job.get("reconciliation_manual_required")) or stage == "reconciliation_required"
    if row["status"] in ("failed", "cancelled"):
        action = "核对失败回执与退款流水，禁止自动重放"
    elif row["status"] == "success":
        action = "核对已交付文件和结算流水，避免重复收费"
    elif manual and failures:
        action = "核对结果快照、转存记录、文件归属和冻结流水，禁止再次提交推理"
    elif manual:
        action = "核对受理编号、供应商账单与冻结流水，确认前保持冻结"
    else:
        action = "等待当前执行或恢复调度，勿手工重放"
    # Operator output must never include raw provider data, URLs, customer IDs,
    # request text, keys, upstream identifiers or exception details.
    return {
        "task_pk": row["id"], "status": row["status"],
        "manual_review": manual, "retry_scheduled": bool(retry and not manual),
        "has_provider_id": bool(row["provider_task_id"] or job.get("provider_task_id")),
        "delivery_failures": failures if type(failures) is int and failures >= 0 else None,
        "action": action,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task_pk", type=int, help="生成任务内部主键")
    args = parser.parse_args()
    if args.task_pk <= 0:
        parser.error("任务主键必须为正整数")
    from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

    setup_django()
    try:
        review = read_review(args.task_pk)
    except LookupError as exc:
        parser.error(str(exc))
    print(json.dumps(review, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
