"""C3 per-call videos: https://api.xjzapi.cc/docs (media contract v1)."""
from __future__ import annotations

import base64
import time
from urllib.parse import quote

import httpx
from pydantic import ValidationError

from applications.hidata_aiend.src.config.env import get_env
from applications.hidata_aiend.src.schema.provider_schema import ProviderJobResponse
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateResponse
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_availability import PRE_SEND_ERRORS, unavailable_before_send, video_request_timeout
from applications.hidata_aiend.src.utils.provider_terminal import provider_failure_fields, terminal_provider_error


class XiaojuziVideo:
    MODEL_CODE = "xiaojuzi-seedance-2-5-c3"
    MODEL_ID = "vip-seedance-2.5-c3"
    BILLING_MODE = "per_call"
    MEDIA_CONTRACT_HEADER = True
    RATIOS = {"16:9", "9:16", "1:1", "4:3", "3:4", "21:9"}

    @classmethod
    def build_params(cls, request, context):
        # Never let an environment override silently select a per-second route.
        if context.model_code != cls.MODEL_CODE or context.model_id != cls.MODEL_ID:
            raise BusinessException("小橘子按条渠道仅支持 vip-seedance-2.5-c3", 400)
        if request.provider_options:
            raise BusinessException("小橘子 C3 不支持额外 provider 参数", 400)
        for field in ("negative_prompt", "fps", "seed", "guidance_scale", "generate_audio", "watermark", "return_last_frame"):
            if getattr(request, field) is not None:
                raise BusinessException(f"小橘子 C3 当前契约不支持 {field}", 400)
        resolution = request.resolution or "480p"
        duration = request.duration if request.duration is not None else 5
        ratio = request.ratio or "16:9"
        if resolution not in {"480p", "720p"} or duration not in range(5, 31) or ratio not in cls.RATIOS:
            raise BusinessException("小橘子 C3 仅支持480p/720p、5–30秒和公布的六种画幅", 400)
        if len(request.prompt) > 5000:
            raise BusinessException("小橘子 C3 提示词最多5000字", 400)
        if request.videos:
            raise BusinessException("小橘子 C3 不支持参考视频、视频编辑或延长", 400)
        if len(request.images) > 30 or len(request.audios) > 10:
            raise BusinessException("小橘子 C3 最多30张参考图、10个参考音频", 400)
        if any(image.role != "reference_image" for image in request.images):
            raise BusinessException("小橘子 C3 不支持首尾帧模式，请使用参考图模式", 400)
        if any(image.url.startswith("asset://") for image in request.images):
            raise BusinessException("小橘子 C3 仅接受公开HTTP/HTTPS素材地址", 400)
        return {"model": cls.MODEL_ID, "prompt": request.prompt, "resolution": resolution,
                "duration": duration, "ratio": ratio,
                "images": [image.url for image in request.images], "audios": list(request.audios)}

    @staticmethod
    def _uncertain(method, evidence):
        return BusinessException(
            "小橘子提交结果不确定，未自动重复提交，请核查服务商记录"
            if method == "POST" else "小橘子任务查询暂时失败，请稍后重试",
            424 if method == "POST" else 502,
            provider_error={**evidence, "submission_uncertain": method == "POST"},
        )

    def _request(self, method, path, **kwargs):
        key = (get_env("XIAOJUZI_API_KEY") or "").strip()
        endpoint = (get_env("XIAOJUZI_ENDPOINT") or "https://api.xjzapi.cc/v1").strip().rstrip("/")
        if not key:
            raise BusinessException("请配置 XIAOJUZI_API_KEY", 422 if method == "POST" else 502)
        evidence = {"provider_code": "xiaojuzi", "phase": "provider_submit" if method == "POST" else "provider_poll"}
        try:
            headers = {"Authorization": f"Bearer {key}"}
            if self.MEDIA_CONTRACT_HEADER:
                headers["X-Xiaojuzi-Media-Contract"] = "1"
            response = httpx.request(method, endpoint + path,
                                     headers=headers,
                                     timeout=video_request_timeout(method, submit_read=60), follow_redirects=False, **kwargs)
        except PRE_SEND_ERRORS as exc:
            raise unavailable_before_send(method, "xiaojuzi", exc) from exc
        except httpx.HTTPError as exc:
            raise self._uncertain(method, {**evidence, "transport_error_type": type(exc).__name__}) from exc
        evidence["upstream_http_status"] = response.status_code
        try:
            payload = response.json()
        except ValueError as exc:
            raise self._uncertain(method, evidence) from exc
        task_id = (payload.get("task_id") or payload.get("id")) if isinstance(payload, dict) else None
        evidence["submission_has_task_id"] = bool(task_id)
        if method == "POST" and response.status_code >= 500 and isinstance(task_id, str) and task_id.strip():
            return payload
        if not isinstance(payload, dict) or response.status_code >= 500 or response.status_code == 408:
            raise self._uncertain(method, evidence)
        if response.status_code >= 300:
            code, _, _ = provider_failure_fields(payload)
            # Never echo provider bodies: they may contain credentials or signed URLs.
            raise BusinessException(f"小橘子请求失败（HTTP {response.status_code}）",
                                    (422 if 400 <= response.status_code < 500 else 424) if method == "POST" else 502,
                                    provider_error={**evidence, "provider_error_code": code})
        return payload

    def submit_job(self, request, context):
        params = self.build_params(request, context)
        task = self._request("POST", "/videos", json=params)
        task_id = task.get("task_id") or task.get("id")
        if not isinstance(task_id, str) or not task_id.strip():
            raise self._uncertain("POST", {"provider_code": "xiaojuzi", "phase": "provider_submit",
                                           "provider_error_code": "MISSING_PROVIDER_TASK_ID"})
        # Persist the paid ID before interpreting status/output, including inline success.
        return ProviderJobResponse(state="submitted", provider_task_id=task_id, poll_after_seconds=10,
                                   provider_state={"requested_duration": params["duration"]})

    def _video_output(self, url, task_id):
        endpoint = (get_env("XIAOJUZI_ENDPOINT") or "https://api.xjzapi.cc/v1").strip().rstrip("/")
        content_url = endpoint + "/videos/" + quote(str(task_id), safe="") + "/content"
        if url != content_url:
            return {"url": url}
        # The provider's completed URL is authenticated, not a public CDN URL.
        # Transfer bytes only over the internal AIEND response; never return the key.
        limit = 64 * 1024 * 1024
        key = (get_env("XIAOJUZI_API_KEY") or "").strip()
        if not key:
            raise BusinessException("请配置 XIAOJUZI_API_KEY", 422)
        try:
            with httpx.stream("GET", content_url, headers={"Authorization": f"Bearer {key}"},
                              timeout=httpx.Timeout(60, connect=10), follow_redirects=False) as response:
                if response.status_code != 200:
                    raise ValueError("Content unavailable")
                mime = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
                if mime not in {"video/mp4", "application/octet-stream"}:
                    raise ValueError("Unexpected content type")
                length = response.headers.get("Content-Length")
                if length is not None and not 0 < int(length) <= limit:
                    raise ValueError("Content length exceeds limit")
                data = bytearray()
                started = time.monotonic()
                for chunk in response.iter_bytes():
                    if len(data) + len(chunk) > limit or time.monotonic() - started > 90:
                        raise ValueError("Content transfer exceeds limit")
                    data.extend(chunk)
                if len(data) < 12 or data[4:8] != b"ftyp":
                    raise ValueError("Invalid MP4")
                if length is not None and len(data) != int(length):
                    raise ValueError("Truncated content")
        except (httpx.HTTPError, ValueError) as exc:
            raise BusinessException("小橘子成片下载暂时失败，保留任务ID后重试", 502,
                                    provider_error={"provider_code": "xiaojuzi", "phase": "provider_content",
                                                    "provider_task_id": task_id}) from exc
        return {"b64_json": base64.b64encode(data).decode("ascii"), "mime_type": "video/mp4"}

    def poll_job(self, provider_task_id, provider_state, context):
        task = self._request("GET", "/videos/" + quote(str(provider_task_id), safe=""))
        if (task.get("task_id") or task.get("id")) != provider_task_id:
            raise BusinessException("小橘子返回的任务ID不匹配", 502)
        status = str(task.get("status") or "").lower()
        if status in {"failed", "canceled", "cancelled"}:
            code, message, request_id = provider_failure_fields(task)
            raise BusinessException("小橘子视频生成失败", 422, provider_error=terminal_provider_error(
                provider_task_id=provider_task_id, provider_status=status,
                provider_error_code=code, provider_error_message=message, provider_request_id=request_id))
        if status in {"queued", "in_progress"}:
            return ProviderJobResponse(state="submitted" if status == "queued" else "processing",
                                       provider_task_id=provider_task_id, poll_after_seconds=10,
                                       provider_state={**provider_state, "provider_status": status})
        if status != "completed":
            raise BusinessException("小橘子返回未知任务状态", 502)
        metadata = task.get("metadata")
        try:
            result = VideoGenerateResponse(
                provider_name=context.provider_code, provider_task_id=provider_task_id, model=context.model_id,
                videos=[self._video_output(metadata.get("url") if isinstance(metadata, dict) else None, provider_task_id)],
                usage={"output_count": 1, **({"requested_video_duration": provider_state["requested_duration"]}
                                               if self.BILLING_MODE == "per_second" and provider_state.get("requested_duration") is not None else {})},
                provider_metadata={"model_code": context.model_code, "task_status": status,
                                   "billing_mode": self.BILLING_MODE})
        except (ValidationError, ValueError, TypeError) as exc:
            raise BusinessException("小橘子任务已完成但缺少有效成片地址", 422, provider_error=terminal_provider_error(
                provider_task_id=provider_task_id, provider_status=status,
                provider_error_code="INVALID_PROVIDER_OUTPUT")) from exc
        return ProviderJobResponse(state="completed", provider_task_id=provider_task_id, result=result.model_dump(mode="json"))

    def generate(self, request, context):
        job = self.submit_job(request, context)
        deadline = time.monotonic() + 7200
        while job.state != "completed":
            if time.monotonic() >= deadline:
                raise BusinessException("小橘子视频等待超时，请使用已保存任务ID查询", 504)
            time.sleep(job.poll_after_seconds or 10)
            job = self.poll_job(job.provider_task_id, job.provider_state, context)
        return VideoGenerateResponse.model_validate(job.result)


