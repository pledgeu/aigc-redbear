"""Validate owned utility inputs before quoting or freezing points."""

from pathlib import Path
from tempfile import TemporaryDirectory

from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.shared.media.runtime import media_executable


def validate_media_tool_inputs(model_code, task_type, parameters, files):
    if not model_code.startswith("ws-image-") and model_code != "video-subtitle-erase":
        return
    allowed = (
        {"provider_options", "output_format", "canvas_context"}
        if model_code.startswith("ws-image-")
        else {"provider_options"}
    )
    if set(parameters) - allowed:
        raise BusinessException(
            "专用媒体工具不支持普通生成参数，请清除模型默认参数", 422
        )
    context = parameters.get("canvas_context")
    if context is not None:
        if not isinstance(context, dict) or not context.get("canvas_id") or not context.get("node_id"):
            raise BusinessException("画布任务上下文无效", 422)
    if model_code.startswith("ws-image-"):
        if task_type != "image_to_image":
            raise BusinessException("图片工具只能使用图片编辑任务", 422)
        count = 2 if model_code == "ws-image-erase" else 1
        if len(files) != count or any(
            item.get("role") != "reference_image" for item in files
        ):
            raise BusinessException("图片工具原图或精准蒙版引用无效", 422)
        options = parameters.get("provider_options") or {}
        if not isinstance(options, dict) or set(options) - {"num_layers"}:
            raise BusinessException("图片工具参数无效", 422)
        if model_code != "ws-image-layered" and options:
            raise BusinessException("只有分层工具支持图层参数", 422)
        if model_code == "ws-image-layered" and (
            type(options.get("num_layers", 4)) is not int
            or not 2 <= options.get("num_layers", 4) <= 8
        ):
            raise BusinessException("图层数量须为2至8", 422)
        if model_code == "ws-image-erase":
            import io

            from PIL import Image, ImageChops

            from applications.hidata_backend.shared.media.subtitle_mask_service import (
                download_public_media,
            )

            try:
                source = download_public_media(
                    files[0]["public_url"], max_bytes=32 * 1024 * 1024
                )
                mask = download_public_media(
                    files[1]["public_url"], max_bytes=8 * 1024 * 1024
                )
                with (
                    Image.open(io.BytesIO(source)) as original,
                    Image.open(io.BytesIO(mask)) as selected,
                ):
                    if (
                        selected.format != "PNG"
                        or original.size != selected.size
                        or original.width * original.height > 16_777_216
                    ):
                        raise ValueError("蒙版必须是与原图尺寸一致的PNG")
                    rgba = selected.convert("RGBA")
                    gray = ImageChops.multiply(rgba.convert("L"), rgba.getchannel("A"))
                    if not gray.getbbox():
                        raise ValueError("擦除蒙版未包含白色选区")
            except Exception as exc:
                raise BusinessException(
                    f"精准擦除预检失败，未提交付费任务：{exc}", 422
                ) from exc
        return
    options = parameters.get("provider_options") or {}
    if not isinstance(options, dict) or set(options) - {"auto_detect"} or (
        "auto_detect" in options and type(options["auto_detect"]) is not bool
    ):
        raise BusinessException("字幕自动识别参数无效", 422)
    automatic = options.get("auto_detect") is True
    if task_type != "video_to_video":
        raise BusinessException("字幕修复只能使用视频编辑任务", 422)
    try:
        media_executable("ffmpeg")
        media_executable("ffprobe")
    except ValueError as exc:
        raise BusinessException(
            "字幕修复服务缺少FFmpeg或ffprobe有效配置，未提交付费任务", 503
        ) from exc
    videos = [
        item for item in files if item.get("role") in {"input_video", "reference_video"}
    ]
    masks = [item for item in files if item.get("role") == "reference_image"]
    if len(videos) != 1 or len(masks) != (0 if automatic else 1) or len(files) != (1 if automatic else 2):
        raise BusinessException("字幕修复需要一个原视频和一个精准蒙版", 422)
    video = videos[0]
    if not 0 < int(video.get("file_size") or 0) <= 256 * 1024 * 1024:
        raise BusinessException("字幕修复原视频须在256MB以内", 422)
    from applications.hidata_backend.shared.media.subtitle_mask_service import (
        download_public_media,
        load_subtitle_mask,
        normalize_subtitle_mask,
    )
    from applications.hidata_backend.shared.media.subtitle_output_service import (
        inspect_video,
    )

    try:
        with TemporaryDirectory(prefix="hidata-subtitle-preflight-") as temporary:
            source = Path(temporary) / "source.mp4"
            with source.open("xb") as stream:
                download_public_media(
                    video["public_url"],
                    destination=stream,
                    max_bytes=256 * 1024 * 1024,
                    timeout_seconds=60,
                    label="原视频预检",
                )
            report = inspect_video(source)
            if not 0 < report["duration"] <= 60:
                raise ValueError("字幕修复视频时长须在60秒以内")
            if automatic:
                if report["width"] * report["height"] > 1920 * 1080 or report["width"] % 2 or report["height"] % 2 or report["frames"] > 3600:
                    raise ValueError("自动字幕识别支持最高1080p、偶数宽高且不超过3600帧的视频")
                video["subtitle_preflight"] = report
                return
            _, mask_report = normalize_subtitle_mask(
                load_subtitle_mask(masks[0]["public_url"]),
                padding=0,
                expected_size=(report["width"], report["height"]),
            )
            video["subtitle_preflight"] = report
            masks[0]["subtitle_preflight"] = mask_report
    except Exception as exc:
        raise BusinessException(
            f"字幕修复预检失败，未提交付费任务：{exc}", 422
        ) from exc
