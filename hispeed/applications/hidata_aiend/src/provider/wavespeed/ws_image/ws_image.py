from dataclasses import dataclass
from datetime import (
    UTC,
    datetime,
)
from typing import (
    Any,
    Literal,
)
from urllib.parse import urlparse

from applications.hidata_aiend.src.provider.wavespeed.ws_client import (
    ws_client,
)
from applications.hidata_aiend.src.schema.image_schema import (
    ImageGenerateRequest,
    ImageGenerateResponse,
)
from applications.hidata_aiend.src.schema.provider_schema import (
    ProviderContext,
    ProviderJobResponse,
)
from applications.hidata_aiend.src.utils.exception import (
    BusinessException,
)


@dataclass(
    frozen=True,
    slots=True,
)
class WsImageCapability:
    """
    WaveSpeed单个图片模型的能力定义
    """

    mode: Literal[
        "text_to_image",
        "image_edit",
    ]

    ratios: frozenset[str]

    resolutions: frozenset[str] | None

    qualities: frozenset[str] | None

    max_reference_images: int

    supports_search: bool = False
    output_formats: frozenset[str] = frozenset({"png", "jpeg"})


class WsImage:
    """
    WaveSpeed图片生成Provider。

    负责：
    - 校验具体模型能力
    - 转换统一请求
    - 调用WaveSpeed SDK
    - 归一化WaveSpeed响应
    """

    TASK_TIMEOUT_SECONDS = 600.0
    POLL_INTERVAL_SECONDS = 2.0

    STANDARD_RATIOS = frozenset(
        {
            "1:1",
            "3:2",
            "2:3",
            "3:4",
            "4:3",
            "4:5",
            "5:4",
            "9:16",
            "16:9",
            "21:9",
        }
    )

    EXTENDED_RATIOS = frozenset(
        {
            *STANDARD_RATIOS,
            "1:4",
            "4:1",
            "1:8",
            "8:1",
        }
    )

    GPT_25_RATIOS = STANDARD_RATIOS | {"1:2", "2:1", "1:3", "3:1", "9:21"}

    GPT_RESOLUTIONS = frozenset(
        {
            "1k",
            "2k",
            "4k",
        }
    )

    NANO_BANANA_TWO_RESOLUTIONS = frozenset(
        {
            "0.5k",
            "1k",
            "2k",
            "4k",
        }
    )

    NANO_BANANA_PRO_RESOLUTIONS = frozenset(
        {
            "1k",
            "2k",
            "4k",
        }
    )

    GPT_QUALITIES = frozenset(
        {
            "low",
            "medium",
            "high",
        }
    )

    PROVIDER_OPTION_KEYS = {
        "enable_web_search",
        "enable_image_search",
    }

    MODEL_CAPABILITIES = {
        "gpt-image-2-5-text-to-image": WsImageCapability(
            mode="text_to_image",
            ratios=GPT_25_RATIOS,
            resolutions=GPT_RESOLUTIONS,
            qualities=frozenset({"medium"}),
            max_reference_images=0,
            output_formats=frozenset({"png", "jpeg", "webp"}),
        ),
        "gpt-image-2-5-image-edit": WsImageCapability(
            mode="image_edit",
            ratios=GPT_25_RATIOS,
            resolutions=GPT_RESOLUTIONS,
            qualities=frozenset({"medium"}),
            max_reference_images=16,
            output_formats=frozenset({"png", "jpeg", "webp"}),
        ),
        "gpt-image-2-text-to-image": (
            WsImageCapability(
                mode="text_to_image",
                ratios=STANDARD_RATIOS,
                resolutions=GPT_RESOLUTIONS,
                qualities=GPT_QUALITIES,
                max_reference_images=0,
            )
        ),
        "gpt-image-2-image-edit": (
            WsImageCapability(
                mode="image_edit",
                ratios=STANDARD_RATIOS,
                resolutions=GPT_RESOLUTIONS,
                qualities=GPT_QUALITIES,
                max_reference_images=16,
            )
        ),
        "nano-banana-text-to-image": (
            WsImageCapability(
                mode="text_to_image",
                ratios=STANDARD_RATIOS,
                resolutions=None,
                qualities=None,
                max_reference_images=0,
            )
        ),
        "nano-banana-image-edit": (
            WsImageCapability(
                mode="image_edit",
                ratios=STANDARD_RATIOS,
                resolutions=None,
                qualities=None,
                max_reference_images=10,
            )
        ),
        "nano-banana-2-text-to-image": (
            WsImageCapability(
                mode="text_to_image",
                ratios=EXTENDED_RATIOS,
                resolutions=(NANO_BANANA_TWO_RESOLUTIONS),
                qualities=None,
                max_reference_images=0,
                supports_search=True,
            )
        ),
        "nano-banana-2-image-edit": (
            WsImageCapability(
                mode="image_edit",
                ratios=EXTENDED_RATIOS,
                resolutions=(NANO_BANANA_TWO_RESOLUTIONS),
                qualities=None,
                max_reference_images=14,
                supports_search=True,
            )
        ),
        "nano-banana-pro-text-to-image": (
            WsImageCapability(
                mode="text_to_image",
                ratios=STANDARD_RATIOS,
                resolutions=(NANO_BANANA_PRO_RESOLUTIONS),
                qualities=None,
                max_reference_images=0,
            )
        ),
        "nano-banana-pro-image-edit": (
            WsImageCapability(
                mode="image_edit",
                ratios=STANDARD_RATIOS,
                resolutions=(NANO_BANANA_PRO_RESOLUTIONS),
                qualities=None,
                max_reference_images=14,
            )
        ),
        "grok-2-image": (
            WsImageCapability(
                mode="text_to_image",
                ratios=frozenset(),
                resolutions=None,
                qualities=None,
                max_reference_images=0,
            )
        ),
    }

    def __init__(self):
        self.client = ws_client.get_wavespeed_client()

    @classmethod
    def _get_capability(cls, context: ProviderContext) -> WsImageCapability:
        """
        获取模型对应的WaveSpeed能力
        """
        capability = cls.MODEL_CAPABILITIES.get(context.model_code)

        if capability is None:
            raise RuntimeError(f"WaveSpeed图片模型能力未配置：{context.model_code}")

        return capability

    @classmethod
    def _get_provider_options(
        cls, request: ImageGenerateRequest, capability: WsImageCapability
    ) -> dict[str, Any]:
        """
        校验WaveSpeed特有参数
        """
        provider_options = dict(request.provider_options or {})

        unsupported_keys = set(provider_options) - cls.PROVIDER_OPTION_KEYS

        if unsupported_keys:
            field_names = ", ".join(sorted(unsupported_keys))

            raise BusinessException(
                message=(f"WaveSpeed不支持以下Provider参数：{field_names}"),
                status_code=400,
            )

        if provider_options and not capability.supports_search:
            raise BusinessException(
                message=("当前WaveSpeed模型不支持搜索增强参数"), status_code=400
            )

        for field_name in (
            "enable_web_search",
            "enable_image_search",
        ):
            value = provider_options.get(field_name)

            if value is not None and not isinstance(value, bool):
                raise BusinessException(
                    message=(f"{field_name}必须是布尔值"), status_code=400
                )

        return provider_options

    @classmethod
    def _validate_request(
        cls, request: ImageGenerateRequest, capability: WsImageCapability
    ) -> dict[str, Any]:
        """
        按具体WaveSpeed模型校验统一请求
        """
        if request.negative_prompt is not None:
            raise BusinessException(
                message=("当前WaveSpeed图片模型不支持negative_prompt"), status_code=400
            )

        if request.seed is not None:
            raise BusinessException(
                message=("当前WaveSpeed图片模型不支持seed"), status_code=400
            )

        if request.guidance_scale is not None:
            raise BusinessException(
                message=("当前WaveSpeed图片模型不支持guidance_scale"), status_code=400
            )

        if request.watermark:
            raise BusinessException(
                message=("当前WaveSpeed图片模型不支持watermark"), status_code=400
            )

        if request.max_images != 1:
            raise BusinessException(
                message=("当前注册的WaveSpeed模型均为单图输出接口，max_images只能为1"),
                status_code=400,
            )

        if request.output_format not in capability.output_formats:
            raise BusinessException(
                message=f"当前WaveSpeed模型仅支持{', '.join(sorted(capability.output_formats))}格式",
                status_code=400,
            )

        if capability.mode == "text_to_image":
            if request.images:
                raise BusinessException(
                    message=("文生图模型不接受参考图片"), status_code=400
                )

        elif capability.mode == "image_edit":
            if not request.images:
                raise BusinessException(
                    message=("图片编辑模型必须提供至少一张参考图片"), status_code=400
                )

            if len(request.images) > capability.max_reference_images:
                raise BusinessException(
                    message=(
                        "当前图片编辑模型最多支持"
                        f"{capability.max_reference_images}"
                        "张参考图片"
                    ),
                    status_code=400,
                )

        if request.ratio is not None and not capability.ratios:
            raise BusinessException(
                message="当前WaveSpeed模型不支持ratio参数", status_code=400
            )

        if request.ratio is not None and request.ratio not in capability.ratios:
            supported_ratios = ", ".join(sorted(capability.ratios))

            raise BusinessException(
                message=(
                    "当前WaveSpeed模型不支持"
                    f"比例{request.ratio}；"
                    "支持的比例为："
                    f"{supported_ratios}"
                ),
                status_code=400,
            )

        if request.size is not None:
            if capability.resolutions is None:
                raise BusinessException(
                    message=("当前WaveSpeed模型不支持设置resolution"), status_code=400
                )

            if request.size not in capability.resolutions:
                supported_sizes = ", ".join(sorted(capability.resolutions))

                raise BusinessException(
                    message=(
                        "当前WaveSpeed模型"
                        f"不支持分辨率{request.size}；"
                        "支持的分辨率为："
                        f"{supported_sizes}"
                    ),
                    status_code=400,
                )

        if request.quality is not None:
            if capability.qualities is None:
                raise BusinessException(
                    message=("当前WaveSpeed模型不支持quality参数"), status_code=400
                )

            if request.quality not in capability.qualities:
                supported_qualities = ", ".join(sorted(capability.qualities))

                raise BusinessException(
                    message=(
                        "当前WaveSpeed模型"
                        f"不支持质量级别"
                        f"{request.quality}；"
                        "支持的质量级别为："
                        f"{supported_qualities}"
                    ),
                    status_code=400,
                )

        return cls._get_provider_options(request=request, capability=capability)

    @classmethod
    def _build_request_params(
        cls, request: ImageGenerateRequest, context: ProviderContext
    ) -> dict[str, Any]:
        """
        构造WaveSpeed官方请求参数
        """
        from applications.hidata_aiend.src.provider.wavespeed.ws_image.image_tools import (
            IMAGE_TOOL_MODELS,
            build_image_tool_params,
        )

        from applications.hidata_aiend.src.provider.wavespeed.ws_image.ws_midjourney import WsMidjourneyT2I, WsMidjourneyStyle
        from applications.hidata_aiend.src.provider.wavespeed.ws_image.ws_nano_banana_21_t2i import WsNanoBanana21T2I
        from applications.hidata_aiend.src.provider.wavespeed.ws_image.ws_nano_banana_21_edit import WsNanoBanana21Edit
        from applications.hidata_aiend.src.provider.wavespeed.ws_image.ws_muse_image import WsMuseImageT2I, WsMuseImageEdit
        builders = {handler.model_code: handler for handler in (WsMidjourneyT2I, WsMidjourneyStyle, WsNanoBanana21T2I, WsNanoBanana21Edit, WsMuseImageT2I, WsMuseImageEdit)}
        if context.model_code in builders:
            return builders[context.model_code].build_params(request, context)
        if context.model_code in IMAGE_TOOL_MODELS:
            return build_image_tool_params(request, context)
        capability = cls._get_capability(context)

        provider_options = cls._validate_request(request=request, capability=capability)

        if context.model_code == "grok-2-image":
            return {
                "prompt": request.prompt,
                "num_images": 1,
                "enable_base64_output": False,
            }

        params: dict[str, Any] = {
            "prompt": request.prompt,
            "output_format": (request.output_format),
            "enable_base64_output": False,
        }

        if request.images:
            params["images"] = request.images

        if request.ratio is not None:
            params["aspect_ratio"] = request.ratio

        if request.size is not None:
            params["resolution"] = request.size

        if request.quality is not None:
            params["quality"] = request.quality
        if context.model_code in {
            "gpt-image-2-5-text-to-image",
            "gpt-image-2-5-image-edit",
        }:
            params["quality"] = "medium"

        for field_name in (
            "enable_web_search",
            "enable_image_search",
        ):
            value = provider_options.get(field_name)

            if value is not None:
                params[field_name] = value

        return params

    @staticmethod
    def _parse_created(value: Any) -> int:
        """
        将供应商创建时间转换成Unix时间戳
        """
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value

        if isinstance(value, float) and value >= 0:
            return int(value)

        if isinstance(value, str):
            normalized_value = value.strip().replace("Z", "+00:00")

            if not normalized_value:
                return 0

            try:
                created_at = datetime.fromisoformat(normalized_value)

                if created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=UTC)

                timestamp = int(created_at.timestamp())

                return max(timestamp, 0)

            except ValueError:
                return 0

        return 0

    @staticmethod
    def _normalize_identifier(value: Any) -> str | None:
        """
        标准化供应商ID
        """
        if value is None:
            return None

        normalized_value = str(value).strip()

        return normalized_value or None

    @classmethod
    def _build_response(
        cls, response: Any, context: ProviderContext
    ) -> ImageGenerateResponse:
        """
        将WaveSpeed响应转换成统一响应
        """
        if not isinstance(response, dict):
            raise BusinessException(
                message=("WaveSpeed图片响应格式不正确"), status_code=502
            )

        nested_data = response.get("data")

        payload = nested_data if isinstance(nested_data, dict) else response

        outputs = payload.get("outputs")

        if not isinstance(outputs, list) or not outputs:
            raise BusinessException(
                message=("WaveSpeed未返回图片结果"), status_code=502
            )

        images: list[dict[str, Any]] = []

        for output in outputs:
            if not isinstance(output, str):
                raise BusinessException(
                    message=("WaveSpeed图片结果格式不正确"), status_code=502
                )

            output_url = output.strip()

            parsed_url = urlparse(output_url)

            if (
                not output_url
                or parsed_url.scheme
                not in {
                    "http",
                    "https",
                }
                or not parsed_url.netloc
            ):
                raise BusinessException(
                    message=("WaveSpeed返回了无效的图片地址"), status_code=502
                )

            images.append(
                {
                    "url": output_url,
                }
            )

        provider_request_id = cls._normalize_identifier(response.get("request_id"))

        provider_task_id = cls._normalize_identifier(
            payload.get("id") or payload.get("task_id") or payload.get("prediction_id")
        )

        usage = payload.get("usage")

        if not isinstance(usage, dict):
            usage = None

        response_model = payload.get("model")

        if not isinstance(response_model, str) or not response_model.strip():
            response_model = context.model_id
        else:
            response_model = response_model.strip()

        provider_metadata: dict[
            str,
            Any,
        ] = {
            "model_code": (context.model_code),
            "output_count": len(images),
        }

        status = payload.get("status")

        if isinstance(status, str) and status.strip():
            provider_metadata["status"] = status.strip()

        timings = payload.get("timings")

        if isinstance(timings, dict):
            provider_metadata["timings"] = timings

        created = cls._parse_created(
            payload.get("created_at") or payload.get("created")
        )

        return ImageGenerateResponse(
            provider_name=(context.provider_code),
            provider_request_id=(provider_request_id),
            provider_task_id=(provider_task_id),
            model=response_model,
            created=created,
            images=images,
            usage=usage,
            provider_metadata=(provider_metadata),
        )

    @staticmethod
    def _upscale_state(params, request, context):
        if context.model_code != "ws-image-upscale":
            return {}
        import base64
        from applications.hidata_aiend.src.service.image_upscale import image_dimensions
        dimensions = image_dimensions(base64.b64decode(params["image"].split(",", 1)[1], validate=True))
        return {"source_url": request.images[0], "source_dimensions": list(dimensions),
            "target_resolution": params["target_resolution"]}

    @classmethod
    def _finish_response(cls, response, context, state):
        result = cls._build_response(response, context)
        if context.model_code != "ws-image-upscale":
            return result
        import base64
        from applications.hidata_backend.shared.media.subtitle_mask_service import download_public_media
        from applications.hidata_aiend.src.service.image_upscale import validate_upscale, constrain_upscale_to_source
        dimensions = state.get("source_dimensions")
        if not isinstance(dimensions, list) or len(dimensions) != 2:
            raise BusinessException("超分任务缺少原图尺寸，无法验证输出", 502)
        source = download_public_media(state["source_url"], max_bytes=40 * 1024 * 1024, timeout_seconds=30, label="超分原图")
        source_url = "data:image/png;base64," + base64.b64encode(source).decode()
        images = []
        for item in result.images:
            raw = download_public_media(item["url"], max_bytes=96 * 1024 * 1024, timeout_seconds=60, label="超分结果")
            width, height = validate_upscale(raw, tuple(dimensions), target_resolution=state["target_resolution"])
            raw, constrained = constrain_upscale_to_source(raw, source_url)
            images.append({"b64_json": base64.b64encode(raw).decode(), "content_type": "image/png", "width": width, "height": height})
        return result.model_copy(update={"images": images})

    def _prepare_submission(self, request, context):
        params = self._build_request_params(request, context)
        if context.model_code == "midjourney-image-edit":
            from applications.hidata_aiend.src.provider.wavespeed.ws_image.ws_midjourney import prepare_style_reference
            params = prepare_style_reference(params, self.client)
        return params

    def submit_job(
        self, request: ImageGenerateRequest, context: ProviderContext
    ) -> ProviderJobResponse:
        params = self._prepare_submission(request, context)
        state = self._upscale_state(params, request, context)
        response = self.client.request("POST", context.model_id, json=params)
        data = self.client._unwrap_data(response)
        task_id = str(data.get("id") or "").strip()
        if not task_id:
            raise BusinessException("WaveSpeed未返回任务ID", 502)
        if str(data.get("status") or "").lower() == "completed":
            return ProviderJobResponse(
                state="completed",
                provider_task_id=task_id,
                result=self._finish_response(response, context, state).model_dump(),
            )
        return ProviderJobResponse(
            state="submitted", provider_task_id=task_id, poll_after_seconds=3, provider_state=state
        )

    def poll_job(
        self,
        provider_task_id: str,
        provider_state: dict[str, Any],
        context: ProviderContext,
    ) -> ProviderJobResponse:
        from urllib.parse import quote

        response = self.client.request(
            "GET", f"predictions/{quote(provider_task_id, safe='')}/result"
        )
        data = self.client._unwrap_data(response)
        if str(data.get("id") or "") != provider_task_id:
            raise BusinessException("WaveSpeed返回了不匹配的任务", 502)
        status = str(data.get("status") or "").strip().lower()
        if status in self.client.TERMINAL_FAILURE_STATUSES:
            from applications.hidata_aiend.src.utils.provider_terminal import terminal_provider_error
            raise BusinessException("WaveSpeed图片任务失败", 422, provider_error=terminal_provider_error(
                provider_task_id=provider_task_id, provider_status=status))
        if status == "completed":
            return ProviderJobResponse(
                state="completed",
                provider_task_id=provider_task_id,
                result=self._finish_response(response, context, provider_state).model_dump(),
            )
        if status not in {"created", "queued", "pending", "processing"}:
            raise BusinessException("WaveSpeed返回未知任务状态", 502)
        return ProviderJobResponse(
            state="processing",
            provider_task_id=provider_task_id,
            poll_after_seconds=3,
            provider_state=provider_state,
        )

    def generate(
        self, request: ImageGenerateRequest, context: ProviderContext
    ) -> ImageGenerateResponse:
        """
        调用WaveSpeed生成图片
        """
        params = self._prepare_submission(request, context)

        response = self.client.run(
            context.model_id,
            params,
            timeout=self.TASK_TIMEOUT_SECONDS,
            poll_interval=self.POLL_INTERVAL_SECONDS,
        )

        return self._finish_response(response, context, self._upscale_state(params, request, context))


ws_image = WsImage()