xiaojuzi_video = XiaojuziVideo()


class XiaojuziFullVideo(XiaojuziVideo):
    """Seedance 2.5 full route, billed by output duration in seconds."""

    MODEL_CODE = "xiaojuzi-seedance-2-5-full"
    MODEL_ID = "新上-seedance-2.5-全参"
    BILLING_MODE = "per_second"
    MEDIA_CONTRACT_HEADER = False
    SIZES = {"480p": "854x480", "720p": "1280x720", "1080p": "1920x1080"}

    @classmethod
    def build_params(cls, request, context):
        if context.model_code != cls.MODEL_CODE or context.model_id != cls.MODEL_ID:
            raise BusinessException("小橘子全参线路仅支持新上-seedance-2.5-全参", 400)
        if request.provider_options:
            raise BusinessException("小橘子全参线路不支持额外 provider 参数", 400)
        for field in ("negative_prompt", "seed", "guidance_scale", "generate_audio", "watermark", "return_last_frame"):
            if getattr(request, field) is not None:
                raise BusinessException(f"小橘子全参线路当前契约不支持 {field}", 400)
        resolution = request.resolution or "480p"
        duration = request.duration if request.duration is not None else 4
        ratio = request.ratio or "16:9"
        fps = request.fps if request.fps is not None else 24
        if resolution not in cls.SIZES or duration not in range(4, 31) or ratio not in cls.RATIOS:
            raise BusinessException("小橘子全参线路仅支持480p/720p/1080p、4–30秒和公布的六种画幅", 400)
        if fps not in range(8, 61):
            raise BusinessException("小橘子全参线路帧率仅支持8–60", 400)
        if len(request.prompt) > 5000:
            raise BusinessException("小橘子全参线路提示词最多5000字", 400)
        if len(request.images) > 30 or len(request.videos) > 10 or len(request.audios) > 10:
            raise BusinessException("小橘子全参线路最多30张参考图、10个参考视频、10个参考音频", 400)
        for material in request.images:
            if material.role != "reference_image":
                raise BusinessException("小橘子全参线路仅支持普通参考素材", 400)
            if material.url.startswith("asset://"):
                raise BusinessException("小橘子全参线路仅接受公开HTTP/HTTPS素材地址", 400)
        for url in (*request.videos, *request.audios):
            if url.startswith("asset://"):
                raise BusinessException("小橘子全参线路仅接受公开HTTP/HTTPS音频地址", 400)
        params = {"model": cls.MODEL_ID, "prompt": request.prompt, "duration": duration,
                  "resolution": resolution, "ratio": ratio}
        if request.images:
            params["images"] = [item.url for item in request.images]
        if request.videos:
            params["videos"] = list(request.videos)
        if request.audios:
            params["audios"] = list(request.audios)
        return params


