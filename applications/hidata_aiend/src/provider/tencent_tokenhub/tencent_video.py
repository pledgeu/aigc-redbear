"""TokenHub MiniMax H3 and Hy Video, with durable submission and polling.

Contracts: Tencent Cloud product 1823, MiniMax and Hy video call guides.
"""

import time
from urllib.parse import quote, urlparse

import requests

from applications.hidata_aiend.src.provider.minimax.mx_video.mx_h3 import MxH3
from applications.hidata_aiend.src.provider.tencent_tokenhub.tencent_image import (
    TencentImage,
)
from applications.hidata_aiend.src.schema.provider_schema import (
    ProviderContext,
    ProviderJobResponse,
)
from applications.hidata_aiend.src.schema.video_schema import (
    VideoGenerateRequest,
    VideoGenerateResponse,
)
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_terminal import (
    terminal_provider_error,
    terminal_provider_result_exception,
)


class TencentVideo:
    PATHS = {
        "tencent-minimax-h3": "minimax-video-v2",
        "tencent-minimax-h3-max": "minimax-video-v2",
        "hy-video-1-5": "hunyuan-video",
    }

    @classmethod
    def build_payload(
        cls, request: VideoGenerateRequest, context: ProviderContext
    ) -> dict:
        if context.model_code in {"tencent-minimax-h3", "tencent-minimax-h3-max"}:
            references = sum(
                image.role == "reference_image" for image in request.images
            )
            if references + len(request.videos) + len(request.audios) > 12:
                raise BusinessException("腾讯MiniMax H3单次最多接受12个参考素材", 400)
            if context.model_code == "tencent-minimax-h3-max":
                resolution = request.resolution or "768p"
                if (
                    resolution not in {"480p", "768p"}
                    or not 5 <= (request.duration or 5) <= 15
                ):
                    raise BusinessException(
                        "腾讯MiniMax H3 Max仅支持480p/768p和5到15秒", 400
                    )
                expansion = request.provider_options.get("prompt_expansion_mode")
                if set(request.provider_options) - {"prompt_expansion_mode"} or (
                    expansion is not None
                    and expansion not in {"disabled", "balanced", "quality"}
                ):
                    raise BusinessException(
                        "H3 Max提示词扩写模式必须为disabled/balanced/quality", 400
                    )
                params = MxH3.build_params(
                    request.model_copy(
                        update={"resolution": "768p", "provider_options": {}}
                    ),
                    context,
                )
                params["resolution"] = resolution.upper()
                if expansion is not None:
                    params["extra"] = {"prompt_expansion_mode": expansion}
                return params
            return MxH3.build_params(request, context)
        if context.model_code != "hy-video-1-5":
            raise BusinessException("不支持的腾讯视频模型", 400)
        if request.duration not in {None, 5} or request.resolution not in {
            None,
            "720p",
        }:
            raise BusinessException("Hy-Video-v1.5固定生成5秒、720p视频", 400)
        if len(request.images) > 1 or any(
            i.role != "first_frame" for i in request.images
        ):
            raise BusinessException("Hy-Video-v1.5仅支持一张首帧图片", 400)
        if request.videos or request.audios:
            raise BusinessException("Hy-Video-v1.5不支持视频或音频参考", 400)
        if (
            any(
                value is not None
                for value in (
                    request.fps,
                    request.guidance_scale,
                    request.generate_audio,
                    request.return_last_frame,
                )
            )
            or request.watermark
        ):
            raise BusinessException("Hy-Video-v1.5不支持当前扩展参数", 400)
        if set(request.provider_options) - {"revise", "footnote"}:
            raise BusinessException(
                "Hy-Video-v1.5包含不支持的provider_options参数", 400
            )
        if (
            "revise" in request.provider_options
            and type(request.provider_options["revise"]) is not bool
        ):
            raise BusinessException("revise必须是布尔值", 400)
        footnote = request.provider_options.get("footnote")
        if footnote is not None and (
            not isinstance(footnote, str) or len(footnote) > 16
        ):
            raise BusinessException("footnote必须是最多16字符的字符串", 400)
        payload = {
            "model": context.model_id,
            "prompt": request.prompt,
            "n": 1,
            "duration": 5,
            "resolution": "720p",
            **request.provider_options,
        }
        if request.images:
            payload["image_url"] = request.images[0].url
        else:
            ratio = request.ratio or "16:9"
            if ratio not in {"16:9", "9:16", "1:1", "4:3", "3:4"}:
                raise BusinessException("Hy-Video-v1.5不支持当前画幅比例", 400)
            payload["aspect_ratio"] = ratio
        if request.negative_prompt:
            payload["negative_prompt"] = request.negative_prompt
        if request.seed is not None:
            payload["seed"] = request.seed
        return payload

    @staticmethod
    def provider_failure(
        status: int, payload: dict, request_id: str | None
    ) -> BusinessException:
        error = payload.get("error") or {}
        code = str(error.get("code") or "") if isinstance(error, dict) else ""
        messages = {
            400: "腾讯视频请求参数不符合要求",
            401: "腾讯TokenHub API Key认证失败",
            402: "腾讯视频余额或额度不足",
            403: "腾讯视频模型未开通或无访问权限",
            429: "腾讯视频并发或额度限制已触发",
        }
        message = messages.get(status, "腾讯视频服务响应异常，已停止自动重复提交")
        if code in {"403004", "1101"}:
            message = "腾讯TokenHub账号欠费，请充值并在腾讯控制台重新启用视频服务后再试"
        elif code in {"401007", "401008", "1102"}:
            message = "腾讯视频无可用额度，请核对模型后付费开通状态或资源包"
        elif code == "1103":
            message = "腾讯视频模型未开通或无访问权限"
        elif code in {"1300", "1301", "content_filter"}:
            message = "腾讯视频内容审核未通过，请调整提示词或参考素材"
        return BusinessException(
            message,
            400 if status == 400 else 424,
            provider_error={
                "provider": "tencent_tokenhub",
                "status_code": status,
                "provider_error_code": code[:100],
                "provider_request_id": request_id,
            },
        )

    def _request(self, method: str, path: str, **kwargs) -> dict:
        endpoint, key = TencentImage.connection_config()
        try:
            response = requests.request(
                method,
                endpoint + path,
                headers={
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json",
                },
                timeout=(10, 120),
                allow_redirects=False,
                **kwargs,
            )
        except requests.RequestException:
            raise BusinessException(
                "腾讯视频连接异常或超时，已停止自动重复提交", 424
            ) from None
        try:
            payload = response.json()
            if not isinstance(payload, dict):
                raise ValueError()
        except ValueError:
            raise BusinessException("腾讯视频返回无效JSON响应", 424) from None
        terminal_task = (
            method == "GET"
            and payload.get("task_id")
            and payload.get("status") == "failed"
        )
        if response.status_code not in {200, 201, 202} or (
            payload.get("error") and not terminal_task
        ):
            raise self.provider_failure(
                response.status_code,
                payload,
                payload.get("request_id") or response.headers.get("x-request-id"),
            )
        return payload

    @classmethod
    def _path(cls, context: ProviderContext) -> str:
        path = cls.PATHS.get(context.model_code)
        if not path:
            raise BusinessException("不支持的腾讯视频模型", 400)
        return f"/v1/wand/{path}"

    def submit_job(
        self, request: VideoGenerateRequest, context: ProviderContext
    ) -> ProviderJobResponse:
        payload = self._request(
            "POST",
            self._path(context) + "/generation",
            json=self.build_payload(request, context),
        )
        task_id = payload.get("task_id")
        if not isinstance(task_id, str) or not task_id.strip():
            raise BusinessException("腾讯未返回视频任务ID，已停止自动重复提交", 424)
        return ProviderJobResponse(
            state="submitted",
            provider_task_id=task_id,
            poll_after_seconds=5,
            provider_state={
                "requested_duration": request.duration or 5,
                "image_count": len(request.images),
                "resolution": request.resolution
                or {
                    "tencent-minimax-h3": "2k",
                    "tencent-minimax-h3-max": "768p",
                    "hy-video-1-5": "720p",
                }[context.model_code],
                "provider_request_id": payload.get("request_id"),
            },
        )

    def poll_job(
        self, provider_task_id: str, provider_state: dict, context: ProviderContext
    ) -> ProviderJobResponse:
        payload = self._request(
            "GET", self._path(context) + "/tasks/" + quote(provider_task_id, safe="")
        )
        task = payload.get("task") if context.model_code != "hy-video-1-5" else payload
        if not isinstance(task, dict):
            raise BusinessException("腾讯视频返回无效任务响应", 424)
        returned_id = task.get("id") or task.get("task_id")
        if returned_id != provider_task_id:
            raise BusinessException("腾讯返回了不匹配的视频任务", 424)
        status = str(task.get("status") or "").lower()
        if status in {"queued", "running"}:
            return ProviderJobResponse(
                state="processing",
                provider_task_id=provider_task_id,
                poll_after_seconds=5,
                provider_state=provider_state,
            )
        if status in {"failed", "cancelled", "expired"}:
            error = task.get("error") or {}
            failure = self.provider_failure(
                422, {"error": error}, payload.get("request_id")
            )
            failure.provider_error.update(
                terminal_provider_error(
                    provider_task_id=provider_task_id,
                    provider_status=status,
                    provider_error_code=str(error.get("code") or ""),
                    provider_error_message=str(error.get("message") or ""),
                    provider_request_id=str(payload.get("request_id") or ""),
                )
            )
            failure.status_code = 422
            failure.code = 422
            raise failure
        if status != "succeeded":
            raise BusinessException("腾讯返回了未知视频任务状态", 424)
        videos = (
            [task.get("content")]
            if context.model_code != "hy-video-1-5"
            else task.get("videos")
        )
        if (
            not isinstance(videos, list)
            or not videos
            or any(
                not isinstance(video, dict)
                or not isinstance(video.get("url"), str)
                or urlparse(video["url"]).scheme not in {"http", "https"}
                or not urlparse(video["url"]).netloc
                for video in videos
            )
        ):
            raise terminal_provider_result_exception(
                provider_task_id=provider_task_id,
                provider_status=status,
                message="腾讯视频任务成功但未返回有效视频地址",
            )
        raw_usage = task.get("usage") or {}
        if not isinstance(raw_usage, dict):
            raise terminal_provider_result_exception(
                provider_task_id=provider_task_id,
                provider_status=status,
                message="腾讯返回无效视频用量",
            )
        try:
            duration = int(
                task.get("duration")
                or raw_usage.get("output_seconds")
                or provider_state.get("requested_duration")
                or 5
            )
            if duration <= 0:
                raise ValueError()
        except (TypeError, ValueError):
            raise terminal_provider_result_exception(
                provider_task_id=provider_task_id,
                provider_status=status,
                message="腾讯返回无效视频时长",
            ) from None
        result = VideoGenerateResponse(
            provider_name=context.provider_code,
            provider_task_id=provider_task_id,
            model=context.model_id,
            created=task.get("created_at") or task.get("created") or 0,
            videos=[{**video, "duration": duration} for video in videos],
            usage={
                "input_video_duration": raw_usage.get("input_seconds", 0),
                "output_video_duration": raw_usage.get("output_seconds") or duration,
                "image_count": raw_usage.get(
                    "input_image_count", provider_state.get("image_count", 0)
                ),
                **(payload.get("tokenhub_usage") or {}),
            },
            provider_metadata={
                "model_code": context.model_code,
                "task_status": status,
                "resolution": task.get("resolution")
                or provider_state.get("resolution"),
                "provider_request_id": payload.get("request_id"),
                "url_expires_in_seconds": 43200,
            },
        )
        return ProviderJobResponse(
            state="completed",
            provider_task_id=provider_task_id,
            provider_state=provider_state,
            result=result.model_dump(mode="json"),
        )

    def generate(
        self, request: VideoGenerateRequest, context: ProviderContext
    ) -> VideoGenerateResponse:
        job = self.submit_job(request, context)
        deadline = time.monotonic() + 1800
        while time.monotonic() < deadline:
            result = self.poll_job(job.provider_task_id, job.provider_state, context)
            if result.state == "completed":
                return VideoGenerateResponse.model_validate(result.result)
            time.sleep(result.poll_after_seconds)
        raise BusinessException("等待腾讯视频生成超时，请查询原任务", 504)


tencent_video = TencentVideo()
