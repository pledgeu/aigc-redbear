"""Kling 4.0 new API; reuses the existing KELING endpoint and API key.

Contract: https://kling.ai/document-api/api/video/4-0/text-to-video
          https://kling.ai/document-api/api/video/4-0/video-omni
"""
from typing import Any

from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


class KlVideo40:
    model_code = "kling-4-0"
    SUPPORTED_RATIOS = {"21:9", "16:9", "9:16", "1:1"}

    @classmethod
    def build_params(
        cls, request: VideoGenerateRequest, context: ProviderContext
    ) -> tuple[str, dict[str, Any]]:
        def reject(message: str) -> None:
            raise BusinessException("Kling 4.0" + message, 400)

        # Fail explicitly instead of truncating a user's prompt.
        english = sum(ord(char) < 128 for char in request.prompt)
        other = len(request.prompt) - english
        if english * 11000 + other * 26000 > 26000 * 11000:
            reject("提示词超出长度限制（英文26000字符、非英文11000字符，混合按比例折算）")
        if request.resolution not in {None, "720p", "1080p"}:
            reject("仅支持720p或1080p")
        if request.duration is not None and not 3 <= request.duration <= 30:
            reject("视频时长必须为3到30秒")
        if request.audios:
            reject("不接受音频URL；声音需求请写入提示词")
        if len(request.images) > 10 or len(request.videos) > 5:
            reject("最多接受10张图片、5段视频")
        if len(request.images) + len(request.videos) > 15:
            reject("参考素材总数不能超过15个")
        if any(value is not None for value in (
            request.negative_prompt, request.seed, request.guidance_scale, request.fps,
        )) or request.return_last_frame:
            reject("不支持反向提示词、seed、guidance_scale、fps或返回尾帧参数")
        if request.generate_audio is not None:
            reject("没有独立的音频开关，请在提示词中描述音频需求")
        options = request.provider_options or {}
        if set(options) - {"video_type"}:
            reject("不支持当前provider_options参数")
        video_type = options.get("video_type", "feature")
        if video_type not in {"feature", "base"}:
            reject("video_type只支持feature或base")
        if video_type == "base" and not request.videos:
            reject("编辑模式需要输入视频")

        roles = [image.role for image in request.images]
        if roles.count("first_frame") > 1 or roles.count("last_frame") > 1:
            reject("首帧和尾帧各只能有一张")
        is_reference = bool(request.videos) or "reference_image" in roles
        ratio = request.ratio
        if ratio is not None and ratio not in cls.SUPPORTED_RATIOS | ({"adaptive"} if is_reference else set()):
            reject("不支持当前宽高比")

        settings: dict[str, Any] = {
            "resolution": request.resolution or "1080p",
            "duration": request.duration if request.duration is not None else 10,
        }
        payload: dict[str, Any] = {
            "settings": settings,
            "options": {"watermark_info": {"enabled": bool(request.watermark)}},
        }
        # Model selection is encoded in the path; 4.0 does not accept model_name,
        # audio or multi_shot fields from the older 3.0 API.
        if not request.images and not request.videos:
            settings["aspect_ratio"] = ratio or "16:9"
            payload["prompt"] = request.prompt
            return "/text-to-video/kling-4.0", payload

        contents: list[dict[str, Any]] = [{"type": "prompt", "text": request.prompt}]
        for index, image in enumerate(request.images, 1):
            contents.append({
                "type": "refer_image" if image.role == "reference_image" else image.role,
                "url": image.url, "id": f"image_{index}",
            })
        for index, url in enumerate(request.videos, 1):
            contents.append({
                "type": "base_video" if video_type == "base" and index == 1 else "feature_video",
                "url": url, "id": f"video_{index}",
            })
        payload["contents"] = contents
        if is_reference:
            settings["aspect_ratio"] = ratio or "adaptive"
            return "/omni-video/kling-4.0", payload
        if ratio is not None:
            reject("首帧或首尾帧模式沿用图片比例，不能设置ratio")
        return "/image-to-video/kling-4.0", payload
