from __future__ import annotations

import time
from typing import Any

import httpx

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_availability import raise_received_response_error


class WsClient:
    """WaveSpeed REST client with documented asynchronous polling."""

    TERMINAL_FAILURE_STATUSES = {"failed", "cancelled", "canceled", "timeout", "deleted"}

    def __init__(self) -> None:
        self.api_key = (settings.WAVESPEED_API_KEY or "").strip()
        self.endpoint = (settings.WAVESPEED_ENDPOINT or "").strip().rstrip("/")

    def get_wavespeed_client(self) -> WsClient:
        return self

    def request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        if not self.endpoint:
            raise RuntimeError("WAVESPEED_ENDPOINT is not configured")
        if not self.api_key:
            raise RuntimeError("WAVESPEED_API_KEY is not configured")

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        headers.update(kwargs.pop("headers", {}))

        try:
            response = httpx.request(
                method.strip().upper(),
                self._build_url(path),
                headers=headers,
                timeout=kwargs.pop("timeout", httpx.Timeout(60.0, connect=15.0)),
                **kwargs,
            )
        except httpx.TimeoutException as exc:
            raise BusinessException("等待WaveSpeed响应超时", 504) from exc
        except httpx.HTTPError as exc:
            raise BusinessException("无法连接WaveSpeed服务", 502) from exc

        try:
            payload = response.json()
        except ValueError as exc:
            raise BusinessException("WaveSpeed返回了无效响应", 502) from exc
        if not isinstance(payload, dict):
            raise BusinessException("WaveSpeed返回了无效响应", 502)
        if response.status_code >= 400 or payload.get("code") not in {None, 200}:
            raise_received_response_error(self._raise_response_error, response, payload)
        return payload

    def upload(self, file, *, timeout=30):
        if not self.api_key or not self.endpoint:
            raise RuntimeError("WaveSpeed upload is not configured")
        try:
            response = httpx.post(self._build_url("api/v3/media/upload/binary"),
                headers={"Authorization": f"Bearer {self.api_key}"},
                files={"file": (getattr(file, "name", "upload.png"), file)}, timeout=timeout)
            response.raise_for_status()
            payload = response.json()
            url = payload.get("data", {}).get("download_url")
            if payload.get("code") != 200 or not isinstance(url, str) or not url.startswith("https://"):
                raise ValueError("Invalid upload response")
            return url
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            raise BusinessException("WaveSpeed参考素材上传失败", 502) from exc

    def run(
        self,
        model_id: str,
        params: dict[str, Any],
        *,
        timeout: float = 600.0,
        poll_interval: float = 2.0,
        **_: Any,
    ) -> dict[str, Any]:
        model_id = model_id.strip().strip("/")
        if not model_id:
            raise RuntimeError("WaveSpeed model ID is empty")

        submitted = self.request("POST", model_id, json=params)
        task = self._unwrap_data(submitted)
        if str(task.get("status") or "").strip().lower() == "completed":
            return submitted

        provider_task_id = str(task.get("id") or "").strip()
        if not provider_task_id:
            raise BusinessException("WaveSpeed未返回任务ID", 502)
        urls = task.get("urls")
        urls = urls if isinstance(urls, dict) else {}
        result_path = str(urls.get("get") or "").strip()
        if not result_path:
            result_path = f"predictions/{provider_task_id}/result"

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            result = self.request("GET", result_path)
            prediction = self._unwrap_data(result)
            status = str(prediction.get("status") or "").strip().lower()
            if status == "completed":
                return result
            if status in self.TERMINAL_FAILURE_STATUSES:
                message = str(prediction.get("error") or "").strip()
                raise BusinessException(
                    f"WaveSpeed生成失败：{message}" if message else "WaveSpeed生成失败",
                    422,
                )
            if status not in {"created", "processing", "queued", "pending"}:
                raise BusinessException(f"WaveSpeed返回了未知任务状态：{status}", 502)
            time.sleep(poll_interval)
        raise BusinessException("等待WaveSpeed生成超时", 504)

    def _build_url(self, path: str) -> str:
        path = path.strip()
        if path.lower().startswith(("http://", "https://")):
            return path
        normalized_path = path.lstrip("/")
        if self.endpoint.lower().endswith(
            "/api/v3"
        ) and normalized_path.lower().startswith("api/v3/"):
            normalized_path = normalized_path[len("api/v3/") :]
        return f"{self.endpoint}/{normalized_path}"

    @staticmethod
    def _unwrap_data(payload: dict[str, Any]) -> dict[str, Any]:
        data = payload.get("data")
        return data if isinstance(data, dict) else payload

    @staticmethod
    def _raise_response_error(status_code: int, payload: dict[str, Any]) -> None:
        payload_code = payload.get("code")
        if status_code < 400 and isinstance(payload_code, int):
            status_code = payload_code
        message = str(payload.get("message") or payload.get("error") or "").strip()
        lowered = message.lower()
        if status_code == 402 or any(term in lowered for term in (
            "insufficient balance", "insufficient credit", "insufficient funds",
            "not enough balance", "余额不足",
        )):
            raise BusinessException("WaveSpeed供应商账户余额不足", 402)
        if status_code == 429 or any(term in lowered for term in (
            "concurrency limit", "concurrent limit", "too many requests", "并发超限",
        )):
            raise BusinessException("WaveSpeed并发或速率限制已触发", 429)
        if status_code in {400, 422}:
            raise BusinessException(
                f"WaveSpeed拒绝了生成参数：{message}"
                if message
                else "WaveSpeed拒绝了生成参数",
                400,
            )
        if status_code in {401, 403}:
            raise BusinessException("WaveSpeed鉴权失败，请检查API Key", status_code)
        if status_code >= 500:
            raise BusinessException("WaveSpeed服务暂时不可用", 503, submission_rejected=True)
        raise BusinessException(
            f"WaveSpeed请求失败：{message}" if message else "WaveSpeed请求失败",
            502,
            submission_rejected=True,
        )


ws_client = WsClient()
