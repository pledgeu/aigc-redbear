"""FullCup asynchronous videos: https://ai.jinchuan.xin/console/#/api-docs."""
from __future__ import annotations

import time
from urllib.parse import quote

import httpx
from pydantic import ValidationError

from applications.hidata_aiend.src.config.env import get_env
from applications.hidata_aiend.src.provider.jinchuan.models import MODELS
from applications.hidata_aiend.src.schema.provider_schema import ProviderJobResponse
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateResponse
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_availability import PRE_SEND_ERRORS, unavailable_before_send, video_request_timeout
from applications.hidata_aiend.src.utils.provider_terminal import (
    provider_failure_fields, terminal_provider_error,
)


class JinchuanVideo:
    PATH = "/video-tasks"

    @classmethod
    def build_params(cls, request, context):
        spec = MODELS.get(context.model_code)
        if spec is None:
            raise BusinessException("FullCup 模型未配置", 400)
        if request.provider_options:
            raise BusinessException("FullCup 当前渠道不支持额外 provider 参数", 400)
        for field in ("negative_prompt", "fps", "seed", "guidance_scale"):
            if getattr(request, field) is not None:
                raise BusinessException(f"FullCup 当前渠道不支持 {field}", 400)
        if request.watermark or request.return_last_frame:
            raise BusinessException("FullCup 当前渠道不支持水印或返回尾帧", 400)
        resolution = request.resolution or ("768p" if context.model_code == "jinchuan-minimax-h3" else "720p")
        ratio = request.ratio or "16:9"
        duration = request.duration if request.duration is not None else 5
        if resolution not in spec["resolutions"] or ratio not in spec["ratios"] or duration not in spec["durations"]:
            raise BusinessException("FullCup 分辨率、比例或时长不在当前模型支持范围", 400)
        if len(request.prompt) > spec["prompt_limit"]:
            raise BusinessException(f"FullCup 提示词超过当前模型长度限制（最多 {spec['prompt_limit']} 字）", 400)
        if request.videos and not spec["videos"]:
            raise BusinessException("FullCup 当前模型不支持视频素材，请移除参考视频或选择支持视频参考的模型", 400)
        if len(request.images) > spec["images"] or len(request.videos) > spec["videos"] or len(request.audios) > spec["audios"]:
            raise BusinessException("FullCup 参考素材超过当前模型支持范围", 400)
        if spec["image_required"] and not request.images:
            raise BusinessException("FullCup 当前模型必须提供参考图片", 400)
        if not spec["text"] and not (request.images or request.videos or request.audios):
            raise BusinessException("FullCup 当前模型不支持纯文生视频，请添加参考素材", 400)
        if any(image.url.startswith("asset://") for image in request.images):
            raise BusinessException("FullCup 当前渠道仅接受 HTTP/HTTPS 素材地址，请使用原始图片", 400)
        first = [image for image in request.images if image.role == "first_frame"]
        last = [image for image in request.images if image.role == "last_frame"]
        references = [image for image in request.images if image.role == "reference_image"]
        frames = bool(first or last)
        if frames and not spec["frames"]:
            raise BusinessException("FullCup 当前模型不支持首尾帧模式，请使用全模态参考", 400)
        if frames and (len(first) != 1 or len(last) > 1 or references or request.videos or request.audios):
            raise BusinessException("首尾帧模式需要一张首帧、最多一张尾帧，不能混用其他参考素材", 400)
        images = first + last if frames else references
        return {
            "model_code": context.model_id,
            "prompt": request.prompt,
            "aspect_ratio": ratio,
            "resolution": spec["resolutions"][resolution],
            "duration_seconds": duration,
            "video_mode": "frames" if frames else "reference",
            "with_audio": False if context.model_code == "jinchuan-kling-4" else (request.generate_audio if request.generate_audio is not None else True),
            "reference_image_urls": [image.url for image in images],
            "audio_urls": list(request.audios),
            "video_urls": list(request.videos),
        }

    @staticmethod
    def _response_evidence(method, response):
        # Retain only bounded, non-content diagnostics. Provider error pages may
        # contain signed media URLs, request headers or internal tracebacks.
        content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if content_type not in {"application/json", "application/problem+json", "text/html", "text/plain"}:
            content_type = "other" if content_type else "missing"
        return {
            "provider_code": "jinchuan",
            "phase": "provider_submit" if method == "POST" else "provider_poll",
            "upstream_http_status": response.status_code,
            "response_content_type": content_type,
        }

    @staticmethod
    def _uncertain_response(method, evidence):
        evidence = dict(evidence)
        diagnostic = f"HTTP {evidence['upstream_http_status']}，{evidence['response_content_type']}"
        if method == "POST":
            evidence["submission_uncertain"] = True
            message = f"FullCup 提交结果不确定（{diagnostic}），未自动重复提交，请核查供应商记录"
        else:
            message = f"FullCup 任务查询暂时失败（{diagnostic}），请稍后查询已受理任务"
        return BusinessException(message, 424 if method == "POST" else 502, provider_error=evidence)

    @staticmethod
    def check_configuration():
        if not (get_env("JINCHUAN_ENDPOINT") or "").strip() or not (get_env("JINCHUAN_API_KEY") or "").strip():
            raise BusinessException("金川视频通道未配置接口地址或密钥", 503)

    def _request(self, method, path, **kwargs):
        endpoint = (get_env("JINCHUAN_ENDPOINT") or "").strip().rstrip("/")
        key = (get_env("JINCHUAN_API_KEY") or "").strip()
        if not endpoint or not key:
            raise BusinessException("请配置 JINCHUAN_ENDPOINT 和 JINCHUAN_API_KEY", 422 if method == "POST" else 502)
        try:
            response = httpx.request(
                method, endpoint + path, headers={"X-API-Key": key},
                timeout=video_request_timeout(method, submit_read=120), follow_redirects=False, **kwargs,
            )
        except PRE_SEND_ERRORS as exc:
            raise unavailable_before_send(method, "jinchuan", exc) from exc
        except httpx.HTTPError as exc:
            raise BusinessException(
                "FullCup 提交结果不确定，未自动重复提交，请核查供应商记录"
                if method == "POST" else "FullCup 任务查询暂时失败",
                424 if method == "POST" else 502,
                provider_error={
                    "provider_code": "jinchuan",
                    "phase": "provider_submit" if method == "POST" else "provider_poll",
                    "transport_error_type": type(exc).__name__,
                    "submission_uncertain": method == "POST",
                },
            ) from exc
        evidence = self._response_evidence(method, response)
        try:
            payload = response.json()
        except ValueError as exc:
            raise self._uncertain_response(method, evidence) from exc
        if not isinstance(payload, dict):
            raise self._uncertain_response(method, evidence)
        raw_id = payload.get("task_id")
        evidence["submission_has_task_id"] = bool(raw_id)
        if method == "POST" and response.status_code >= 500 and isinstance(raw_id, (str, int)) and not isinstance(raw_id, bool) and str(raw_id).strip():
            return payload
        if response.status_code >= 500 or response.status_code == 408:
            raise self._uncertain_response(method, evidence)
        if response.status_code >= 300:
            code, message, _ = provider_failure_fields(payload)
            raise BusinessException(
                f"FullCup 请求失败：{message or response.status_code}",
                (422 if 400 <= response.status_code < 500 else 424) if method == "POST" else 502,
                provider_error={**evidence, "provider_error_code": code},
            )
        return payload

    def submit_job(self, request, context):
        params = self.build_params(request, context)
        task = self._request("POST", self.PATH, json=params)
        raw_id = task.get("task_id")
        if isinstance(raw_id, bool) or not isinstance(raw_id, (str, int)) or not str(raw_id).strip():
            raise BusinessException(
                "FullCup 提交结果不确定：未返回任务 ID，未自动重复提交，请核查供应商记录", 424,
                provider_error={
                    "provider_code": "jinchuan", "phase": "provider_submit",
                    "provider_error_code": "MISSING_PROVIDER_TASK_ID",
                    "submission_uncertain": True,
                },
            )
        # Checkpoint the accepted ID before interpreting the task status/result.
        # A worker restart or malformed response must never lose this paid job.
        return ProviderJobResponse(
            state="submitted", provider_task_id=str(raw_id), poll_after_seconds=5,
            provider_state={"requested_duration": params["duration_seconds"]},
        )

    def poll_job(self, provider_task_id, provider_state, context):
        task = self._request("GET", f"{self.PATH}/{quote(str(provider_task_id), safe='')}")
        if str(task.get("task_id")) != str(provider_task_id):
            raise BusinessException("FullCup 返回的任务 ID 不匹配", 502)
        return self._job(task, str(provider_task_id), provider_state, context)

    @staticmethod
    def _job(task, task_id, state, context):
        status = str(task.get("status") or "").lower()
        if status in {"failed", "canceled", "cancelled"}:
            code, message, request_id = provider_failure_fields(task)
            raise BusinessException(
                f"FullCup 视频生成失败：{message or status}", 422,
                provider_error=terminal_provider_error(
                    provider_task_id=task_id, provider_status=status,
                    provider_error_code=code, provider_error_message=message,
                    provider_request_id=request_id,
                ),
            )
        if status != "succeeded":
            if status not in {"pending", "submitted", "processing"}:
                raise BusinessException("FullCup 返回未知任务状态", 502)
            return ProviderJobResponse(
                state="processing" if status == "processing" else "submitted",
                provider_task_id=task_id, poll_after_seconds=5,
                provider_state={**state, "provider_status": status},
            )
        try:
            # This API bills requested seconds and does not publish token usage.
            result = VideoGenerateResponse(
                provider_name=context.provider_code, provider_task_id=task_id,
                model=context.model_id, videos=[{"url": task.get("result_url")}],
                usage={"requested_video_duration": state["requested_duration"]},
                provider_metadata={"model_code": context.model_code, "task_status": status},
            )
        except (ValidationError, ValueError, TypeError, KeyError) as exc:
            raise BusinessException(
                "FullCup 任务成功但返回的视频结果无效", 422,
                provider_error=terminal_provider_error(
                    provider_task_id=task_id, provider_status=status,
                    provider_error_code="INVALID_PROVIDER_OUTPUT",
                ),
            ) from exc
        return ProviderJobResponse(state="completed", provider_task_id=task_id, result=result.model_dump(mode="json"))

    def generate(self, request, context):
        job = self.submit_job(request, context)
        deadline = time.monotonic() + float(get_env("JINCHUAN_POLL_TIMEOUT_SECONDS") or "1800")
        while job.state != "completed":
            if time.monotonic() >= deadline:
                raise BusinessException("FullCup 视频生成等待超时", 504)
            time.sleep(job.poll_after_seconds or 5)
            job = self.poll_job(job.provider_task_id, job.provider_state, context)
        return VideoGenerateResponse.model_validate(job.result)


jinchuan_video = JinchuanVideo()
