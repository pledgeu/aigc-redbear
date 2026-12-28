"""API易 Grok Imagine. The group is selected by the token, not the model ID."""
import base64
import io
import re
import time

import httpx
from PIL import Image

from applications.hidata_aiend.src.provider.apiyi.apiyi_image import ApiyiImage
from applications.hidata_aiend.src.schema.image_schema import ImageGenerateResponse
from applications.hidata_aiend.src.schema.provider_schema import ProviderJobResponse
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateResponse
from applications.hidata_aiend.src.utils.exception import BusinessException

OFFICIAL = "GrokOfficial"
REVERSE = "Grok_imagine_Reverse"
BASE_RATIOS = {"16:9", "9:16", "1:1", "4:3", "3:4"}
OFFICIAL_RATIOS = BASE_RATIOS | {"3:2", "2:3"}
VIDEO_LIMIT = 64 * 1024 * 1024


def upstream(method, path, group, *, binary=False, **kwargs):
    key_name = "APIYI_GROK_REVERSE_KEY" if group == REVERSE else "APIYI_GROK_OFFICIAL_KEY"
    base, key = ApiyiImage.connection_config(key_name)
    try:
        with httpx.stream(method, base + path, headers={"Authorization": "Bearer " + key},
                          timeout=httpx.Timeout(600, connect=10, write=120), **kwargs) as response:
            if response.status_code >= 300:
                status = response.status_code
                rejected = status in {400, 401, 402, 403, 404, 415, 422, 429}
                if status == 503:
                    # A confirmed group/model rejection is safe to fail over; a generic
                    # gateway outage has an unknown submission outcome.
                    detail = response.read()[:4096].lower()
                    rejected = any(marker in detail for marker in (
                        b"model_service_unavailable", b"no available channel", b"model_not_found",
                        "无可用渠道".encode(), "没有可用渠道".encode(),
                    ))
                raise BusinessException(f"API易 Grok 返回 {status}，请检查 {group} 分组权限和参数",
                                        status if status < 500 else 424, submission_rejected=rejected)
            if binary:
                data = bytearray()
                for chunk in response.iter_bytes(65536):
                    if len(data) + len(chunk) > VIDEO_LIMIT:
                        raise BusinessException("API易视频超过64MB", 422)
                    data.extend(chunk)
                if data[4:8] != b"ftyp":
                    raise BusinessException("API易未返回有效 MP4", 502)
                return base64.b64encode(data).decode("ascii")
            response.read()
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError("Invalid object")
            return data
    except (httpx.ConnectTimeout, httpx.ConnectError):
        raise BusinessException("API易连接未建立", 424, submission_rejected=True) from None
    except (httpx.RequestError, ValueError):
        raise BusinessException("API易传输异常或响应无效", 502) from None


class GrokImage(ApiyiImage):
    def generate(self, request, context):
        reverse = bool(request.images)
        v2 = context.model_code == "grok-image-2-0"
        if reverse and (v2 or len(request.images) > 4):
            raise BusinessException("Grok 标准和 Quality 支持1至4张参考图", 400)
        if (request.provider_options or request.watermark or request.negative_prompt
                or request.seed is not None or request.guidance_scale is not None):
            raise BusinessException("Grok 图片不支持所选高级参数", 400)
        group = REVERSE if reverse else OFFICIAL
        if request.max_images > (10 if group == REVERSE else 1):
            raise BusinessException("生成张数超过所选 Grok 通道上限", 400)
        if request.quality is not None and not (v2 and request.quality in {"low", "medium"}):
            raise BusinessException("仅 Grok Image 2.0 支持 low 或 medium 画质", 400)
        params = dict(model=context.model_id, prompt=request.prompt, n=request.max_images,
                      response_format="b64_json")
        if request.quality:
            params["quality"] = request.quality
        if reverse:
            try:
                files = [("image[]", self.reference(url, i)) for i, url in enumerate(request.images)]
            except BusinessException as exc:
                exc.submission_rejected = True
                raise
            data = upstream("POST", "/v1/images/edits", group, data=params, files=files)
        else:
            ratios = BASE_RATIOS if group == REVERSE else OFFICIAL_RATIOS
            sizes = {"1k", "2k"} if group == REVERSE else {"1k", "1.5k", "2k"}
            if request.ratio not in ratios | {None} or request.size not in sizes | {None}:
                raise BusinessException("Grok 图片比例或分辨率不受支持", 400)
            params.update(resolution=request.size or "1k", aspect_ratio=request.ratio or "1:1")
            data = upstream("POST", "/v1/images/generations", group, json=params)
        try:
            if len(data["data"]) != request.max_images:
                raise ValueError("Result count mismatch")
            images = []
            for item in data["data"]:
                raw = base64.b64decode(item["b64_json"], validate=True)
                with Image.open(io.BytesIO(raw)) as image:
                    out = io.BytesIO()
                    image.convert("RGB" if request.output_format == "jpeg" else "RGBA").save(
                        out, format=request.output_format.upper())
                images.append({"b64_json": base64.b64encode(out.getvalue()).decode("ascii")})
        except (KeyError, TypeError, OSError, ValueError, Image.DecompressionBombError):
            raise BusinessException("API易 Grok 图片结果无效", 502) from None
        return ImageGenerateResponse(provider_name="apiyi", model=context.model_id, images=images,
                                     provider_metadata={"output_format": request.output_format})


