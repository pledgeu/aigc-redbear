from __future__ import annotations

from typing import Any, ClassVar
from urllib.parse import urlsplit

from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


class OasSeedance20:
    """OasisAPI Seedance 2.0 request builder."""

    model_code = "oasis-seedance-2-0"
    SUPPORTED_RATIOS: ClassVar[set[str]] = {
        "16:9",
        "4:3",
        "1:1",
        "3:4",
        "9:16",
        "21:9",
    }
    SUPPORTED_RESOLUTIONS: ClassVar[set[str]] = {"480p", "720p", "1080p", "4k"}
    PROVIDER_OPTION_KEYS: ClassVar[set[str]] = {
        "tools",
        "callback_url",
        "camera_fixed",
        "draft",
        "execution_expires_after",
        "frames",
        "service_tier",
    }
    RESOLUTION_HEIGHTS: ClassVar[dict[str, int]] = {
        "480p": 480,
        "720p": 720,
        "1080p": 1080,
        "4k": 2160,
    }

    @classmethod
    def build_params(
        cls,
        request: VideoGenerateRequest,
        context: ProviderContext,
    ) -> dict[str, Any]:
        options = cls._validate_request(request)
        prompt = cls._build_prompt(request)
        params: dict[str, Any] = {"model": context.model_id, "prompt": prompt}

        for field_name, value in (
            ("duration", request.duration),
            (
                "seed",
                request.seed
                if request.seed is not None and request.seed >= 0
                else None,
            ),
        ):
            if value is not None:
                params[field_name] = value

        image_urls = [image.url for image in request.images]
        if len(image_urls) == 1:
            params["image"] = image_urls[0]
        elif image_urls:
            # The universal protocol documents both image and images as
            # common inputs. Preserve the user's reference ordering.
            params["images"] = image_urls
        dimensions = cls._dimensions(request.resolution, request.ratio)
        if dimensions is not None:
            params["width"], params["height"] = dimensions
        if request.resolution:
            params["size"] = request.resolution

        # Oasis' universal endpoint accepts common fields at the top level;
        # provider-specific Seedance controls belong in metadata.
        metadata: dict[str, Any] = {}
        for field_name, value in (
            ("resolution", request.resolution),
            ("ratio", request.ratio),
            ("duration", request.duration),
            ("generate_audio", request.generate_audio),
            ("watermark", request.watermark),
            ("return_last_frame", request.return_last_frame),
        ):
            if value is not None:
                metadata[field_name] = value
        # Oasis' documented generic Seedance mapping reads reference video
        # and audio from metadata.  Do not duplicate images as a nested
        # content array: images are already carried by image/images above,
        # and mixed duplicate representations can be interpreted twice by
        # the gateway. Requests needing multiple modalities are routed to the
        # native content protocol by OasVideo.
        if len(request.videos) == 1:
            metadata["video_url"] = request.videos[0]
        elif request.videos:
            metadata["video_urls"] = list(request.videos)
        if len(request.audios) == 1:
            metadata["audio_url"] = request.audios[0]
        elif request.audios:
            metadata["audio_urls"] = list(request.audios)
        for field_name in cls.PROVIDER_OPTION_KEYS:
            value = options.get(field_name)
            if value is not None:
                metadata[field_name] = value
        if metadata:
            params["metadata"] = metadata
        return params

    @classmethod
    def build_native_params(
        cls,
        request: VideoGenerateRequest,
        context: ProviderContext,
    ) -> dict[str, Any]:
        """Build Oasis' native Seedance multimodal content request.

        The native protocol preserves explicit image roles and every video or
        audio reference.  The provider-neutral endpoint is reserved for text
        and ordinary reference-image requests.
        """
        options = cls._validate_request(request)
        params: dict[str, Any] = {
            "model": context.model_id,
            "content": [
                {
                    "type": "text",
                    "text": cls._build_prompt(request),
                },
                *cls._build_reference_content(request),
            ],
        }
        for field_name, value in (
            ("resolution", request.resolution),
            ("ratio", request.ratio),
            ("duration", request.duration),
            ("generate_audio", request.generate_audio),
            ("watermark", request.watermark),
            ("return_last_frame", request.return_last_frame),
        ):
            if value is not None:
                params[field_name] = value
        if request.seed is not None and request.seed >= 0:
            params["seed"] = request.seed
        for field_name in cls.PROVIDER_OPTION_KEYS:
            value = options.get(field_name)
            if value is not None:
                params[field_name] = value
        return params

    @staticmethod
    def _build_reference_content(
        request: VideoGenerateRequest,
    ) -> list[dict[str, Any]]:
        content: list[dict[str, Any]] = []
        for image in request.images:
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": image.url},
                    "role": image.role,
                }
            )
        for video_url in request.videos:
            content.append(
                {
                    "type": "video_url",
                    "video_url": {"url": video_url},
                    "role": "reference_video",
                }
            )
        for audio_url in request.audios:
            content.append(
                {
                    "type": "audio_url",
                    "audio_url": {"url": audio_url},
                    "role": "reference_audio",
                }
            )
        return content

    @staticmethod
    def _build_prompt(request: VideoGenerateRequest) -> str:
        prompt = request.prompt
        if request.negative_prompt:
            prompt = f"{prompt}\n需要避免的内容：{request.negative_prompt}"
        return prompt

    @classmethod
    def _dimensions(
        cls,
        resolution: str | None,
        ratio: str | None,
    ) -> tuple[int, int] | None:
        if not resolution or not ratio:
            return None
        base = cls.RESOLUTION_HEIGHTS[resolution]
        ratio_width, ratio_height = (int(part) for part in ratio.split(":"))
        if ratio_width >= ratio_height:
            height = base
            width = round(base * ratio_width / ratio_height)
        else:
            width = base
            height = round(base * ratio_height / ratio_width)
        # Video encoders generally require even dimensions.
        width += width % 2
        height += height % 2
        return width, height

    @classmethod
    def _validate_request(
        cls,
        request: VideoGenerateRequest,
    ) -> dict[str, Any]:
        options = dict(request.provider_options or {})
        unsupported = set(options) - cls.PROVIDER_OPTION_KEYS
        if unsupported:
            raise BusinessException(
                f"Oasis Seedance 2.0不支持以下Provider参数：{', '.join(sorted(unsupported))}",
                400,
            )
        if request.fps is not None or request.guidance_scale is not None:
            raise BusinessException("Oasis Seedance 2.0不支持fps或guidance_scale", 400)
        if request.resolution and request.resolution not in cls.SUPPORTED_RESOLUTIONS:
            raise BusinessException(
                f"Oasis Seedance 2.0不支持分辨率{request.resolution}", 400
            )
        if request.ratio and request.ratio not in cls.SUPPORTED_RATIOS:
            raise BusinessException(f"Oasis Seedance 2.0不支持比例{request.ratio}", 400)
        if request.duration is not None and not 4 <= request.duration <= 15:
            raise BusinessException("Oasis Seedance 2.0视频时长必须为4到15秒", 400)

        callback = options.get("callback_url")
        if callback is not None:
            if not isinstance(callback, str):
                raise BusinessException("callback_url必须为HTTP(S)地址", 400)
            try:
                parsed = urlsplit(callback)
                valid_callback = parsed.scheme in {"http", "https"} and bool(parsed.hostname)
            except ValueError:
                valid_callback = False
            if not valid_callback:
                raise BusinessException("callback_url必须为HTTP(S)地址", 400)
        tools = options.get("tools")
        if tools is not None and (
            not isinstance(tools, list) or not tools
            or not all(isinstance(tool, dict) and tool for tool in tools)
        ):
            raise BusinessException("tools必须为非空对象列表", 400)

        cls._validate_materials(request)
        for field_name in ("camera_fixed", "draft"):
            value = options.get(field_name)
            if value is not None and not isinstance(value, bool):
                raise BusinessException(f"{field_name}必须是布尔值", 400)
        for field_name in ("execution_expires_after", "frames"):
            value = options.get(field_name)
            if value is not None and (
                not isinstance(value, int) or isinstance(value, bool) or value <= 0
            ):
                raise BusinessException(f"{field_name}必须是大于0的整数", 400)
        service_tier = options.get("service_tier")
        if service_tier is not None and (
            not isinstance(service_tier, str) or not service_tier.strip()
        ):
            raise BusinessException("service_tier必须是非空字符串", 400)
        if service_tier is not None:
            options["service_tier"] = service_tier.strip()
        if options.get("frames") is not None and request.duration is not None:
            raise BusinessException("duration和frames不能同时设置", 400)
        return options

    @staticmethod
    def _validate_materials(request: VideoGenerateRequest) -> None:
        first_frames = sum(image.role == "first_frame" for image in request.images)
        last_frames = sum(image.role == "last_frame" for image in request.images)
        references = sum(image.role == "reference_image" for image in request.images)
        if len(request.images) > 9:
            raise BusinessException("Oasis Seedance 2.0最多支持9张图片", 400)
        if len(request.videos) > 3:
            raise BusinessException("Oasis Seedance 2.0最多支持3个参考视频", 400)
        if len(request.audios) > 3:
            raise BusinessException("Oasis Seedance 2.0最多支持3个参考音频", 400)
        if len(request.images) + len(request.videos) + len(request.audios) > 12:
            raise BusinessException("Oasis Seedance 2.0最多支持12个参考素材", 400)
        if first_frames > 1 or last_frames > 1:
            raise BusinessException("首帧和尾帧图片均最多只能传入一张", 400)
        if last_frames and not first_frames:
            raise BusinessException("传入尾帧时必须同时传入首帧", 400)
        if (first_frames or last_frames) and (
            references or request.videos or request.audios
        ):
            raise BusinessException("首尾帧控制不能与参考素材混用", 400)
        if request.audios and not (request.images or request.videos):
            raise BusinessException("参考音频不能单独使用", 400)
