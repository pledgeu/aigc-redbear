from __future__ import annotations

import time
from typing import Any

from applications.hidata_aiend.src.provider.alibailian.albl_client import (
    albl_client,
)
from applications.hidata_aiend.src.utils.exception import BusinessException


class AlblTaskClient:
    """百炼原生HTTP异步任务创建与轮询。"""

    SUCCEEDED_STATUS = "SUCCEEDED"
    PROCESSING_STATUSES = {"PENDING", "RUNNING", "QUEUED", "PROCESSING"}
    FAILED_STATUSES = {"FAILED", "CANCELED", "CANCELLED", "UNKNOWN"}

    def run(
        self,
        submit_path: str,
        payload: dict[str, Any],
        *,
        timeout: float = 1800.0,
        poll_interval: float = 5.0,
    ) -> tuple[dict[str, Any], str]:
        submitted = albl_client.request(
            "POST",
            submit_path,
            headers={"X-DashScope-Async": "enable"},
            json=payload,
        )
        provider_task_id = self._provider_task_id(submitted)
        if not provider_task_id:
            raise BusinessException("阿里百炼未返回异步任务ID", 502)

        status = self._task_status(submitted)
        if status == self.SUCCEEDED_STATUS:
            return submitted, provider_task_id
        self._raise_if_failed(submitted, status)

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            result = albl_client.request("GET", f"/tasks/{provider_task_id}")
            status = self._task_status(result)
            if status == self.SUCCEEDED_STATUS:
                return result, provider_task_id
            self._raise_if_failed(result, status)
            if status not in self.PROCESSING_STATUSES:
                raise BusinessException(
                    f"阿里百炼返回了未知任务状态：{status or 'EMPTY'}",
                    502,
                )
            time.sleep(poll_interval)
        raise BusinessException("等待阿里百炼生成任务超时", 504)

    @staticmethod
    def output(payload: dict[str, Any]) -> dict[str, Any]:
        output = payload.get("output")
        return output if isinstance(output, dict) else {}

    @classmethod
    def _provider_task_id(cls, payload: dict[str, Any]) -> str:
        return str(cls.output(payload).get("task_id") or "").strip()

    @classmethod
    def _task_status(cls, payload: dict[str, Any]) -> str:
        return str(cls.output(payload).get("task_status") or "").strip().upper()

    @classmethod
    def _raise_if_failed(cls, payload: dict[str, Any], status: str) -> None:
        if status not in cls.FAILED_STATUSES:
            return
        output = cls.output(payload)
        message = str(output.get("message") or payload.get("message") or "").strip()
        raise BusinessException(
            f"阿里百炼生成失败：{message}"
            if message
            else f"阿里百炼生成失败，任务状态：{status}",
            422,
        )


albl_task_client = AlblTaskClient()
