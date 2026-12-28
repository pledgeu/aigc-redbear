"""WaveSpeed Grok video submission and durable polling (no automatic POST retry)."""

from urllib.parse import quote, urlparse

from applications.hidata_aiend.src.provider.wavespeed.ws_client import ws_client
from applications.hidata_aiend.src.schema.provider_schema import ProviderJobResponse
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateResponse
from applications.hidata_aiend.src.utils.exception import BusinessException


class WsGrokImagineVideo:
    MODEL_CODE = "ws-grok-video"

    @classmethod
    def build_request(cls, request, context):
        editing = context.model_code in {"ws-grok-video-edit", "ws-grok-video-extend"}
        v15 = context.model_code.startswith("ws-grok-video-1-5")
        if not (editing or v15 or context.model_code in {cls.MODEL_CODE, "ws-grok-video-reference"}):
            raise BusinessException("未注册的WaveSpeed Grok视频模型", 400)
        if (
            (request.videos and not editing)
            or request.audios
            or request.provider_options
            or any(
                getattr(request, field) is not None
                for field in (
                    "negative_prompt",
                    "fps",
                    "seed",
                    "guidance_scale",
                    "generate_audio",
                    "return_last_frame",
                )
            )
            or request.watermark
        ):
            raise BusinessException("WaveSpeed Grok视频不支持所选素材或高级参数", 400)
        if editing:
            if len(request.videos) != 1 or request.images or request.ratio is not None:
                raise BusinessException("视频编辑和延长需要一个源视频，画幅跟随原片", 400)
            params = {"video": request.videos[0], "prompt": request.prompt}
            if context.model_code.endswith("-extend"):
                if request.duration not in {None, 6, 10} or request.resolution is not None:
                    raise BusinessException("视频延长支持6秒或10秒", 400)
                params["duration"] = request.duration or 6
                operation = "video-extend"
            else:
                if request.duration is not None or request.resolution not in {None, "480p", "720p"}:
                    raise BusinessException("视频编辑沿用输入时长，支持480p或720p", 400)
                params["resolution"] = request.resolution or "480p"
                operation = "edit-video"
            return context.model_id.rstrip("/") + "/" + operation, params
        if context.model_code.endswith("-reference") and (not request.images or any(i.role != "reference_image" for i in request.images)):
            raise BusinessException("参考图生视频需要1至7张参考图片", 400)
        if v15 and (request.duration or 6) > 15:
            raise BusinessException("Grok Video 1.5 最长15秒", 400)
        if not v15 and request.duration not in {None, 6, 10}:
            raise BusinessException("WaveSpeed Grok视频仅支持6秒或10秒", 400)
        if request.resolution not in ({None, "480p", "720p", "1080p"} if v15 else {None, "480p", "720p"}):
            raise BusinessException("WaveSpeed Grok视频仅支持480p/720p", 400)
        if len(request.images) > 7 or any(
            i.role == "last_frame" or i.url.startswith("asset://")
            for i in request.images
        ):
            raise BusinessException(
                "WaveSpeed Grok视频不支持所选图片数量、尾帧或人像素材", 400
            )

        params = {
            "prompt": request.prompt,
            "duration": request.duration or 6,
            "resolution": request.resolution or "720p",
        }
        frames = [i for i in request.images if i.role == "first_frame"]
        if frames:
            if len(request.images) != 1:
                raise BusinessException("Grok视频首帧不能与其他参考图混用", 400)
            mode = "image-to-video"
            params["image"] = frames[0].url
        elif request.images:
            mode = "reference-to-video"
            if v15:
                if request.resolution == "1080p" or request.ratio not in {None, "16:9", "9:16", "1:1", "3:2", "2:3"}:
                    raise BusinessException("Grok 1.5 多图参考支持480p/720p及常规画幅", 400)
                params["aspect_ratio"] = request.ratio or "16:9"
            params["reference_images" if v15 else "images"] = [i.url for i in request.images]
        else:
            mode = "text-to-video"
            ratios = {None, "16:9", "9:16", "1:1"}
            if v15:
                ratios.update({"3:2", "2:3"})
            if request.ratio not in ratios:
                raise BusinessException("WaveSpeed Grok视频不支持所选比例", 400)
            params["aspect_ratio"] = request.ratio or "16:9"
        if request.images and request.ratio is not None and not (v15 and mode == "reference-to-video"):
            raise BusinessException("WaveSpeed Grok图生视频沿用输入图片比例", 400)
        return context.model_id.rstrip("/") + "/" + mode, params

    @staticmethod
    def _job(response, context, *, identifier=None, state=None):
        data = ws_client._unwrap_data(response)
        task_id = str(data.get("id") or "").strip()
        if not task_id or (identifier is not None and identifier != task_id):
            raise BusinessException("WaveSpeed Grok视频任务标识缺失或不匹配", 502)
        status = str(data.get("status") or "").lower()
        if status in ws_client.TERMINAL_FAILURE_STATUSES | {"deleted"}:
            from applications.hidata_aiend.src.utils.provider_terminal import terminal_provider_error
            raise BusinessException("WaveSpeed Grok视频任务失败", 422, provider_error=terminal_provider_error(
                provider_task_id=task_id, provider_status=status))
        if status == "completed":
            outputs = data.get("outputs")
            if (
                not isinstance(outputs, list)
                or len(outputs) != 1
                or not isinstance(outputs[0], str)
            ):
                raise BusinessException("WaveSpeed Grok视频结果无效", 502)
            url = urlparse(outputs[0])
            if url.scheme not in {"http", "https"} or not url.netloc:
                raise BusinessException("WaveSpeed Grok视频地址无效", 502)
            result = VideoGenerateResponse(
                provider_name=context.provider_code,
                provider_task_id=task_id,
                model=data.get("model") or context.model_id,
                videos=[{"url": outputs[0]}],
                usage=data.get("usage")
                if isinstance(data.get("usage"), dict)
                else None,
                provider_metadata={
                    "model_code": context.model_code,
                    "task_status": status,
                },
            )
            return ProviderJobResponse(
                state="completed",
                provider_task_id=task_id,
                provider_state=state or {},
                result=result.model_dump(mode="json"),
            )
        if status not in {"created", "queued", "pending", "processing"}:
            raise BusinessException("WaveSpeed Grok视频任务状态无效", 502)
        return ProviderJobResponse(
            state="processing" if identifier else "submitted",
            provider_task_id=task_id,
            poll_after_seconds=3,
            provider_state=state or {},
        )

    def submit_job(self, request, context):
        path, params = self.build_request(request, context)
        return self._job(ws_client.request("POST", path, json=params), context)

    def poll_job(self, provider_task_id, provider_state, context):
        response = ws_client.request(
            "GET", f"predictions/{quote(provider_task_id, safe='')}/result"
        )
        return self._job(
            response, context, identifier=provider_task_id, state=provider_state
        )

    def generate(self, request, context):
        path, params = self.build_request(request, context)
        job = self._job(ws_client.run(path, params, timeout=900), context)
        return VideoGenerateResponse.model_validate(job.result)


ws_grok_video = WsGrokImagineVideo()
