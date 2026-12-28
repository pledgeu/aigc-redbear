from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from threading import Lock
from typing import Any
from uuid import uuid4

from applications.hidata_backend.hidata_canvas_backend.src.client.aiend_client import (
    aiend_client,
)
from applications.hidata_backend.hidata_canvas_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_canvas_backend.src.utils.exception import (
    BusinessException,
)


class CanvasAiExecutionService:
    """Execute Canvas-owned AI work directly through AIEND.

    The service returns the task-shaped contract already consumed by the Canvas
    domain service. This keeps provider payloads inside AIEND and makes the
    execution boundary replaceable without leaking it into controllers.
    """

    TASK_PREFIX = "canvas-ai-"
    TASK_TTL = timedelta(hours=2)
    _lock = Lock()
    _tasks: dict[str, dict[str, Any]] = {}
    _idempotency: dict[str, tuple[str, str]] = {}

    @staticmethod
    def supports(payload: dict[str, Any]) -> bool:
        return (
            settings.CANVAS_AIEND_DIRECT_TEXT_ENABLED
            and payload.get("task_type") == "text_to_text"
            and not payload.get("input_files")
        )

    @staticmethod
    def owns(task_id: str) -> bool:
        return task_id.startswith(CanvasAiExecutionService.TASK_PREFIX)

    @staticmethod
    def _fingerprint(payload: dict[str, Any]) -> str:
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")
        return sha256(encoded).hexdigest()

    @classmethod
    def _purge_expired(cls, now: datetime) -> None:
        expired = [
            task_id
            for task_id, task in cls._tasks.items()
            if isinstance(task.get("expires_at"), datetime)
            and task["expires_at"] <= now
        ]
        for task_id in expired:
            cls._tasks.pop(task_id, None)
        if expired:
            expired_ids = set(expired)
            cls._idempotency = {
                key: value
                for key, value in cls._idempotency.items()
                if value[0] not in expired_ids
            }

    @staticmethod
    def _aiend_payload(payload: dict[str, Any]) -> dict[str, Any]:
        params = (
            payload.get("params") if isinstance(payload.get("params"), dict) else {}
        )
        request: dict[str, Any] = {
            "model": str(payload.get("model_code") or "").strip(),
            "prompt": str(payload.get("prompt") or "").strip(),
            "stream": False,
        }
        optional_keys = (
            "system_prompt",
            "prompt_key",
            "max_tokens",
            "max_completion_tokens",
            "temperature",
            "top_p",
            "thinking",
            "reasoning_effort",
            "response_format",
            "provider_options",
        )
        for key in optional_keys:
            if params.get(key) is not None:
                request[key] = deepcopy(params[key])
        if not request["model"] or not request["prompt"]:
            raise BusinessException("Canvas 文字节点缺少模型或提示词", status_code=422)
        return request

    @staticmethod
    def _execute_aiend(task_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        if settings.INTEGRATION_MOCK_ENABLED:
            result = aiend_client.mock_generate(task_id, str(payload["prompt"]))
            return {
                "content": str(result.get("output_text") or ""),
                "model": str(result.get("model") or "mock-text-v1"),
                "provider": str(result.get("provider") or "mock"),
                "mode": "mock",
                "provider_request_id": result.get("request_id"),
                "usage": None,
            }

        result = aiend_client.generate("text", payload)
        return {
            "content": str(result.get("content") or ""),
            "model": str(result.get("model") or payload["model"]),
            "provider": str(result.get("provider_name") or "unknown"),
            "mode": "production",
            "provider_request_id": result.get("provider_request_id"),
            "usage": result.get("usage"),
        }

    @classmethod
    def submit(
        cls,
        *,
        payload: dict[str, Any],
        idempotency_key: str,
    ) -> dict[str, Any]:
        if not cls.supports(payload):
            raise BusinessException(
                "该 Canvas 节点尚未启用 AIEND 直连执行", status_code=422
            )

        fingerprint = cls._fingerprint(payload)
        now = datetime.now(UTC)
        with cls._lock:
            cls._purge_expired(now)
            existing = cls._idempotency.get(idempotency_key)
            if existing:
                task_id, existing_fingerprint = existing
                if existing_fingerprint != fingerprint:
                    raise BusinessException(
                        "幂等键已用于不同的 Canvas 请求", status_code=409
                    )
                task = cls._tasks.get(task_id)
                if task is not None:
                    return deepcopy(task)

        task_id = f"{cls.TASK_PREFIX}{uuid4().hex}"
        aiend_payload = cls._aiend_payload(payload)
        result = cls._execute_aiend(task_id, aiend_payload)
        if not result["content"]:
            raise BusinessException("AIEND 未返回文字结果", status_code=502)

        finished_at = datetime.now(UTC)
        task = {
            "id": None,
            "task_id": task_id,
            "status": "success",
            "progress": 100,
            "params": deepcopy(payload.get("params") or {}),
            "outputs": [
                {
                    "content": result["content"],
                    "metadata": {
                        "execution_owner": "hidata_aiend",
                        "execution_mode": result["mode"],
                        "model": result["model"],
                        "provider": result["provider"],
                        "provider_request_id": result["provider_request_id"],
                        "usage": result["usage"],
                    },
                }
            ],
            "quoted_point": 0,
            "cost_point": 0,
            "submitted_at": now,
            "started_at": now,
            "finished_at": finished_at,
            "expires_at": finished_at + cls.TASK_TTL,
        }
        with cls._lock:
            cls._tasks[task_id] = deepcopy(task)
            cls._idempotency[idempotency_key] = (task_id, fingerprint)
        return deepcopy(task)

    @classmethod
    def get_task(cls, task_id: str) -> dict[str, Any]:
        now = datetime.now(UTC)
        with cls._lock:
            cls._purge_expired(now)
            task = cls._tasks.get(task_id)
            if task is None:
                raise BusinessException(
                    "Canvas AIEND 任务不存在或已过期", status_code=404
                )
            return deepcopy(task)


canvas_ai_execution_service = CanvasAiExecutionService()
