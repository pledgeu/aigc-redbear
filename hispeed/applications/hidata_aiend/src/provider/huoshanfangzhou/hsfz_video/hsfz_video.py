import time
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlparse

from loguru import logger
from volcenginesdkarkruntime._exceptions import (
    ArkAPIConnectionError,
    ArkAPIError,
    ArkAPIStatusError,
    ArkAPITimeoutError,
    ArkError,
    ArkRateLimitError,
)

from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_client import (
    hsfz_client,
)
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_video.hsfz_seedance_2_0 import (
    HsfzSeedance20,
)
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_video.hsfz_seedance_2_0_fast import (
    HsfzSeedance20Fast,
)
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_video.hsfz_seedance_2_0_mini import (
    HsfzSeedance20Mini,
)
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_video.hsfz_seedance_2_5 import (
    HsfzSeedance25,
)
from applications.hidata_aiend.src.schema.provider_schema import (
    ProviderContext,
    ProviderJobResponse,
)
from applications.hidata_aiend.src.schema.video_schema import (
    VideoGenerateRequest,
    VideoGenerateResponse,
)
from applications.hidata_aiend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_aiend.src.utils.provider_availability import PRE_SEND_ERRORS, unavailable_before_send, video_request_timeout
from applications.hidata_aiend.src.utils.provider_terminal import provider_failure_fields, terminal_provider_error


