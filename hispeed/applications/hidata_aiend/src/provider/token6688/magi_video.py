"""Durable MAGI jobs; https://wxs.token6688.com/zh-CN/api-docs/models/magi-2."""
import time
from urllib.parse import quote

from pydantic import ValidationError

from applications.hidata_aiend.src.config.env import get_env
from applications.hidata_aiend.src.schema.provider_schema import ProviderJobResponse
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateResponse
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_terminal import provider_failure_fields, terminal_provider_error
from applications.hidata_backend.shared.providers import token6688 as api


class MagiVideo:
    label = "MAGI"

    @staticmethod
    def build_params(request, context):
        try:
            body = api.build_body(context.model_code, request.model_dump())
            body["model"] = context.model_id
            return body
        except api.Token6688Error as exc:
            raise BusinessException(str(exc), exc.status) from exc

    @staticmethod
    def _request(method, path, **kwargs):
        try:
            return api.request(method, path, **kwargs)
        except api.Token6688Error as exc:
            raise BusinessException(str(exc), exc.status, submission_rejected=method == "POST" and not exc.uncertain, provider_error={
                "provider_code": "token6688", "submission_uncertain": exc.uncertain,
                "phase": "provider_submit" if method == "POST" else "provider_poll",
            }) from exc

    def submit_job(self, request, context):
        body = self.build_params(request, context)
        task = self._request("POST", "/v1/media/generate", json=body)
        task_id = task.get("task_id")
        if isinstance(task_id, bool) or not isinstance(task_id, str) or not task_id.strip():
            raise BusinessException(f"{self.label} 提交结果不确定：未返回任务 ID，请核查供应商记录", 424,
                                    provider_error={"provider_code": context.provider_code, "submission_uncertain": True})
        # Checkpoint acceptance before interpreting status or output.
        return ProviderJobResponse(state="submitted", provider_task_id=task_id, poll_after_seconds=5,
                                   provider_state={"requested_duration": body["params"]["duration"]})

    def _receipt_usage(self, task, context):
        receipt = task.get("usage") if isinstance(task.get("usage"), dict) else {}
        billing = task.get("billing") if isinstance(task.get("billing"), dict) else {}
        if receipt.get("cost_rmb") is not None:
            return {"provider_cost_cny": str(api.amount(receipt["cost_rmb"]))}
        raw = task.get("actual_cost_micro_usd", billing.get("actual_cost_micro_usd"))
        return {"provider_cost_usd": str(api.amount(raw) / 1000000)}

    def poll_job(self, provider_task_id, provider_state, context):
        task = self._request("GET", f"/v1/tasks/{quote(provider_task_id, safe='')}")
        if str(task.get("id") or task.get("task_id") or "") != provider_task_id:
            raise BusinessException(f"{self.label} 返回的任务 ID 不匹配", 502)
        status = str(task.get("status") or "").lower()
        if task.get("is_final") is not True:
            # needs_review and future nonterminal states must remain pollable.
            return ProviderJobResponse(state="processing", provider_task_id=provider_task_id, poll_after_seconds=5,
                                       provider_state={**provider_state, "provider_status": status})
        if status != "completed" or task.get("error"):
            code, message, request_id = provider_failure_fields(task)
            raise BusinessException(f"{self.label} 视频生成失败：{message or status}", 422, provider_error=terminal_provider_error(
                provider_task_id=provider_task_id, provider_status=status, provider_error_code=code,
                provider_error_message=message, provider_request_id=request_id))
        usage = {"requested_video_duration": provider_state["requested_duration"], "output_count": 1}
        try:
            usage.update(self._receipt_usage(task, context))
        except api.Token6688Error as exc:
            # Receipt can lag delivery. Keep polling the accepted job; never
            # substitute zero, quote cost, or the task's wall-clock duration.
            raise BusinessException(f"{self.label} 成片已完成，计费回执尚未就绪，请稍后查询", 502) from exc
        try:
            result = VideoGenerateResponse(provider_name=context.provider_code, model=context.model_id,
                provider_task_id=provider_task_id, videos=[{"url": task.get("output_url") or task.get("result_url")}],
                usage=usage, provider_metadata={"model_code": context.model_code, "task_status": status})
        except (ValidationError, ValueError, TypeError) as exc:
            raise BusinessException(f"{self.label} 已完成但成片地址尚未就绪", 502) from exc
        return ProviderJobResponse(state="completed", provider_task_id=provider_task_id, result=result.model_dump(mode="json"))

    def generate(self, request, context):
        job = self.submit_job(request, context)
        deadline = time.monotonic() + float(get_env("TOKEN6688_POLL_TIMEOUT_SECONDS") or "7200")
        while job.state != "completed":
            if time.monotonic() >= deadline:
                raise BusinessException(f"{self.label} 等待超时，请查询已受理任务", 504)
            time.sleep(job.poll_after_seconds or 5)
            job = self.poll_job(job.provider_task_id, job.provider_state, context)
        return VideoGenerateResponse.model_validate(job.result)


magi_video = MagiVideo()
