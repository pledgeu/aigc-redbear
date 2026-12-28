"""Azure deployment-based Images API adapter (no automatic paid POST retries)."""

from __future__ import annotations

import io
import math
import re
import time
from urllib.parse import quote, urlsplit
from uuid import uuid4

import requests
from PIL import Image, UnidentifiedImageError

from applications.hidata_aiend.src.config.env import get_env
from applications.hidata_aiend.src.schema.image_schema import (
    ImageGenerateRequest,
    ImageGenerateResponse,
)
from applications.hidata_aiend.src.schema.provider_schema import (
    ProviderContext,
    ProviderJobResponse,
)
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.media.subtitle_mask_service import (
    download_public_media,
)


class AzureImage:
    MODEL_CODES = frozenset(
        {
            "gpt-image-2-text-to-image",
            "gpt-image-2-image-edit",
            "gpt-image-2-5-text-to-image",
            "gpt-image-2-5-image-edit",
        }
    )
    MAX_INPUT_BYTES = 50 * 1024 * 1024 - 1
    MAX_TOTAL_INPUT_BYTES = 100 * 1024 * 1024
    READ_TIMEOUT = 600

    @staticmethod
    def resolve_size(size: str | None, ratio: str | None) -> str:
        """Map UI resolution tiers to Azure's bounded, 16-pixel dimensions.

        Tiers use pixel budgets of 1/4/8 megapixels. A 4K 16:9 image is
        3840x2160; square 4K is 2880x2880 under Azure's total-pixel limit.
        """
        if size and re.fullmatch(r"\d+x\d+", size):
            width, height = map(int, size.split("x"))
            if ratio:
                rw, rh = map(int, ratio.split(":"))
                if abs(width / max(height, 1) - rw / rh) > 0.03:
                    raise BusinessException("Azure图片size与ratio不一致", 400)
        else:
            budgets = {"1k": 1024**2, "2k": 2048**2, "4k": 3840 * 2160}
            if size not in (None, *budgets):
                raise BusinessException("Azure图片size需为1k、2k、4k或宽x高", 400)
            if size is None and ratio is None:
                return "auto"
            rw, rh = map(int, (ratio or "1:1").split(":"))
            aspect = rw / rh
            if not 1 / 3 <= aspect <= 3:
                raise BusinessException("Azure图片比例必须在1:3到3:1之间", 400)
            pixels = min(budgets[size or "1k"], 3840**2 / max(aspect, 1 / aspect))
            width = max(16, math.floor(math.sqrt(pixels * aspect) / 16) * 16)
            height = max(16, math.floor(math.sqrt(pixels / aspect) / 16) * 16)
            # Independent rounding can push the extreme 1:3/3:1 ratios
            # outside Azure's limit. Shorten the long edge by whole steps.
            width = min(width, height * 3)
            height = min(height, width * 3)
        if (
            min(width, height) <= 0
            or max(width, height) > 3840
            or width % 16
            or height % 16
            or not 655360 <= width * height <= 8294400
            or not 1 / 3 <= width / height <= 3
        ):
            raise BusinessException(
                "Azure图片尺寸不符合16像素步长、3840边长或总像素限制", 400
            )
        return f"{width}x{height}"

    @classmethod
    def build_params(
        cls, request: ImageGenerateRequest, context: ProviderContext
    ) -> dict:
        model_code = context.model_code.removeprefix("azure-")
        if model_code not in cls.MODEL_CODES:
            raise BusinessException("Azure图片模型尚未注册", 400)
        editing = context.model_code.endswith("-image-edit")
        if editing != bool(request.images):
            raise BusinessException(
                "Azure图片编辑需要参考图片，文生图不能带参考图片", 400
            )
        if (
            request.negative_prompt is not None
            or request.seed is not None
            or request.guidance_scale is not None
            or request.watermark
            or request.provider_options
        ):
            raise BusinessException(
                "Azure图片不支持反向提示词、seed、guidance_scale、水印或额外Provider参数",
                400,
            )
        if request.max_images != 1:
            raise BusinessException("当前 Azure 图片通道单次输出一张图片", 400)
        is_25 = model_code.startswith("gpt-image-2-5-")
        quality = request.quality or ("medium" if is_25 else "high")
        if quality not in {"auto", "low", "medium", "high"}:
            raise BusinessException("Azure图片quality需为auto、low、medium或high", 400)
        if is_25 and quality != "medium":
            raise BusinessException("Image2.5当前产品入口仅开放medium质量", 400)
        return {
            "prompt": request.prompt,
            "n": 1,
            "size": cls.resolve_size(request.size, request.ratio),
            "quality": quality,
            "output_format": request.output_format,
        }

    @staticmethod
    def connection_config() -> tuple[str, str, str]:
        endpoint = (get_env("AZURE_OPENAI_ENDPOINT") or "").strip().rstrip("/")
        key = (get_env("AZURE_OPENAI_API_KEY") or "").strip()
        version = (
            get_env("AZURE_OPENAI_API_VERSION", "2025-04-01-preview") or ""
        ).strip()
        if not endpoint or not key or not version:
            raise BusinessException(
                "请配置AZURE_OPENAI_ENDPOINT、AZURE_OPENAI_API_KEY和AZURE_OPENAI_API_VERSION",
                424,
            )
        parsed = urlsplit(endpoint)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.path
            or parsed.query
            or parsed.fragment
            or parsed.username
            or parsed.password
        ):
            raise BusinessException(
                "AZURE_OPENAI_ENDPOINT需为HTTPS资源根地址，不要附加部署路径或查询参数",
                424,
            )
        return endpoint, key, version

    @classmethod
    def download_reference(cls, url: str) -> bytes:
        """Allow explicitly trusted storage hosts to work with proxy DNS.

        Arbitrary URLs still use DNS-pinned public-address validation. The
        operator allowlist uses exact HTTPS hostnames, TLS verification and
        no redirects; Azure credentials are never included in downloads.
        """
        trusted_hosts = {
            host.strip().lower()
            for host in (get_env("AZURE_OPENAI_REFERENCE_HOSTS") or "").split(",")
            if host.strip()
        }
        try:
            parsed = urlsplit(url)
            trusted = (
                parsed.scheme == "https"
                and parsed.hostname in trusted_hosts
                and parsed.username is None
                and parsed.password is None
                and parsed.port in (None, 443)
            )
        except ValueError:
            trusted = False
        if not trusted:
            return download_public_media(
                url,
                max_bytes=cls.MAX_INPUT_BYTES,
                timeout_seconds=30,
                label="Azure参考图片",
            )
        started = time.monotonic()
        try:
            with requests.get(
                url, stream=True, timeout=(5, 10), allow_redirects=False
            ) as response:
                if response.status_code != 200:
                    raise BusinessException(
                        "Azure参考图片下载失败，请检查链接是否过期或发生重定向", 400
                    )
                content = bytearray()
                for chunk in response.iter_content(65536):
                    if time.monotonic() - started > 30:
                        raise BusinessException("Azure参考图片下载超时", 400)
                    content.extend(chunk)
                    if len(content) > cls.MAX_INPUT_BYTES:
                        raise BusinessException("Azure参考图片超过50MB", 400)
                return bytes(content)
        except requests.RequestException:
            raise BusinessException("Azure参考图片暂时无法下载", 400) from None

    @classmethod
    def input_file(cls, url: str, index: int) -> tuple[str, bytes, str]:
        content = cls.download_reference(url)
        try:
            with Image.open(io.BytesIO(content)) as image:
                if (
                    image.format not in {"PNG", "JPEG", "WEBP"}
                    or getattr(image, "n_frames", 1) != 1
                ):
                    raise BusinessException("Azure参考图片需为单帧PNG、JPEG或WebP", 400)
                image.verify()
                image_format = image.format
            # Azure's documented multipart input is PNG/JPEG. Preserve WebP
            # references from the canvas losslessly as PNG, without resizing.
            if image_format == "WEBP":
                with Image.open(io.BytesIO(content)) as image:
                    converted = io.BytesIO()
                    image.save(converted, format="PNG")
                    content = converted.getvalue()
                image_format = "PNG"
            if len(content) > cls.MAX_INPUT_BYTES:
                raise BusinessException("Azure参考图片转换后超过50MB", 400)
        except (
            UnidentifiedImageError,
            OSError,
            ValueError,
            Image.DecompressionBombError,
        ) as exc:
            raise BusinessException("Azure参考图片无法解码", 400) from exc
        extension = "png" if image_format == "PNG" else "jpeg"
        return f"reference-{index}.{extension}", content, f"image/{extension}"

    def submit_job(self, request, context):
        result = self.generate(request, context).model_dump(mode="json")
        return ProviderJobResponse(
            state="completed",
            provider_task_id=result.get("provider_request_id") or "sync-" + uuid4().hex,
            result=result,
        )

    def poll_job(self, provider_task_id, provider_state, context):
        raise BusinessException(
            "Azure同步图片仅能恢复已保存结果，禁止自动重复提交", 503
        )

    def generate(
        self, request: ImageGenerateRequest, context: ProviderContext
    ) -> ImageGenerateResponse:
        params = self.build_params(request, context)
        endpoint, key, version = self.connection_config()
        operation = "edits" if request.images else "generations"
        url = f"{endpoint}/openai/deployments/{quote(context.model_id, safe='')}/images/{operation}"
        kwargs = {"json": params}
        if request.images:
            files = []
            total_bytes = 0
            for index, image_url in enumerate(request.images):
                entry = self.input_file(image_url, index)
                total_bytes += len(entry[1])
                if total_bytes > self.MAX_TOTAL_INPUT_BYTES:
                    raise BusinessException(
                        "Azure参考图片总大小超过100MB，请压缩后重试", 400
                    )
                files.append(("image[]", entry))
            kwargs = {"data": params, "files": files}
        try:
            # requests does not retry POSTs by default. Never resend an
            # ambiguous generation: the first call may already be billable.
            response = requests.post(
                url,
                params={"api-version": version},
                headers={"api-key": key},
                timeout=(10, self.READ_TIMEOUT),
                allow_redirects=False,
                **kwargs,
            )
        except requests.RequestException:
            raise BusinessException(
                "Azure图片请求连接异常或超时，已停止自动重复提交", 424
            ) from None
        request_id = response.headers.get("apim-request-id") or response.headers.get(
            "x-request-id"
        )
        if response.status_code != 200:
            # Keep an Azure error code for diagnostics without echoing raw
            # messages, prompts, signed URLs or authentication headers.
            try:
                error = response.json().get("error", {})
                raw_code = error.get("code") if isinstance(error, dict) else None
                error_code = (
                    raw_code
                    if isinstance(raw_code, str)
                    and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", raw_code)
                    else None
                )
            except (ValueError, AttributeError):
                error_code = None
            messages = {
                400: "Azure图片参数或内容审核未通过",
                401: "Azure API Key认证失败",
                403: "Azure资源无访问权限",
                404: "Azure部署或API版本不存在，请检查配置",
                429: "Azure图片配额或速率限制已触发，请稍后重试",
            }
            message = messages.get(
                response.status_code, "Azure图片服务响应异常，已停止自动重复提交"
            )
            if error_code == "EngineOverloaded":
                message = "Azure图片模型当前服务繁忙，请稍后重试"
            raise BusinessException(
                message,
                response.status_code if response.status_code in {400, 401, 402, 403, 404, 422, 429} else 424,
                submission_rejected=True,
                provider_error={
                    "provider": "azure_openai",
                    "status_code": response.status_code,
                    "provider_error_code": error_code,
                    "provider_request_id": request_id,
                },
            )
        try:
            payload = response.json()
            images = payload["data"]
            if not isinstance(images, list) or len(images) != request.max_images:
                raise ValueError("Unexpected image count")
            normalized = []
            for item in images:
                if (
                    not isinstance(item, dict)
                    or not isinstance(item.get("b64_json"), str)
                    or not item["b64_json"].strip()
                ):
                    raise ValueError("Missing image data")
                normalized.append({"b64_json": item["b64_json"]})
            return ImageGenerateResponse(
                provider_name="azure_openai",
                provider_request_id=request_id,
                model=context.model_id,
                created=int(payload.get("created") or 0),
                images=normalized,
                usage=payload.get("usage"),
                provider_metadata={
                    "model_code": context.model_code,
                    "size": params["size"],
                    "output_format": request.output_format,
                    "api_version": version,
                },
            )
        except (KeyError, TypeError, ValueError):
            raise BusinessException(
                "Azure未返回有效图片结果，已停止自动重复提交", 424
            ) from None


azure_image = AzureImage()
