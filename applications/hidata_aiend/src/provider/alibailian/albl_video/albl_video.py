from http import HTTPStatus
from typing import (
    Any,
    ClassVar,
    Literal,
)
from urllib.parse import quote, urlparse

from dashscope.common.error import (
    DashScopeException,
)

from applications.hidata_aiend.src.provider.alibailian.albl_client import (
    albl_client,
)
from applications.hidata_aiend.src.provider.alibailian.albl_task import (
    albl_task_client,
)
from applications.hidata_aiend.src.provider.alibailian.albl_video.albl_kling_v3 import (
    AlblKlingV3,
)
from applications.hidata_aiend.src.provider.alibailian.albl_video.albl_kling_v3_omni import (
    AlblKlingV3Omni,
)
from applications.hidata_aiend.src.provider.alibailian.albl_video.albl_vidu_q3 import AlblViduQ3
from applications.hidata_aiend.src.provider.alibailian.albl_video.albl_happywan import AlblHappyWan, AlblHappyWanPrime
from applications.hidata_aiend.src.provider.alibailian.albl_video.albl_wan2_2_animate_mix import (
    AlblWan22AnimateMix,
)
from applications.hidata_aiend.src.provider.alibailian.albl_video.albl_wan3_0_video import (
    AlblWan30Video,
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

AlibailianMode = Literal[
    "text_to_video",
    "image_to_video",
    "reference_to_video",
    "video_edit",
]


class AlblVideo:
    """
    HappyHorse视频生成Provider。

    负责：
    - 根据平台模型编码识别HappyHorse任务类型
    - 校验不同模型的输入素材和参数能力
    - 将统一请求转换为DashScope官方请求
    - 创建并等待异步视频生成任务
    - 将供应商响应转换为统一响应
    """

    TASK_TIMEOUT_SECONDS = 1800
    POLL_INTERVAL_SECONDS = 5.0
    HTTP_SUBMIT_PATH = "/services/aigc/video-generation/video-synthesis"
    HTTP_BUILDERS: ClassVar[dict[str, type]] = {
        builder.model_code: builder
        for builder in (
            AlblKlingV3,
            AlblKlingV3Omni,
            AlblWan22AnimateMix,
            AlblWan30Video,
            AlblHappyWan,
            AlblHappyWanPrime,
        )
    }

    HTTP_BUILDERS.update(dict.fromkeys(AlblViduQ3.FRAME_ROLES, AlblViduQ3))

    SUCCEEDED_STATUS = "SUCCEEDED"

    FAILED_STATUSES = {
        "FAILED",
        "CANCELED",
        "UNKNOWN",
    }

    SUPPORTED_RESOLUTIONS = {
        "480p",
        "720p",
        "1080p",
    }

    HAPPYHORSE_11_MODEL_CODES = {
        "happyhorse-1-1-t2v",
        "happyhorse-1-1-i2v",
        "happyhorse-1-1-r2v",
    }

    SUPPORTED_RATIOS = {
        "16:9",
        "9:16",
        "1:1",
        "4:3",
        "3:4",
        "4:5",
        "5:4",
        "9:21",
        "21:9",
    }

    PROVIDER_OPTION_KEYS = {
        "audio_setting",
    }

    MODEL_MODES: dict[
        str,
        AlibailianMode,
    ] = {
        "happyhorse-1-0-t2v": "text_to_video",
        "happyhorse-1-1-t2v": "text_to_video",
        "happyhorse-1-0-i2v": "image_to_video",
        "happyhorse-1-1-i2v": "image_to_video",
        "happyhorse-1-0-r2v": "reference_to_video",
        "happyhorse-1-1-r2v": "reference_to_video",
        "happyhorse-1-0-video-edit": "video_edit",
    }

    def __init__(self):
        self.client = albl_client.get_dashscope_client()

        self.api_key = albl_client.get_api_key()

        self.endpoint = albl_client.get_endpoint()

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
    def _to_dict(value: Any) -> dict[str, Any] | None:
        """
        将DashScope响应对象转换成普通字典
        """
        if value is None:
            return None

        if isinstance(value, dict):
            return dict(value)

        try:
            return dict(value)
        except (
            TypeError,
            ValueError,
        ):
            return None

    @classmethod
    def _get_model_mode(cls, context: ProviderContext) -> AlibailianMode:
        """
        根据平台模型编码确定任务类型
        """
        mode = cls.MODEL_MODES.get(context.model_code)

        if mode is None:
            raise BusinessException(
                message=("当前HappyHorse视频模型尚未配置任务类型"), status_code=500
            )

        return mode

    @classmethod
    def _get_provider_options(cls, request: VideoGenerateRequest) -> dict[str, Any]:
        """
        校验HappyHorse特有参数
        """
        provider_options = dict(request.provider_options or {})

        unsupported_keys = set(provider_options) - cls.PROVIDER_OPTION_KEYS

        if unsupported_keys:
            field_names = ", ".join(sorted(unsupported_keys))

            raise BusinessException(
                message=(f"HappyHorse不支持以下Provider参数：{field_names}"),
                status_code=400,
            )

        prompt_extend = provider_options.get("prompt_extend")

        if prompt_extend is not None and not isinstance(prompt_extend, bool):
            raise BusinessException(
                message=("prompt_extend必须是布尔值"), status_code=400
            )

        audio_setting = provider_options.get("audio_setting")

        if audio_setting is not None and audio_setting not in {
            "auto",
            "origin",
        }:
            raise BusinessException(
                message=("audio_setting只支持auto或origin"), status_code=400
            )

        return provider_options

    @classmethod
    def _validate_common_parameters(
        cls,
        request: VideoGenerateRequest,
        context: ProviderContext,
    ) -> None:
        """
        校验HappyHorse通用参数
        """
        if (
            request.resolution == "480p"
            and context.model_code not in cls.HAPPYHORSE_11_MODEL_CODES
        ):
            raise BusinessException(
                message="Only HappyHorse 1.1 models support 480P resolution",
                status_code=400,
            )

        if (
            request.resolution is not None
            and request.resolution not in cls.SUPPORTED_RESOLUTIONS
        ):
            supported_values = ", ".join(sorted(cls.SUPPORTED_RESOLUTIONS))

            raise BusinessException(
                message=(
                    "HappyHorse不支持分辨率"
                    f"{request.resolution}；"
                    "支持的分辨率为："
                    f"{supported_values}"
                ),
                status_code=400,
            )

        if request.negative_prompt is not None:
            raise BusinessException(
                message="HappyHorse does not support negative_prompt",
                status_code=400,
            )

        if request.ratio is not None and request.ratio not in cls.SUPPORTED_RATIOS:
            supported_values = ", ".join(sorted(cls.SUPPORTED_RATIOS))

            raise BusinessException(
                message=(
                    "HappyHorse不支持宽高比"
                    f"{request.ratio}；"
                    "支持的宽高比为："
                    f"{supported_values}"
                ),
                status_code=400,
            )

        if request.duration is not None and not (3 <= request.duration <= 15):
            raise BusinessException(
                message=("HappyHorse视频时长必须在3到15秒之间"), status_code=400
            )

        if request.fps is not None:
            raise BusinessException(
                message=("HappyHorse当前不支持通用fps参数"), status_code=400
            )

        if request.guidance_scale is not None:
            raise BusinessException(
                message=("HappyHorse当前不支持guidance_scale参数"), status_code=400
            )

        if request.return_last_frame is True:
            raise BusinessException(
                message=("HappyHorse当前不支持返回视频尾帧"), status_code=400
            )

        if request.audios:
            raise BusinessException(
                message=("HappyHorse当前不支持自定义音频素材输入"), status_code=400
            )

        if request.generate_audio is False:
            raise BusinessException(
                message=("HappyHorse当前不支持通过generate_audio关闭原生音频"),
                status_code=400,
            )

    @classmethod
    def _validate_text_to_video(cls, request: VideoGenerateRequest) -> None:
        """
        校验文生视频
        """
        if request.images or request.videos:
            raise BusinessException(
                message=("HappyHorse文生视频模型不能传入图片或视频素材"),
                status_code=400,
            )

    @classmethod
    def _validate_image_to_video(cls, request: VideoGenerateRequest) -> None:
        """
        校验首帧生视频
        """
        if request.videos:
            raise BusinessException(
                message=("HappyHorse首帧生视频模型不能传入视频素材"), status_code=400
            )

        if len(request.images) != 1:
            raise BusinessException(
                message=("HappyHorse首帧生视频模型必须传入且只能传入一张首帧图片"),
                status_code=400,
            )

        image = request.images[0]

        if image.role != "first_frame":
            raise BusinessException(
                message=("HappyHorse首帧生视频图片的role必须是first_frame"),
                status_code=400,
            )

        if request.ratio is not None:
            raise BusinessException(
                message=("HappyHorse首帧生视频不支持ratio参数，输出比例跟随输入图片"),
                status_code=400,
            )

    @classmethod
    def _validate_reference_to_video(cls, request: VideoGenerateRequest) -> None:
        """
        校验参考图生视频
        """
        if request.videos:
            raise BusinessException(
                message=("HappyHorse参考生视频模型只支持参考图片，不支持参考视频"),
                status_code=400,
            )

        if not (1 <= len(request.images) <= 9):
            raise BusinessException(
                message=("HappyHorse参考生视频模型必须传入1到9张参考图片"),
                status_code=400,
            )

        invalid_roles = [
            image.role for image in request.images if image.role != "reference_image"
        ]

        if invalid_roles:
            raise BusinessException(
                message=("HappyHorse参考生视频图片的role必须全部为reference_image"),
                status_code=400,
            )

    @classmethod
    def _validate_video_edit(
        cls,
        request: VideoGenerateRequest,
        provider_options: dict[
            str,
            Any,
        ],
    ) -> None:
        """
        校验视频编辑
        """
        if len(request.videos) != 1:
            raise BusinessException(
                message=("HappyHorse视频编辑模型必须传入且只能传入一个待编辑视频"),
                status_code=400,
            )

        if len(request.images) > 5:
            raise BusinessException(
                message=("HappyHorse视频编辑模型最多支持5张参考图片"), status_code=400
            )

        invalid_roles = [
            image.role for image in request.images if image.role != "reference_image"
        ]

        if invalid_roles:
            raise BusinessException(
                message=("HappyHorse视频编辑参考图片的role必须全部为reference_image"),
                status_code=400,
            )

        if request.ratio is not None:
            raise BusinessException(
                message=("HappyHorse视频编辑模型不支持ratio参数"), status_code=400
            )

        if request.duration is not None:
            raise BusinessException(
                message=(
                    "HappyHorse视频编辑模型不支持duration参数，输出时长由输入视频决定"
                ),
                status_code=400,
            )

        audio_setting = provider_options.get("audio_setting")

        if request.generate_audio is not None and audio_setting is not None:
            raise BusinessException(
                message=("generate_audio不能和audio_setting同时传入"), status_code=400
            )

    @classmethod
    def _validate_request(
        cls, request: VideoGenerateRequest, context: ProviderContext
    ) -> tuple[
        AlibailianMode,
        dict[str, Any],
    ]:
        """
        按具体模型校验请求
        """
        cls._validate_common_parameters(request, context)

        mode = cls._get_model_mode(context)

        provider_options = cls._get_provider_options(request)

        audio_setting = provider_options.get("audio_setting")

        if mode != "video_edit" and audio_setting is not None:
            raise BusinessException(
                message=("audio_setting仅支持HappyHorse视频编辑模型"), status_code=400
            )

        if mode == "text_to_video":
            cls._validate_text_to_video(request)

        elif mode == "image_to_video":
            cls._validate_image_to_video(request)

        elif mode == "reference_to_video":
            cls._validate_reference_to_video(request)

        elif mode == "video_edit":
            cls._validate_video_edit(request=request, provider_options=provider_options)

        return (
            mode,
            provider_options,
        )

    @staticmethod
    def _build_media(
        request: VideoGenerateRequest, mode: AlibailianMode
    ) -> list[dict[str, str]]:
        """
        构造DashScope官方media参数
        """
        media: list[dict[str, str]] = []

        if mode == "image_to_video":
            media.append(
                {
                    "type": "first_frame",
                    "url": request.images[0].url,
                }
            )

        elif mode == "reference_to_video":
            for image in request.images:
                media.append(
                    {
                        "type": "reference_image",
                        "url": image.url,
                    }
                )

        elif mode == "video_edit":
            media.append(
                {
                    "type": "video",
                    "url": request.videos[0],
                }
            )

            for image in request.images:
                media.append(
                    {
                        "type": "reference_image",
                        "url": image.url,
                    }
                )

        return media

    @classmethod
    def _build_request_params(
        cls, request: VideoGenerateRequest, context: ProviderContext
    ) -> dict[str, Any]:
        """
        构造DashScope官方请求参数
        """
        (
            mode,
            provider_options,
        ) = cls._validate_request(request=request, context=context)

        params: dict[str, Any] = {
            "model": context.model_id,
            "prompt": request.prompt,
        }

        media = cls._build_media(request=request, mode=mode)

        if media:
            params["media"] = media

        if request.negative_prompt is not None:
            params["negative_prompt"] = request.negative_prompt

        if request.resolution is not None:
            params["resolution"] = request.resolution.upper()

        if request.ratio is not None and mode in {
            "text_to_video",
            "reference_to_video",
        }:
            params["ratio"] = request.ratio

        if request.duration is not None and mode != "video_edit":
            params["duration"] = request.duration

        if request.seed is not None and request.seed >= 0:
            params["seed"] = request.seed

        if request.watermark is not None:
            params["watermark"] = request.watermark

        prompt_extend = provider_options.get("prompt_extend")

        if prompt_extend is not None:
            params["prompt_extend"] = prompt_extend

        audio_setting = provider_options.get("audio_setting")

        if audio_setting is not None:
            params["audio_setting"] = audio_setting

        return params

    @staticmethod
    def _get_status_code(response: Any) -> int:
        """
        获取DashScope响应状态码
        """
        status_code = getattr(response, "status_code", 0)

        try:
            return int(status_code)
        except (
            TypeError,
            ValueError,
        ):
            return 0

    @classmethod
    def _raise_response_error(cls, response: Any, action: str) -> None:
        """
        将DashScope错误响应转换成业务异常
        """
        status_code = cls._get_status_code(response)

        if status_code == HTTPStatus.OK:
            return

        if status_code in {
            HTTPStatus.BAD_REQUEST,
            HTTPStatus.UNPROCESSABLE_ENTITY,
        }:
            raise BusinessException(
                message=(
                    "HappyHorse视频生成请求"
                    "被供应商拒绝，"
                    "请检查提示词、输入素材"
                    "或模型参数"
                ),
                status_code=400,
            )

        if status_code in {
            HTTPStatus.UNAUTHORIZED,
            HTTPStatus.FORBIDDEN,
        }:
            raise BusinessException(
                message=("HappyHorse视频服务认证或权限配置错误"), status_code=502
            )

        if status_code == HTTPStatus.TOO_MANY_REQUESTS:
            raise BusinessException(
                message=("HappyHorse视频服务繁忙，请稍后重试"), status_code=503
            )

        if status_code == HTTPStatus.REQUEST_TIMEOUT:
            raise BusinessException(
                message=("等待HappyHorse视频生成任务超时"), status_code=504
            )

        if status_code >= 500:
            raise BusinessException(
                message=("HappyHorse视频服务暂时不可用"), status_code=503
            )

        raise BusinessException(
            message=(f"HappyHorse视频任务{action}失败"), status_code=502
        )

    @staticmethod
    def _get_task_id(response: Any) -> str | None:
        """
        从DashScope响应中取得任务ID
        """
        output = getattr(response, "output", None)

        if output is None:
            return None

        task_id = getattr(output, "task_id", None)

        if task_id is None and isinstance(output, dict):
            task_id = output.get("task_id")

        return AlblVideo._normalize_identifier(task_id)

    @staticmethod
    def _get_task_status(response: Any) -> str:
        """
        从DashScope响应中取得任务状态
        """
        output = getattr(response, "output", None)

        if output is None:
            return ""

        status = getattr(output, "task_status", None)

        if status is None and isinstance(output, dict):
            status = output.get("task_status")

        if status is None:
            return ""

        return str(status).strip().upper()

    @classmethod
    def _build_response(
        cls, response: Any, context: ProviderContext, task_id: str
    ) -> VideoGenerateResponse:
        """
        将DashScope最终响应转换成统一响应
        """
        output = getattr(response, "output", None)

        output_data = cls._to_dict(output) or {}

        results_data = cls._to_dict(output_data.get("results")) or {}
        video_url = results_data.get("video_url") or output_data.get("video_url")

        if not isinstance(video_url, str) or not video_url.strip():
            raise BusinessException(
                message=("HappyHorse视频任务成功，但供应商未返回有效视频地址"),
                status_code=502,
            )

        provider_request_id = cls._normalize_identifier(
            getattr(response, "request_id", None)
        )

        usage_data = cls._to_dict(getattr(response, "usage", None))

        task_status = cls._get_task_status(response)

        provider_metadata: dict[
            str,
            Any,
        ] = {
            "model_code": context.model_code,
            "task_status": task_status,
        }

        for field_name in (
            "submit_time",
            "scheduled_time",
            "end_time",
            "orig_prompt",
            "actual_prompt",
        ):
            field_value = output_data.get(field_name)

            if field_value is not None:
                provider_metadata[field_name] = field_value

        return VideoGenerateResponse(
            provider_name=(context.provider_code),
            provider_request_id=(provider_request_id),
            provider_task_id=task_id,
            model=context.model_id,
            # DashScope返回的是时间字符串，
            # 统一响应中的created要求Unix时间戳。
            # 不猜测供应商时区，因此保留为0，
            # 原始时间放进provider_metadata。
            created=0,
            videos=[
                {
                    "url": video_url.strip(),
                }
            ],
            usage=usage_data,
            provider_metadata=(provider_metadata),
        )

    @staticmethod
    def _valid_url(value: Any) -> str | None:
        if not isinstance(value, str):
            return None
        value = value.strip()
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return None
        return value

    @classmethod
    def _build_http_response(
        cls,
        payload: dict[str, Any],
        context: ProviderContext,
        task_id: str,
    ) -> VideoGenerateResponse:
        output = albl_task_client.output(payload)
        video_url = cls._valid_url(output.get("video_url"))
        last_frame_url = cls._valid_url(output.get("last_frame_url"))

        results = output.get("results")
        if isinstance(results, dict):
            result_items = [results]
        elif isinstance(results, list):
            result_items = [item for item in results if isinstance(item, dict)]
        else:
            result_items = []
        if not video_url:
            for item in result_items:
                video_url = cls._valid_url(item.get("video_url") or item.get("url"))
                if video_url:
                    last_frame_url = last_frame_url or cls._valid_url(
                        item.get("last_frame_url")
                    )
                    break
        if not video_url:
            raise BusinessException(
                "阿里百炼视频任务成功，但未返回有效视频地址",
                502,
            )

        video: dict[str, Any] = {"url": video_url}
        if last_frame_url:
            video["last_frame_url"] = last_frame_url
        usage = payload.get("usage")
        if not isinstance(usage, dict):
            usage = None
        if context.model_code in {AlblHappyWan.model_code, AlblHappyWanPrime.model_code} and usage:
            # usage.duration includes reference inputs; media metadata must use
            # only the generated clip's duration.
            video["duration"] = usage.get("output_video_duration")
        metadata: dict[str, Any] = {
            "model_code": context.model_code,
            "model_ref": context.model_ref,
            "task_status": str(output.get("task_status") or "").strip(),
        }
        for key in (
            "submit_time",
            "scheduled_time",
            "end_time",
            "orig_prompt",
            "actual_prompt",
            "task_metrics",
        ):
            if output.get(key) is not None:
                metadata[key] = output[key]

        return VideoGenerateResponse(
            provider_name=context.provider_code,
            provider_request_id=cls._normalize_identifier(payload.get("request_id")),
            provider_task_id=task_id,
            model=context.model_id,
            created=0,
            videos=[video],
            usage=usage,
            provider_metadata=metadata,
        )

    def _generate_http(
        self,
        request: VideoGenerateRequest,
        context: ProviderContext,
        builder: type,
    ) -> VideoGenerateResponse:
        payload = builder.build_params(request=request, context=context)
        submit_path = getattr(builder, "http_submit_path", self.HTTP_SUBMIT_PATH)
        result, task_id = albl_task_client.run(
            submit_path,
            payload,
            timeout=self.TASK_TIMEOUT_SECONDS,
            poll_interval=self.POLL_INTERVAL_SECONDS,
        )
        return self._build_http_response(result, context, task_id)

    def submit_job(
        self, request: VideoGenerateRequest, context: ProviderContext
    ) -> ProviderJobResponse:
        builder = self.HTTP_BUILDERS.get(context.model_code)
        if builder is not None:
            payload = builder.build_params(request=request, context=context)
            submitted = albl_client.request(
                "POST",
                getattr(builder, "http_submit_path", self.HTTP_SUBMIT_PATH),
                headers={"X-DashScope-Async": "enable"},
                json=payload,
            )
            identifier = albl_task_client._provider_task_id(submitted)
        else:
            params = self._build_request_params(request=request, context=context)
            submitted = self.client.VideoSynthesis.call(
                api_key=self.api_key, base_address=self.endpoint, **params
            )
            self._raise_response_error(response=submitted, action="创建")
            identifier = self._get_task_id(submitted)
        if not identifier:
            raise BusinessException("阿里百炼未返回任务标识，需核对提交状态", 502)
        return ProviderJobResponse(
            state="submitted", provider_task_id=identifier, poll_after_seconds=5
        )

    def poll_job(self, identifier, provider_state, context):
        payload = albl_client.request("GET", f"/tasks/{quote(identifier, safe='')}")
        returned_id = albl_task_client._provider_task_id(payload)
        if returned_id and returned_id != identifier:
            raise BusinessException("阿里百炼任务标识不匹配", 502)
        status = albl_task_client._task_status(payload)
        albl_task_client._raise_if_failed(payload, status)
        if status == "SUCCEEDED":
            result = self._build_http_response(payload, context, identifier).model_dump(
                mode="json"
            )
            return ProviderJobResponse(
                state="completed",
                provider_task_id=identifier,
                provider_state=provider_state,
                result=result,
            )
        if status not in albl_task_client.PROCESSING_STATUSES:
            raise BusinessException("阿里百炼任务状态无效", 502)
        return ProviderJobResponse(
            state="processing",
            provider_task_id=identifier,
            provider_state=provider_state,
            poll_after_seconds=5,
        )

    def generate(
        self, request: VideoGenerateRequest, context: ProviderContext
    ) -> VideoGenerateResponse:
        """
        调用HappyHorse生成或编辑视频
        """
        http_builder = self.HTTP_BUILDERS.get(context.model_code)
        if http_builder is not None:
            return self._generate_http(request, context, http_builder)

        params = self._build_request_params(request=request, context=context)

        try:
            # 当前DashScope SDK中的
            # VideoSynthesis.call只创建异步任务，
            # 不会等待任务完成。
            #
            # 创建操作不做业务层自动重试，
            # 避免超时后重复创建付费任务。
            submit_response = self.client.VideoSynthesis.call(
                api_key=self.api_key, base_address=self.endpoint, **params
            )

            self._raise_response_error(response=submit_response, action="创建")

            task_id = self._get_task_id(submit_response)

            if task_id is None:
                raise BusinessException(
                    message=("HappyHorse未返回视频任务ID"), status_code=502
                )

            # wait内部只轮询任务查询接口，
            # 不会再次创建视频任务。
            final_response = self.client.VideoSynthesis.wait(
                submit_response,
                api_key=self.api_key,
                base_address=self.endpoint,
                wait_timeout=(self.TASK_TIMEOUT_SECONDS),
            )

            self._raise_response_error(response=final_response, action="查询")

            task_status = self._get_task_status(final_response)

            if task_status in self.FAILED_STATUSES:
                raise BusinessException(
                    message=(f"HappyHorse视频生成失败，任务状态：{task_status}"),
                    status_code=502,
                )

            if task_status != self.SUCCEEDED_STATUS:
                raise BusinessException(
                    message=(
                        f"HappyHorse返回了未知的视频任务状态：{task_status or 'EMPTY'}"
                    ),
                    status_code=502,
                )

            return self._build_response(
                response=final_response, context=context, task_id=task_id
            )

        except BusinessException:
            raise

        except DashScopeException as exc:
            raise BusinessException(
                message=("HappyHorse视频服务调用失败"), status_code=502
            ) from exc

        except (
            ConnectionError,
            TimeoutError,
        ) as exc:
            raise BusinessException(
                message=("无法连接HappyHorse视频服务"), status_code=502
            ) from exc


albl_video = AlblVideo()
