"""Stable Seedance 2.5 publication. Pin the actual gateway to the accepted job."""
from decimal import Decimal, InvalidOperation
import time
import re
from urllib.parse import quote

import httpx

from .polling import poll_window
from ..osprey import seedance25 as osprey

from applications.hidata_backend.shared.providers import dreamkey
from applications.hidata_aiend.src.config.env import get_env
from applications.hidata_aiend.src.schema.provider_schema import ProviderJobResponse
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateResponse
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_availability import PRE_SEND_ERRORS, unavailable_before_send, video_request_timeout
from applications.hidata_aiend.src.utils.provider_terminal import provider_failure_fields, terminal_provider_error


class DreamKeyVideo:
    @staticmethod
    def build_params(request, context):
        if context.model_code != dreamkey.CODE:
            raise BusinessException("DreamKey 模型未配置", 400)
        try:
            options = dict(request.provider_options or {})
            options.pop("_draft_has_video", None)
            options.pop("_draft_channel", None)
            options.pop("_token_rates", None)
            return dreamkey.build_params(request.model_copy(update={"provider_options": options}), context)
        except ValueError as exc:
            raise BusinessException(str(exc), 400) from exc

    def _request(self, method, path, **kwargs):
        key = (get_env("DREAMKEY_API_KEY") or "").strip()
        endpoint = (get_env("DREAMKEY_ENDPOINT") or dreamkey.ENDPOINT).strip().rstrip("/")
        if not key:
            raise BusinessException("请配置 DREAMKEY_API_KEY", 422 if method == "POST" else 502)
        evidence: dict[str, object] = {"provider_code": "dreamkey", "phase": "provider_submit" if method == "POST" else "provider_poll"}
        try:
            response = httpx.request(method, endpoint + path, headers={"Authorization": "Bearer " + key},
                timeout=video_request_timeout(method, submit_read=60), follow_redirects=False, trust_env=False, **kwargs)
        except PRE_SEND_ERRORS as exc:
            raise unavailable_before_send(method, "dreamkey", exc) from exc
        except httpx.HTTPError as exc:
            evidence.update(transport_error_type=type(exc).__name__, submission_uncertain=method == "POST")
            raise BusinessException("DreamKey 提交结果不确定，未自动重复提交" if method == "POST" else "DreamKey 任务查询暂时失败",
                424 if method == "POST" else 502, provider_error=evidence) from exc
        evidence["upstream_http_status"] = response.status_code
        try:
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError("Expected object")
        except ValueError as exc:
            evidence["submission_uncertain"] = method == "POST"
            raise BusinessException("DreamKey 返回无效响应，请核查原任务", 424 if method == "POST" else 502, provider_error=evidence) from exc
        if isinstance(payload.get("data"), dict):
            payload = payload["data"]
        task_id = payload.get("task_id") or payload.get("id")
        evidence["submission_has_task_id"] = bool(task_id)
        # An accepted ID must be checkpointed even when the response is 5xx.
        if method == "POST" and task_id:
            return payload
        if response.status_code >= 300:
            evidence["submission_uncertain"] = method == "POST" and (response.status_code >= 500 or response.status_code == 408)
            code, message, _ = provider_failure_fields(payload)
            if any(word in message.lower() for word in ("积分不足", "余额不足", "insufficient credit", "insufficient balance")):
                code = "PROVIDER_BALANCE_INSUFFICIENT"
            evidence["provider_error_code"] = code
            if code == "PROVIDER_BALANCE_INSUFFICIENT":
                raise BusinessException("DreamKey 供应商余额不足（错误码：PROVIDER_BALANCE_INSUFFICIENT）", 422, provider_error=evidence)
            raise BusinessException("DreamKey 请求失败（HTTP %s）" % response.status_code,
                (424 if evidence["submission_uncertain"] else 422) if method == "POST" else 502, provider_error=evidence)
        return payload

    def submit_job(self, request, context):
        params = self.build_params(request, context)
        options = request.provider_options or {}
        if options.get("draft_task_id"):
            # Legacy drafts were created before provider checkpoints had a channel.
            channel = options.get("_draft_channel", "dreamkey")
        else:
            channel = "osprey" if osprey.preferred() else "dreamkey"
        if channel not in ("osprey", "dreamkey"):
            raise BusinessException("样片来源未确认", 422, submission_rejected=True)
        if channel == "osprey":
            try:
                task = osprey.submit(params, request)
            except osprey.Unavailable:
                if options.get("draft_task_id") or not (get_env("DREAMKEY_API_KEY") or "").strip():
                    raise
                channel = "dreamkey"
        if channel == "dreamkey":
            task = self._request("POST", "/videos/generations", json=params)
        else:
            # /doubao returns only id; never follow a different nested task.
            task = {"id": task["id"]}
        task_id = task.get("task_id") or task.get("id")
        if not isinstance(task_id, str) or not task_id.strip():
            raise BusinessException("DreamKey 未返回任务ID，提交结果不确定，未自动重复提交", 424,
                provider_error={"provider_code": "dreamkey", "submission_uncertain": True})
        has_video = bool(request.videos) or (request.provider_options or {}).get("_draft_has_video", False)
        delay, step = poll_window(task_id)
        return ProviderJobResponse(state="submitted", provider_task_id=task_id, poll_after_seconds=delay,
            provider_state={"seedance_channel": channel,
                **({"expected_fields": osprey.expected_fields(params)} if channel == "osprey" else {}),
                "poll_step": step, "requested_duration": params.get("duration"), "resolution": params["resolution"],
                "has_video": has_video, "draft": params.get("draft", False),
                "draft_task_id": params.get("content", [{}])[0].get("draft_task", {}).get("id"),
                "rates": (request.provider_options or {}).get("_token_rates") or (dreamkey.VIDEO_RATES.copy() if has_video else dreamkey.RATES.copy()),
                "upstream_task_id": task.get("upstream_task_id"),
                "output_format": params.get("output_format", "mp4")})

    def poll_job(self, provider_task_id, provider_state, context):
        channel = provider_state.get("seedance_channel", "dreamkey")
        if channel == "osprey":
            task = osprey.poll(provider_task_id, provider_state)
        elif channel == "dreamkey":
            task = self._request("GET", "/videos/tasks/" + quote(str(provider_task_id), safe=""))
        else:
            raise BusinessException("视频任务通道无法确认", 502)
        # The gateway retains task_id while replacing id with the underlying
        # Ark task ID after acceptance. Always poll using the gateway identity.
        pinned = provider_state.get("upstream_task_id")
        upstream = task.get("upstream_task_id")
        if str(task.get("id", "")).startswith("cgt-"):
            if upstream and task["id"] != upstream:
                raise BusinessException("DreamKey 返回的上游任务ID冲突", 502)
            upstream = task["id"]
        gateway_match = (task.get("task_id") or task.get("id")) == provider_task_id
        pinned_match = not task.get("task_id") and pinned and task.get("id") == pinned
        # The gateway may first return a provisional task_* reference and
        # later report the Ark ID in both fields. Bind it only on the original
        # gateway task. Once bound, a different Ark ID is still a conflict.
        promoted = (isinstance(pinned, str) and pinned.startswith("task_")
                    and task.get("task_id") == provider_task_id
                    and isinstance(upstream, str) and upstream.startswith("cgt-")
                    and task.get("id") == task.get("upstream_task_id") == upstream)
        if not (gateway_match or pinned_match) or (pinned and upstream and pinned != upstream and not promoted):
            raise BusinessException("DreamKey 返回的任务ID不匹配", 502)
        provider_state = {**provider_state, "upstream_task_id": upstream or pinned}
        status = str(task.get("status") or "").lower()
        if status in {"failed", "canceled", "cancelled", "expired"}:
            code, message, request_id = provider_failure_fields(task)
            if status == "expired":
                code = "TaskExpired"
            safe_code = code if re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", code or "") else "PROVIDER_FAILED"
            raise BusinessException(f"DreamKey 视频生成失败（错误码：{safe_code}）", 422, provider_error=terminal_provider_error(
                provider_task_id=provider_task_id, provider_status=status, provider_error_code=code,
                provider_error_message=message, provider_request_id=request_id))
        if status in {"queued", "pending", "submitted", "running", "processing", "in_progress"}:
            delay, step = poll_window(provider_task_id, provider_state.get("poll_step"))
            return ProviderJobResponse(state="processing", provider_task_id=provider_task_id, poll_after_seconds=delay,
                provider_state={**provider_state, "provider_status": status, "poll_step": step})
        if status not in {"succeeded", "completed", "success"}:
            raise BusinessException("DreamKey 返回未知任务状态", 502)
        content = task.get("content") or {}
        usage = task.get("usage") or {}
        url = content.get("video_url") if isinstance(content, dict) else None
        url = url or task.get("video_url") or task.get("url")
        try:
            tokens = Decimal(str(usage.get("total_tokens")))
            if not tokens.is_finite() or tokens <= 0:
                raise ValueError("Missing token usage")
            if tokens != tokens.to_integral_value():
                raise ValueError("Invalid token count")
            model_id = dreamkey.MODEL_ID if channel == "osprey" else context.model_id
            if task.get("model") and task["model"] != model_id:
                raise ValueError("Unexpected model receipt")
            resolution = task.get("resolution") or provider_state["resolution"]
            if resolution != provider_state["resolution"] or task.get("draft", provider_state.get("draft")) != provider_state.get("draft", False):
                raise ValueError("Unexpected resolution or draft receipt")
            # Draft finalization inherits the original input-video pricing tier.
            has_video = provider_state.get("has_video", False)
            amount = dreamkey.cost(tokens, resolution, has_video, rates=provider_state.get("rates"))
            metadata = {key: task[key] for key in ("draft", "duration", "ratio", "resolution", "seed", "output_format",
                "generate_audio", "service_tier", "created_at", "updated_at", "framespersecond", "tool_usage",
                "execution_expires_after", "priority", "safety_identifier", "tools", "frames", "draft_task_id") if key in task}
            if channel == "osprey":
                metadata.update(osprey.receipt_options(task))
            metadata.update(model_code=context.model_code, task_status=status, seedance_channel=channel,
                            upstream_task_id=provider_state.get("upstream_task_id"))
            video = {"url": url, "duration": task.get("duration"),
                "mime_type": "video/quicktime" if provider_state.get("output_format") == "mov" else "video/mp4"}
            if content.get("last_frame_url"):
                video["last_frame_url"] = content["last_frame_url"]
            result = VideoGenerateResponse(provider_name=channel, provider_task_id=provider_task_id,
                model=model_id, videos=[video],
                usage={**usage, "total_tokens": int(tokens), "provider_cost_cny": str(amount)}, provider_metadata=metadata)
        except (ValueError, TypeError, AttributeError, KeyError, InvalidOperation) as exc:
            # Keep querying the accepted ID if result or billing receipt is not
            # complete. Do not silently settle a successful paid video at zero.
            raise BusinessException("DreamKey 成片或Token用量回执不完整，请查询原任务", 502) from exc
        return ProviderJobResponse(state="completed", provider_task_id=provider_task_id,
            provider_state={**provider_state, "provider_status": status}, result=result.model_dump(mode="json"))

    def generate(self, request, context):
        job = self.submit_job(request, context)
        deadline = time.monotonic() + 2700
        while job.state != "completed":
            if time.monotonic() >= deadline:
                raise BusinessException("DreamKey 等待超时，请查询原任务", 504)
            time.sleep(job.poll_after_seconds or 5)
            job = self.poll_job(job.provider_task_id, job.provider_state, context)
        return VideoGenerateResponse.model_validate(job.result)


dreamkey_video = DreamKeyVideo()