class HsfzVideo:
    """
    火山方舟视频生成Provider。

    负责：
    - 校验Seedance视频模型能力
    - 转换统一视频请求
    - 提交火山方舟异步任务
    - 轮询任务最终状态
    - 转换成统一视频响应
    """

    TASK_TIMEOUT_SECONDS = 1800.0
    POLL_INTERVAL_SECONDS = 5.0

    ACTIVE_STATUSES = {
        "queued",
        "pending",
        "created",
        "running",
        "processing",
    }

    FAILED_STATUSES = {
        "failed",
        "cancelled",
        "expired",
    }

    SUPPORTED_RATIOS = {
        "adaptive",
        "16:9",
        "4:3",
        "1:1",
        "3:4",
        "9:16",
        "21:9",
    }

    SUPPORTED_RESOLUTIONS = {
        "480p",
        "720p",
        "1080p",
    }

    MODEL_HANDLERS = {
        HsfzSeedance20.model_code: HsfzSeedance20,
        HsfzSeedance20Fast.model_code: HsfzSeedance20Fast,
        HsfzSeedance20Mini.model_code: HsfzSeedance20Mini,
        HsfzSeedance25.model_code: HsfzSeedance25,
    }

    PROVIDER_OPTION_KEYS = {
        "web_search",
        "safety_identifier",
        "service_tier",
        "execution_expires_after",
        "priority",
        "draft",
        "camera_fixed",
        "frames",
        "callback_url",
    }

    def __init__(self):
        # 付费任务提交客户端：
        # 禁止自动重试
        self.client = hsfz_client.get_ark_client()

        # 任务状态查询客户端：
        # GET请求允许安全重试
        self.query_client = hsfz_client.get_ark_query_client()

    @staticmethod
    def _dump_object(value: Any) -> dict[str, Any] | None:
        """
        将SDK对象转换成普通字典
        """
        if isinstance(value, dict):
            return dict(value)

        model_dump = getattr(value, "model_dump", None)

        if callable(model_dump):
            result = model_dump(exclude_none=True)

            if isinstance(result, dict):
                return result

        return None

    @staticmethod
    def _normalize_identifier(value: Any) -> str | None:
        """
        标准化供应商ID
        """
        if value is None:
            return None

        value = str(value).strip()

        return value or None

    @staticmethod
    def _normalize_timestamp(value: Any) -> int:
        """
        标准化供应商Unix时间戳
        """
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value

        if isinstance(value, float) and value >= 0:
            return int(value)

        return 0

    @classmethod
    def _get_provider_options(cls, request: VideoGenerateRequest) -> dict[str, Any]:
        """
        校验并取得火山方舟特有参数
        """
        provider_options = dict(request.provider_options or {})

        unsupported_keys = set(provider_options) - cls.PROVIDER_OPTION_KEYS

        if unsupported_keys:
            field_names = ", ".join(sorted(unsupported_keys))

            raise BusinessException(
                message=(f"火山方舟不支持以下Provider参数：{field_names}"),
                status_code=400,
            )

        for field_name in (
            "web_search",
            "draft",
            "camera_fixed",
        ):
            value = provider_options.get(field_name)

            if value is not None and not isinstance(value, bool):
                raise BusinessException(
                    message=(f"{field_name}必须是布尔值"), status_code=400
                )

        safety_identifier = provider_options.get("safety_identifier")

        if safety_identifier is not None:
            if not isinstance(safety_identifier, str) or not safety_identifier.strip():
                raise BusinessException(
                    message=("safety_identifier必须是非空字符串"), status_code=400
                )

            if len(safety_identifier.strip()) > 200:
                raise BusinessException(
                    message=("safety_identifier过长"), status_code=400
                )

        service_tier = provider_options.get("service_tier")

        if service_tier is not None:
            if not isinstance(service_tier, str) or not service_tier.strip():
                raise BusinessException(
                    message=("service_tier必须是非空字符串"), status_code=400
                )

            if len(service_tier.strip()) > 50:
                raise BusinessException(message="service_tier过长", status_code=400)

        callback_url = provider_options.get("callback_url")

        if callback_url is not None:
            parsed_callback_url = (
                urlparse(callback_url) if isinstance(callback_url, str) else None
            )

            if (
                parsed_callback_url is None
                or parsed_callback_url.scheme not in {"http", "https"}
                or not parsed_callback_url.netloc
            ):
                raise BusinessException(
                    message=("callback_url必须是有效的HTTP或HTTPS地址"), status_code=400
                )

        for field_name in (
            "execution_expires_after",
            "priority",
            "frames",
        ):
            value = provider_options.get(field_name)

            if value is None:
                continue

            if not isinstance(value, int) or isinstance(value, bool):
                raise BusinessException(
                    message=(f"{field_name}必须是整数"), status_code=400
                )

        execution_expires_after = provider_options.get("execution_expires_after")

        if execution_expires_after is not None and execution_expires_after <= 0:
            raise BusinessException(
                message=("execution_expires_after必须大于0"), status_code=400
            )

        frames = provider_options.get("frames")

        if frames is not None and frames <= 0:
            raise BusinessException(message="frames必须大于0", status_code=400)

        return provider_options

    @classmethod
    def _validate_materials(
        cls,
        request: VideoGenerateRequest,
        provider_options: dict[
            str,
            Any,
        ],
    ) -> None:
        """
        校验Seedance素材数量和组合
        """
        images = request.images

        first_frame_count = sum(image.role == "first_frame" for image in images)

        last_frame_count = sum(image.role == "last_frame" for image in images)

        reference_image_count = sum(image.role == "reference_image" for image in images)

        if len(images) > 9:
            raise BusinessException(
                message=("火山方舟Seedance最多支持9张图片"), status_code=400
            )

        if len(request.videos) > 3:
            raise BusinessException(
                message=("火山方舟Seedance最多支持3个参考视频"), status_code=400
            )

        if len(request.audios) > 3:
            raise BusinessException(
                message=("火山方舟Seedance最多支持3个参考音频"), status_code=400
            )

        material_count = len(images) + len(request.videos) + len(request.audios)

        if material_count > 12:
            raise BusinessException(
                message=("火山方舟Seedance单次最多支持12个参考素材"), status_code=400
            )

        if first_frame_count > 1:
            raise BusinessException(message="首帧图片最多只能传入一张", status_code=400)

        if last_frame_count > 1:
            raise BusinessException(message="尾帧图片最多只能传入一张", status_code=400)

        if last_frame_count and not first_frame_count:
            raise BusinessException(
                message=("传入尾帧图片时，必须同时传入首帧图片"), status_code=400
            )

        has_frame_control = first_frame_count > 0 or last_frame_count > 0

        if has_frame_control and (
            reference_image_count > 0 or request.videos or request.audios
        ):
            raise BusinessException(
                message=("首尾帧控制不能与普通参考图片、参考视频或参考音频混用"),
                status_code=400,
            )

        if request.audios and not (request.images or request.videos):
            raise BusinessException(
                message=("参考音频不能单独使用，必须同时提供图片或视频素材"),
                status_code=400,
            )

        web_search = provider_options.get("web_search")

        if web_search and material_count > 0:
            raise BusinessException(
                message=("火山方舟联网搜索仅支持纯文本生成"), status_code=400
            )

    @classmethod
    def _validate_request(cls, request: VideoGenerateRequest) -> dict[str, Any]:
        """
        校验火山方舟视频生成参数
        """
        provider_options = cls._get_provider_options(request)

        cls._validate_materials(request=request, provider_options=provider_options)

        if (
            request.resolution is not None
            and request.resolution not in cls.SUPPORTED_RESOLUTIONS
        ):
            supported_values = ", ".join(sorted(cls.SUPPORTED_RESOLUTIONS))

            raise BusinessException(
                message=(
                    "火山方舟不支持分辨率"
                    f"{request.resolution}；"
                    "支持的分辨率为："
                    f"{supported_values}"
                ),
                status_code=400,
            )

        if request.ratio is not None and request.ratio not in cls.SUPPORTED_RATIOS:
            supported_values = ", ".join(sorted(cls.SUPPORTED_RATIOS))

            raise BusinessException(
                message=(
                    "火山方舟不支持宽高比"
                    f"{request.ratio}；"
                    "支持的宽高比为："
                    f"{supported_values}"
                ),
                status_code=400,
            )

        if request.duration is not None and not (4 <= request.duration <= 15):
            raise BusinessException(
                message=("火山方舟视频时长必须在4到15秒之间"), status_code=400
            )

        if request.fps is not None:
            raise BusinessException(
                message=("火山方舟当前不支持通用fps参数"), status_code=400
            )

        if request.guidance_scale is not None:
            raise BusinessException(
                message=("火山方舟当前不支持通用guidance_scale参数"), status_code=400
            )

        frames = provider_options.get("frames")

        if frames is not None and request.duration is not None:
            raise BusinessException(
                message=("duration和frames不能同时设置"), status_code=400
            )

        return provider_options

    @staticmethod
    def _build_prompt(request: VideoGenerateRequest) -> str:
        """
        构造最终视频提示词
        """
        prompt_parts = [request.prompt]

        if request.negative_prompt:
            prompt_parts.append(f"需要避免的内容：{request.negative_prompt}")

        return "\n".join(prompt_parts)

    @classmethod
    def _build_content(cls, request: VideoGenerateRequest) -> list[dict[str, Any]]:
        """
        构造火山方舟多模态content
        """
        content: list[dict[str, Any]] = [
            {
                "type": "text",
                "text": cls._build_prompt(request),
            }
        ]

        for image in request.images:
            content.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": image.url,
                    },
                    "role": image.role,
                }
            )

        for video_url in request.videos:
            content.append(
                {
                    "type": "video_url",
                    "video_url": {
                        "url": video_url,
                    },
                    "role": "reference_video",
                }
            )

        for audio_url in request.audios:
            content.append(
                {
                    "type": "audio_url",
                    "audio_url": {
                        "url": audio_url,
                    },
                    "role": "reference_audio",
                }
            )

        return content

    @classmethod
    def _build_request_params(
        cls, request: VideoGenerateRequest, context: ProviderContext
    ) -> dict[str, Any]:
        """
        由具体模型处理器校验并构造官方视频请求参数。
        """
        handler = cls.MODEL_HANDLERS.get(context.model_code)

        if handler is None:
            raise BusinessException(
                message=f"火山方舟不支持视频模型：{context.model_code}",
                status_code=400,
            )

        return handler.build_params(request, context)

    @classmethod
    def _build_response(
        cls, response: Any, context: ProviderContext, task_id: str, submit_response: Any
    ) -> VideoGenerateResponse:
        """
        将火山方舟最终任务响应
        转换成统一响应
        """
        content = getattr(response, "content", None)

        video_url = getattr(content, "video_url", None)

        file_url = getattr(content, "file_url", None)

        last_frame_url = getattr(content, "last_frame_url", None)

        final_video_url = None

        for candidate_url in (
            video_url,
            file_url,
        ):
            if isinstance(candidate_url, str) and candidate_url.strip():
                final_video_url = candidate_url.strip()
                break

        if final_video_url is None:
            raise BusinessException(message=("火山方舟未返回视频地址"), status_code=502)

        video_data: dict[str, Any] = {
            "url": final_video_url,
        }

        if (
            isinstance(file_url, str)
            and file_url.strip()
            and file_url.strip() != final_video_url
        ):
            video_data["file_url"] = file_url.strip()

        if isinstance(last_frame_url, str) and last_frame_url.strip():
            video_data["last_frame_url"] = last_frame_url.strip()

        usage = getattr(response, "usage", None)

        usage_data = cls._dump_object(usage)

        provider_request_id = (
            getattr(response, "request_id", None)
            or getattr(response, "_request_id", None)
            or getattr(submit_response, "request_id", None)
            or getattr(submit_response, "_request_id", None)
        )

        provider_request_id = cls._normalize_identifier(provider_request_id)

        response_model = getattr(response, "model", None)

        if not isinstance(response_model, str) or not response_model.strip():
            response_model = context.model_id
        else:
            response_model = response_model.strip()

        provider_metadata: dict[
            str,
            Any,
        ] = {
            "model_code": (context.model_code),
            "status": (getattr(response, "status", "succeeded")),
        }

        metadata_fields = {
            "updated_at": "updated_at",
            "file_format": "fileformat",
            "frames": "frames",
            "frames_per_second": ("framespersecond"),
            "seed": "seed",
            "revised_prompt": ("revised_prompt"),
            "service_tier": "service_tier",
            "duration": "duration",
            "ratio": "ratio",
            "resolution": "resolution",
            "generate_audio": ("generate_audio"),
            "draft": "draft",
            "draft_task_id": ("draft_task_id"),
        }

        for (
            metadata_key,
            response_field,
        ) in metadata_fields.items():
            value = getattr(response, response_field, None)

            if value is not None:
                provider_metadata[metadata_key] = value

        tools = getattr(response, "tools", None)

        if isinstance(tools, list):
            tools_data: list[dict[str, Any]] = []

            for tool in tools:
                tool_data = cls._dump_object(tool)

                if tool_data is not None:
                    tools_data.append(tool_data)

            if tools_data:
                provider_metadata["tools"] = tools_data

        created = cls._normalize_timestamp(getattr(response, "created_at", None))

        return VideoGenerateResponse(
            provider_name=(context.provider_code),
            provider_request_id=(provider_request_id),
            provider_task_id=task_id,
            model=response_model,
            created=created,
            videos=[video_data],
            usage=usage_data,
            provider_metadata=(provider_metadata),
        )

    @staticmethod
    def _raise_task_failure(response: Any, task_id: str) -> None:
        """
        将供应商任务失败转换成业务异常
        """
        error = getattr(response, "error", None)

        error_code = getattr(error, "code", None)

        if isinstance(error_code, str) and error_code.strip():
            message = f"火山方舟视频生成失败，错误码：{error_code.strip()}"
        else:
            message = f"火山方舟视频生成失败，任务ID：{task_id}"

        raise BusinessException(message=message, status_code=502)

    def submit_job(self, request: VideoGenerateRequest, context: ProviderContext) -> ProviderJobResponse:
        params = self._build_request_params(request=request, context=context)
        try:
            response = self.client.content_generation.tasks.create(
                **params, timeout=video_request_timeout("POST", submit_read=60)
            )
        except (ArkAPITimeoutError, ArkAPIConnectionError) as exc:
            if isinstance(exc.__cause__, PRE_SEND_ERRORS):
                raise unavailable_before_send("POST", "huoshanfangzhou", exc.__cause__) from exc
            raise BusinessException("火山方舟提交结果不确定，未自动重复提交", 424) from exc
        except ArkAPIStatusError as exc:
            body = exc.body if isinstance(exc.body, dict) else {}
            accepted_id = self._normalize_identifier(body.get("id"))
            if accepted_id is not None:
                return ProviderJobResponse(state="submitted", provider_task_id=accepted_id, poll_after_seconds=5)
            rejected = exc.status_code in {400, 401, 402, 403, 404, 422, 429}
            raise BusinessException("火山方舟拒绝生成请求" if rejected else "火山方舟提交结果不确定",
                                    422 if rejected else 424, submission_rejected=rejected) from exc
        task_id = self._normalize_identifier(getattr(response, "id", None))
        if task_id is None:
            raise BusinessException("火山方舟未返回视频任务ID", 424)
        return ProviderJobResponse(
            state="submitted", provider_task_id=task_id, poll_after_seconds=5,
            provider_state={"provider_request_id": self._normalize_identifier(
                getattr(response, "request_id", None) or getattr(response, "_request_id", None))},
        )

    def poll_job(self, provider_task_id, provider_state, context) -> ProviderJobResponse:
        try:
            # The no-retry client bounds one worker step. The durable scheduler
            # retries GETs instead of sleeping inside the SDK for several minutes.
            response = self.client.content_generation.tasks.get(
                task_id=provider_task_id, timeout=video_request_timeout("GET", submit_read=60)
            )
        except ArkAPIError as exc:
            raise BusinessException("火山方舟任务查询暂时不可用", 502) from exc
        if self._normalize_identifier(getattr(response, "id", None)) != provider_task_id:
            raise BusinessException("火山方舟返回的任务ID不匹配", 502)
        status = str(getattr(response, "status", None) or "").strip().lower()
        if status in self.FAILED_STATUSES:
            code, message, request_id = provider_failure_fields(response)
            raise BusinessException("火山方舟视频生成失败", 422, provider_error=terminal_provider_error(
                provider_task_id=provider_task_id, provider_status=status,
                provider_error_code=code, provider_error_message=message, provider_request_id=request_id))
        if status in self.ACTIVE_STATUSES:
            return ProviderJobResponse(state="processing", provider_task_id=provider_task_id,
                                       provider_state=provider_state, poll_after_seconds=5)
        if status != "succeeded":
            raise BusinessException("火山方舟返回未知视频任务状态", 502)
        result = self._build_response(response=response, context=context, task_id=provider_task_id,
                                      submit_response=SimpleNamespace(request_id=provider_state.get("provider_request_id")))
        return ProviderJobResponse(state="completed", provider_task_id=provider_task_id,
                                   provider_state=provider_state, result=result.model_dump(mode="json"))

    def generate(
        self, request: VideoGenerateRequest, context: ProviderContext
    ) -> VideoGenerateResponse:
        """
        调用火山方舟生成视频
        """
        params = self._build_request_params(request=request, context=context)

        try:
            submit_response = self.client.content_generation.tasks.create(**params)

            task_id = self._normalize_identifier(getattr(submit_response, "id", None))

            if task_id is None:
                raise BusinessException(
                    message=("火山方舟未返回视频任务ID"), status_code=502
                )

            start_time = time.monotonic()

            while True:
                if time.monotonic() - start_time >= self.TASK_TIMEOUT_SECONDS:
                    raise BusinessException(
                        message=("等待火山方舟视频生成超时"), status_code=504
                    )

                response = self.query_client.content_generation.tasks.get(
                    task_id=task_id
                )

                status = getattr(response, "status", None)

                if isinstance(status, str):
                    status = status.strip().lower()
                else:
                    status = ""

                if status == "succeeded":
                    return self._build_response(
                        response=response,
                        context=context,
                        task_id=task_id,
                        submit_response=(submit_response),
                    )

                if status in self.FAILED_STATUSES:
                    self._raise_task_failure(response=response, task_id=task_id)

                if status and status not in self.ACTIVE_STATUSES:
                    raise BusinessException(
                        message=(f"火山方舟返回了未知的视频任务状态：{status}"),
                        status_code=502,
                    )

                time.sleep(self.POLL_INTERVAL_SECONDS)

        except BusinessException:
            raise

        except ArkAPITimeoutError as exc:
            raise BusinessException(
                message=("等待火山方舟视频服务响应超时"), status_code=504
            ) from exc

        except ArkRateLimitError as exc:
            raise BusinessException(
                message=("火山方舟视频服务繁忙，请稍后重试"), status_code=503
            ) from exc

        except ArkAPIConnectionError as exc:
            raise BusinessException(
                message=("无法连接火山方舟视频服务"), status_code=502
            ) from exc

        except ArkAPIStatusError as exc:
            logger.bind(
                provider="huoshanfangzhou",
                model_code=context.model_code,
                provider_status_code=exc.status_code,
                provider_request_id=exc.request_id,
            ).error("火山方舟视频生成请求失败，error_body={}", str(exc.body)[:2000])

            if exc.status_code in {
                400,
                422,
            }:
                raise BusinessException(
                    message=(
                        "视频生成请求被供应商拒绝，请检查提示词、参考素材或视频参数"
                    ),
                    status_code=400,
                ) from exc

            raise BusinessException(
                message=("火山方舟视频服务请求失败"), status_code=502
            ) from exc

        except ArkAPIError as exc:
            raise BusinessException(
                message=("火山方舟视频响应处理失败"), status_code=502
            ) from exc

        except ArkError as exc:
            raise BusinessException(
                message=("火山方舟视频生成失败"), status_code=502
            ) from exc


hsfz_video = HsfzVideo()