xiaojuzi_full_video = XiaojuziFullVideo()


class XiaojuziA1Video(XiaojuziVideo):
    """Independent 480p A1 route; preserve paid job IDs and content handling."""

    MODEL_CODE = "xiaojuzi-seedance-2-5-480p-a1"
    MODEL_ID = "特价seedance-2.5-480p-A1"
    BILLING_MODE = "per_second"
    LABEL = "小橘子 A1"
    RESOLUTIONS = {"480p"}
    RATIOS = {"16:9", "9:16"}
    DEFAULT_DURATION = 4
    DEFAULT_RESOLUTION = "480p"
    DEFAULT_RATIO = "16:9"

    @classmethod
    def build_params(cls, request, context):
        if context.model_code != cls.MODEL_CODE or context.model_id != cls.MODEL_ID:
            raise BusinessException(f"{cls.LABEL} 仅支持{cls.MODEL_ID}", 400)
        if request.provider_options:
            raise BusinessException(f"{cls.LABEL} 不支持额外 provider 参数", 400)
        for field in ("negative_prompt", "fps", "seed", "guidance_scale", "generate_audio", "watermark", "return_last_frame"):
            if getattr(request, field) is not None:
                raise BusinessException(f"{cls.LABEL} 当前契约不支持 {field}", 400)
        duration = request.duration if request.duration is not None else cls.DEFAULT_DURATION
        resolution, ratio = request.resolution or cls.DEFAULT_RESOLUTION, request.ratio or cls.DEFAULT_RATIO
        if resolution not in cls.RESOLUTIONS or duration not in range(4, 31) or ratio not in cls.RATIOS:
            raise BusinessException(f"{cls.LABEL} 仅支持已公布的分辨率、4–30秒和画幅", 400)
        if len(request.prompt) > 5000:
            raise BusinessException(f"{cls.LABEL} 提示词最多5000字", 400)
        if request.videos or len(request.images) > 30 or len(request.audios) > 10:
            raise BusinessException(f"{cls.LABEL} 最多30张参考图、10个参考音频，不支持参考视频", 400)
        if any(image.role != "reference_image" or image.url.startswith("asset://") for image in request.images):
            raise BusinessException(f"{cls.LABEL} 仅接受公开HTTP/HTTPS普通参考图，不支持首尾帧", 400)
        if any(url.startswith("asset://") for url in request.audios):
            raise BusinessException(f"{cls.LABEL} 仅接受公开HTTP/HTTPS音频地址", 400)
        return {"model": cls.MODEL_ID, "prompt": request.prompt, "duration": duration,
                "resolution": resolution, "ratio": ratio,
                "images": [image.url for image in request.images], "audios": list(request.audios)}


xiaojuzi_a1_video = XiaojuziA1Video()


class XiaojuziStableVideo(XiaojuziA1Video):
    """Separate stable route, with cost-times-two retail and 4K support."""

    MODEL_CODE = "xiaojuzi-seedance-2-5-stable"
    MODEL_ID = "稳定seedance-2.5"
    LABEL = "小橘子稳定2.5"
    RESOLUTIONS = {"480p", "720p", "1080p", "4k"}
    RATIOS = XiaojuziVideo.RATIOS
    DEFAULT_DURATION = 5
    DEFAULT_RESOLUTION = "720p"
    DEFAULT_RATIO = "1:1"

    @classmethod
    def build_params(cls, request, context):
        params = super().build_params(request, context)
        if params["resolution"] == "4k":
            params["resolution"] = "4K"
        return params


xiaojuzi_stable_video = XiaojuziStableVideo()
