"""Durable Suno jobs with full track delivery and receipt-based supplier costs."""
import time
from uuid import uuid4
from urllib.parse import quote

from pydantic import ValidationError

from applications.hidata_aiend.src.schema.audio_schema import AudioGenerateResponse
from applications.hidata_aiend.src.schema.provider_schema import ProviderJobResponse
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_terminal import provider_failure_fields, terminal_provider_error
from applications.hidata_backend.shared.providers import token6688_audio as api
from applications.hidata_backend.shared.providers.token6688 import Token6688Error, amount


def audio_outputs(task):
    result = task.get("result") if isinstance(task.get("result"), dict) else {}
    entries = result.get("audios") or task.get("audios") or task.get("data")
    if not isinstance(entries, list) or not entries:
        entries = [{"url": task.get("output_url") or task.get("result_url")}]
    outputs, seen = [], set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Invalid audio entry")
        if entry.get("type") not in {None, "audio"}:
            continue
        url = entry.get("url") or entry.get("audio_url")
        if not isinstance(url, str) or not url.strip():
            raise ValueError("Missing audio URL")
        if url in seen:
            continue
        seen.add(url)
        outputs.append({"url": url, "format": "mp3", **{
            key: entry[key] for key in ("title", "duration", "source_id", "lyrics") if key in entry}})
    if not outputs:
        raise ValueError("No audio outputs")
    return outputs


class SunoAudio:
    @staticmethod
    def _request(method, path, **kwargs):
        try:
            return api.call(method, path, **kwargs)
        except Token6688Error as exc:
            raise BusinessException(str(exc), exc.status,
                submission_rejected=method == "POST" and not exc.uncertain,
                provider_error={"provider_code": api.PROVIDER, "submission_uncertain": exc.uncertain}) from exc

    def submit_job(self, request, context):
        try:
            if context.model_id not in {api.UPSTREAM_MODEL, "music"}:
                raise Token6688Error("Suno 模型配置与已验证渠道不一致", 503)
            params = api.build_params(request.model_dump())
            reserve = api.estimate(params)
            # The supplier's display conversion can differ from the estimate's
            # nominal RMB conversion. Save the account conversion with the job.
            balance = api.call("GET", "/v1/skills/balance")
            per_usd = amount((balance.get("credits") or {}).get("per_usd"))
            if per_usd <= 0:
                raise Token6688Error("Suno 账户计费换算率无效", 503)
        except Token6688Error as exc:
            raise BusinessException(str(exc), exc.status, submission_rejected=True) from exc
        body = {"model_id": api.UPSTREAM_MODEL, "modality": "audio", "operation": "generate",
                "params": params, "lane_id": api.LANE,
                "client_request_id": request.client_request_id or "hidata-suno-" + uuid4().hex}
        task = self._request("POST", "/api/v1/model-runtime/invoke", json=body)
        task_id = task.get("task_id")
        if not isinstance(task_id, str) or not task_id.strip():
            raise BusinessException("Suno 提交结果待核实：缺少任务 ID，请勿重复生成", 424,
                provider_error={"provider_code": api.PROVIDER, "submission_uncertain": True})
        return ProviderJobResponse(state="submitted", provider_task_id=task_id, poll_after_seconds=5,
            provider_state={"supplier_per_usd": str(per_usd), "reserved_cost_cny": str(reserve),
                            "lane": api.LANE, "client_request_id": body["client_request_id"]})

    def poll_job(self, provider_task_id, provider_state, context):
        task = self._request("GET", "/v1/tasks/" + quote(provider_task_id, safe=""))
        if str(task.get("id") or task.get("task_id") or "") != provider_task_id:
            raise BusinessException("Suno 返回的任务 ID 不匹配", 502)
        if task.get("is_final") is not True:
            delay = min(60, max(5, float(provider_state.get("poll_delay", 5)) * 1.5))
            return ProviderJobResponse(state="processing", provider_task_id=provider_task_id,
                poll_after_seconds=int(delay), provider_state={**provider_state, "poll_delay": delay})
        if task.get("status") != "completed" or task.get("error"):
            code, message, request_id = provider_failure_fields(task)
            raise BusinessException("Suno 音乐生成失败：" + (message or str(task.get("status"))), 422,
                provider_error=terminal_provider_error(provider_task_id=provider_task_id,
                    provider_status=task.get("status"), provider_error_code=code,
                    provider_error_message=message, provider_request_id=request_id))
        if task.get("cdn_pending"):
            raise BusinessException("Suno 音频仍在转存，请稍后查询", 502)
        try:
            if task.get("channel_id") != provider_state.get("lane", api.LANE):
                raise ValueError("Unexpected billing lane")
            usage = task.get("usage") or {}
            billing = task.get("billing") or {}
            if billing.get("actual_cost_credits") is not None:
                usage = {**usage, "cost_rmb": billing["actual_cost_credits"]}
            cost = (amount(usage["cost_rmb"]) if usage.get("cost_rmb") is not None else
                    amount(task.get("actual_cost_micro_usd", billing.get("actual_cost_micro_usd")))
                    / 1000000 * amount(provider_state.get("supplier_per_usd")))
            outputs = audio_outputs(task)
            result = AudioGenerateResponse(provider_name=api.PROVIDER, model=api.UPSTREAM_MODEL,
                provider_task_id=provider_task_id, audios=outputs,
                usage={"provider_cost_cny": str(cost), "output_count": len(outputs), "generation_calls": 1},
                provider_metadata={"model_code": api.MODEL, "lane": api.LANE, "billing_unit": "generation_job"})
        except (Token6688Error, ValidationError, ValueError, TypeError) as exc:
            raise BusinessException("Suno 已完成，音频或计费回执尚未完整，请稍后查询", 502) from exc
        return ProviderJobResponse(state="completed", provider_task_id=provider_task_id,
                                   result=result.model_dump(mode="json"))

    def generate(self, request, context):
        job = self.submit_job(request, context)
        deadline = time.monotonic() + 7200
        while job.state != "completed":
            if time.monotonic() >= deadline:
                raise BusinessException("Suno 等待超时，请查询已受理任务", 504)
            time.sleep(job.poll_after_seconds or 5)
            job = self.poll_job(job.provider_task_id, job.provider_state, context)
        return AudioGenerateResponse.model_validate(job.result)


suno_audio = SunoAudio()
