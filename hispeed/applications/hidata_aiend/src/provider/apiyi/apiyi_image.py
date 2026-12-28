"""APIYI Images/Gemini adapters. A paid POST is never retried automatically."""
from __future__ import annotations

import base64
import io
import logging
import time
from urllib.parse import quote, urlsplit
from uuid import uuid4

import httpx
import requests
from PIL import Image, ImageOps

from applications.hidata_aiend.src.config.env import get_env
from applications.hidata_aiend.src.provider.azure_openai.azure_image import AzureImage
from applications.hidata_aiend.src.provider.apiyi.sprite_sheet import animation_prompt, encode_sticker
from applications.hidata_aiend.src.schema.image_schema import IMAGE_26_CODES, ImageGenerateResponse
from applications.hidata_aiend.src.schema.provider_schema import ProviderJobResponse
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.media.subtitle_mask_service import download_public_media
from applications.hidata_backend.shared.media.errors import MediaProcessingError

from applications.hidata_aiend.src.provider.apiyi.image_errors import failure, has_image_data

logger = logging.getLogger(__name__)


class ApiyiImage:
    CONNECT_TIMEOUT = 10
    WRITE_TIMEOUT = 120
    READ_TIMEOUT = 600
    GPT_CODES = AzureImage.MODEL_CODES | IMAGE_26_CODES
    NANO_CODES = frozenset(
        f"{family}-{mode}"
        for family in ("nano-banana-2", "nano-banana-pro", "nano-banana-2-1")
        for mode in ("text-to-image", "image-edit")
    )

    @staticmethod
    def connection_config(key_env="APIYI_API_KEY"):
        endpoint = (get_env("APIYI_BASE_URL") or "https://api.apiyi.com").strip().rstrip("/")
        key = (get_env(key_env) or get_env("APIYI_API_KEY") or "").strip()
        parsed = urlsplit(endpoint)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.path
                or parsed.query or parsed.fragment or parsed.username or parsed.password):
            raise BusinessException("APIYI_BASE_URL需为HTTPS根地址", 424)
        if not key:
            raise BusinessException(f"请在服务端 {key_env} 中配置 API易令牌", 424, submission_rejected=True)
        return endpoint, key

    MAX_REFERENCE_BYTES = 20 * 1024 * 1024

    @classmethod
    def download_reference(cls, url):
        """Only explicitly trusted HTTPS storage hosts may use proxy DNS."""
        trusted_hosts = {
            host.strip().lower()
            for host in (get_env("APIYI_REFERENCE_HOSTS") or "").split(",")
            if host.strip()
        }
        try:
            parsed = urlsplit(url)
            trusted = (parsed.scheme == "https" and parsed.hostname in trusted_hosts
                       and parsed.port in (None, 443) and not parsed.username
                       and not parsed.password)
        except ValueError:
            trusted = False
        if not trusted:
            try:
                return download_public_media(url, max_bytes=cls.MAX_REFERENCE_BYTES,
                                             timeout_seconds=30, label="API易参考图片")
            except MediaProcessingError as exc:
                raise BusinessException(str(exc), exc.status_code) from None
        started = time.monotonic()
        try:
            # No provider credentials, cookies, or redirects on reference GETs.
            with requests.get(url, stream=True, timeout=(5, 10), allow_redirects=False) as response:
                if response.status_code != 200:
                    raise BusinessException("API易参考图片下载失败或发生重定向", 400)
                content = bytearray()
                for chunk in response.iter_content(65536):
                    if time.monotonic() - started > 30:
                        raise BusinessException("API易参考图片下载超时", 400)
                    content.extend(chunk)
                    if len(content) > cls.MAX_REFERENCE_BYTES:
                        raise BusinessException("API易参考图片超过20MB", 400)
                return bytes(content)
        except requests.RequestException:
            raise BusinessException("API易参考图片暂时无法下载", 400) from None

    @classmethod
    def reference(cls, url, index):
        content = cls.download_reference(url)
        try:
            with Image.open(io.BytesIO(content)) as image:
                if image.format == "MPO":
                    # Phone photos may store auxiliary images inside a JPEG/MPO.
                    # Use the primary photo with its displayed orientation.
                    image.seek(0)
                    with ImageOps.exif_transpose(image) as primary:
                        output = io.BytesIO()
                        primary.convert("RGB").save(
                            output, format="JPEG", quality=95,
                            icc_profile=image.info.get("icc_profile"),
                        )
                    content = output.getvalue()
                    if len(content) > cls.MAX_REFERENCE_BYTES:
                        raise ValueError("Converted reference exceeds size limit")
                    return f"reference-{index}.jpeg", content, "image/jpeg"
                if image.format not in {"PNG", "JPEG", "WEBP"} or getattr(image, "n_frames", 1) != 1:
                    raise ValueError("Unsupported image")
                mime = Image.MIME[image.format]
                extension = image.format.lower()
                image.verify()
        except (OSError, ValueError, Image.DecompressionBombError):
            raise BusinessException("API易参考图片需为有效单帧PNG、JPEG或WebP", 400) from None
        return f"reference-{index}.{extension}", content, mime

    def build_request(self, request, context):
        code = context.model_code
        gpt = code in self.GPT_CODES
        if not gpt and code not in self.NANO_CODES:
            raise BusinessException("API易图片模型未注册", 400)
        if code.endswith("-image-edit") != bool(request.images):
            raise BusinessException("图片编辑需要参考图，文生图不能携带参考图", 400)
        if request.max_images != 1:
            raise BusinessException("API易图片单次输出一张，请使用平台批量生成", 400)
        if request.negative_prompt or request.seed is not None or request.guidance_scale is not None or request.watermark:
            raise BusinessException("API易图片不支持反向提示词、seed、guidance_scale或水印", 400)
        if gpt:
            if request.provider_options:
                raise BusinessException("Image系列不支持额外Provider参数", 400)
            quality = request.quality or "medium"
            if quality not in {"low", "medium", "high", "auto"}:
                raise BusinessException("Image质量需为low、medium、high或auto", 400)
            try:
                size = AzureImage.resolve_size(request.size, None if request.ratio in {"auto", "adaptive"} else request.ratio)
            except (ValueError, ZeroDivisionError):
                raise BusinessException("图片尺寸或比例无效", 400) from None
            params = dict(model=context.model_id, prompt=request.prompt, n=1,
                          size=size, quality=quality, output_format=request.output_format)
            if request.output_format == "gif":
                params.update(prompt=animation_prompt(request.prompt), output_format="png")
        else:
            if request.quality is not None or request.size not in {None, "1k", "2k", "4k"}:
                raise BusinessException("Nano Banana支持1k/2k/4k，不支持quality", 400)
            options = request.provider_options
            if set(options) - {"enable_web_search", "enable_image_search"} or any(not isinstance(v, bool) for v in options.values()):
                raise BusinessException("Nano Banana搜索参数需为布尔值", 400)
            if any(options.values()):
                raise BusinessException("当前API易通道未开放搜索参数", 400)
            image_config = {"imageSize": (request.size or "1k").upper()}
            if request.ratio not in {None, "auto", "adaptive"}:
                if request.ratio not in {"1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9", "1:4", "4:1", "1:8", "8:1"}:
                    raise BusinessException("Nano Banana不支持该比例", 400)
                image_config["aspectRatio"] = request.ratio
            params = {"contents": [{"parts": [{"text": request.prompt}]}],
                      "generationConfig": {"responseModalities": ["TEXT", "IMAGE"], "imageConfig": image_config}}
        files = [self.reference(url, i) for i, url in enumerate(request.images)]
        if sum(len(file[1]) for file in files) > 100 * 1024 * 1024:
            raise BusinessException("API易参考图片总大小超过100MB", 400)
        if gpt:
            operation = "edits" if files else "generations"
            kwargs = {"data": params, "files": [("image[]", f) for f in files]} if files else {"json": params}
            return f"/v1/images/{operation}", kwargs
        for _, content, mime in files:
            params["contents"][0]["parts"].append({"inlineData": {"mimeType": mime, "data": base64.b64encode(content).decode()}})
        return f"/v1beta/models/{quote(context.model_id, safe='')}:generateContent", {"json": params}

    def generate(self, request, context):
        started = time.monotonic()
        try:
            endpoint, key = self.connection_config()
            path, kwargs = self.build_request(request, context)
        except BusinessException as exc:
            # Download/validation failed before any paid POST. A transient
            # reference failure must not leave the task in "submission unknown".
            exc.submission_rejected = True
            raise
        prepared = time.monotonic()
        timings = {"reference_prepare_ms": round((prepared - started) * 1000)}
        try:
            # requests' (connect, read) tuple also uses the short connect
            # budget while sending a multipart body. Large reference images
            # need a separate write timeout, not a longer generation timeout.
            with httpx.stream(
                "POST", endpoint + path,
                headers={"Authorization": f"Bearer {key}"},
                timeout=httpx.Timeout(connect=self.CONNECT_TIMEOUT, write=self.WRITE_TIMEOUT,
                                      read=self.READ_TIMEOUT, pool=self.CONNECT_TIMEOUT),
                follow_redirects=False, **kwargs,
            ) as response:
                received_headers = time.monotonic()
                timings["upstream_headers_ms"] = round((received_headers - prepared) * 1000)
                response.read()
                timings["response_body_ms"] = round((time.monotonic() - received_headers) * 1000)
        except (httpx.ConnectTimeout, httpx.ConnectError) as exc:
            logger.warning("APIYI transport failed before submission model=%s error_type=%s",
                           context.model_code, type(exc).__name__)
            raise BusinessException("API易连接未建立，请稍后重试", 424, submission_rejected=True) from None
        except httpx.RequestError as exc:
            logger.warning("APIYI transport outcome unknown model=%s error_type=%s",
                           context.model_code, type(exc).__name__)
            message = "API易图片传输异常或超时，已停止自动重复提交"
            if isinstance(exc, httpx.ReadTimeout):
                message = "API易等待响应超时，无法确认生成结果，已停止自动重复提交"
            elif isinstance(exc, httpx.WriteTimeout):
                message = "API易上传请求超时，无法确认是否受理，已停止自动重复提交"
            raise BusinessException(message, 424) from None
        timings["total_ms"] = round((time.monotonic() - started) * 1000)
        try:
            payload = response.json()
        except ValueError:
            raise failure(response, None, timings=timings) from None
        if response.status_code != 200 or (isinstance(payload, dict) and payload.get("error")):
            raise failure(response, payload, timings=timings)
        try:
            if not has_image_data(payload, context.model_code in self.GPT_CODES):
                # Only recognizable completed envelopes prove a no-image result.
                known = isinstance(payload, dict) and (
                    isinstance(payload.get("candidates"), list) or isinstance(payload.get("data"), list)
                    or any(isinstance(payload.get(k), dict) and payload[k] for k in ("promptFeedback", "prompt_feedback"))
                )
                raise failure(response, payload, fallback="PROVIDER_NO_IMAGE" if known else "PROVIDER_INVALID_RESPONSE", timings=timings)
            if context.model_code in self.GPT_CODES:
                images = [{"b64_json": item["b64_json"]} for item in payload["data"]]
                usage = payload.get("usage")
            else:
                images = []
                for candidate in payload.get("candidates", []):
                    for part in candidate.get("content", {}).get("parts", []):
                        data = part.get("inlineData") or part.get("inline_data")
                        if data and not part.get("thought"):
                            # Normalize actual Gemini output to the requested format.
                            raw = base64.b64decode(data["data"], validate=True)
                            with Image.open(io.BytesIO(raw)) as image:
                                output = io.BytesIO()
                                image.convert("RGB" if request.output_format == "jpeg" else "RGBA").save(output, format=request.output_format.upper())
                            images.append({"b64_json": base64.b64encode(output.getvalue()).decode()})
                usage = payload.get("usageMetadata")
            if len(images) != 1:
                raise ValueError("Unexpected output count")
            if request.output_format == "gif":
                sheet = base64.b64decode(images[0]["b64_json"], validate=True)
                animation, cover = encode_sticker(sheet)
                images = [
                    {"b64_json": base64.b64encode(content).decode("ascii"),
                     "output_format": fmt, "sticker_role": role}
                    for content, fmt, role in [(animation, "gif", "animation"), (cover, "png", "cover")]
                ]
            timings["total_ms"] = round((time.monotonic() - started) * 1000)
            logger.info("APIYI image completed model=%s timings=%s", context.model_code, timings)
            return ImageGenerateResponse(provider_name="apiyi", model=context.model_id,
                provider_request_id=response.headers.get("x-request-id"), images=images, usage=usage,
                provider_metadata={"model_code": context.model_code, "output_format": request.output_format,
                                   "timings": timings})
        except (AttributeError, KeyError, TypeError, ValueError, OSError, Image.DecompressionBombError):
            raise failure(response, payload, timings=timings) from None

    def submit_job(self, request, context):
        result = self.generate(request, context).model_dump(mode="json")
        return ProviderJobResponse(state="completed", provider_task_id=result.get("provider_request_id") or "sync-" + uuid4().hex, result=result)

    def poll_job(self, provider_task_id, provider_state, context):
        raise BusinessException("API易同步图片仅可恢复已保存结果，禁止自动重复提交", 503)


apiyi_image = ApiyiImage()