class GrokVideo:
    @staticmethod
    def build_request(request, context):
        if (request.videos or request.audios or len(request.images) > 1
                or any(i.role != "first_frame" or i.url.startswith("asset://") for i in request.images)
                or request.watermark or request.provider_options
                or any(getattr(request, field) is not None for field in (
                    "negative_prompt", "fps", "seed", "guidance_scale", "return_last_frame", "generate_audio"))):
            raise BusinessException("API易 Grok 视频支持文字或单张首帧图片", 400)
        sizes = {"480p", "720p"} if context.model_code == "grok-video" else {"480p", "720p", "1080p"}
        if (request.duration or 8) > 15 or request.resolution not in sizes | {None} or request.ratio not in OFFICIAL_RATIOS | {None}:
            raise BusinessException("API易 Grok 视频时长、分辨率或比例不受支持", 400)
        params = dict(model=context.model_id, prompt=request.prompt, seconds=str(request.duration or 8),
                      resolution=request.resolution or "480p")
        if request.images:
            params["input_reference"] = request.images[0].url
        else:
            params["aspect_ratio"] = request.ratio or "16:9"
        return params

    def submit_job(self, request, context):
        data = upstream("POST", "/v1/videos", OFFICIAL, json=self.build_request(request, context))
        identifier = data.get("id")
        if not isinstance(identifier, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", identifier):
            raise BusinessException("API易未返回有效视频任务 ID", 502)
        return ProviderJobResponse("submitted", identifier, poll_after_seconds=8,
                                   provider_state={"submitted_at": time.time(), "duration": request.duration or 8})

    def poll_job(self, provider_task_id, provider_state, context):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", provider_task_id):
            raise BusinessException("API易视频任务 ID 无效", 422)
        if time.time() - provider_state.get("submitted_at", time.time()) > 900:
            raise BusinessException("API易 Grok 视频任务超过15分钟，请凭原任务 ID 核对", 422)
        path = "/v1/videos/" + provider_task_id
        data = upstream("GET", path, OFFICIAL)
        if data.get("id") != provider_task_id:
            raise BusinessException("API易视频任务 ID 不匹配", 502)
        status = data.get("status")
        if status in {"failed", "cancelled", "canceled", "expired"}:
            from applications.hidata_aiend.src.utils.provider_terminal import terminal_provider_error
            raise BusinessException("API易视频任务失败或被审核拦截", 422, provider_error=terminal_provider_error(
                provider_task_id=provider_task_id, provider_status=status))
        if data.get("error"):
            raise BusinessException("API易视频任务状态与审核或错误信息冲突，待核对", 502)
        if status in {"queued", "in_progress", "processing", "pending"}:
            return ProviderJobResponse("processing", provider_task_id, poll_after_seconds=8, provider_state=provider_state)
        if status != "completed":
            raise BusinessException("API易视频任务状态无效", 502)
        encoded = upstream("GET", path + "/content", OFFICIAL, binary=True)
        result = VideoGenerateResponse(provider_name="apiyi", provider_task_id=provider_task_id,
                                      model=context.model_id, videos=[{"b64_json": encoded, "mime_type": "video/mp4",
                                                                     "duration": data.get("seconds") or provider_state.get("duration")}])
        return ProviderJobResponse("completed", provider_task_id, result=result.model_dump(mode="json"))

    def generate(self, request, context):
        job = self.submit_job(request, context)
        deadline = time.monotonic() + 600
        while time.monotonic() < deadline:
            time.sleep(8)
            job = self.poll_job(job.provider_task_id, job.provider_state, context)
            if job.state == "completed":
                return VideoGenerateResponse.model_validate(job.result)
        raise BusinessException("等待 API易视频超时", 504)


grok_image = GrokImage()
grok_video = GrokVideo()
