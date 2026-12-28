import io

from urllib.parse import quote

from applications.hidata_aiend.src.provider.wavespeed.ws_client import ws_client
from applications.hidata_aiend.src.schema.provider_schema import ProviderJobResponse
from applications.hidata_aiend.src.utils.exception import BusinessException


class WsVideo:
    """Dedicated masked repair transport; completion still requires local compositing."""

    def generate(self, request, context):
        raise BusinessException("视频修复必须使用持久任务及局部合成流程", 422)

    def submit_job(self, request, context):
        if context.model_code != "video-subtitle-erase":
            raise BusinessException("当前WaveSpeed视频模型尚未适配", 422)
        options = request.provider_options or {}
        if not isinstance(options, dict) or set(options) - {"auto_detect"} or (
            "auto_detect" in options and type(options["auto_detect"]) is not bool
        ):
            raise BusinessException("字幕自动识别参数无效", 422)
        automatic = options.get("auto_detect") is True
        if len(request.videos) != 1 or len(request.images) != (0 if automatic else 1) or request.audios:
            raise BusinessException("视频字幕修复需要一段视频和一张精准PNG蒙版", 422)
        if (
            any(
                getattr(request, key) is not None
                for key in (
                    "ratio",
                    "resolution",
                    "duration",
                    "fps",
                    "seed",
                    "generate_audio",
                    "watermark",
                    "guidance_scale",
                    "negative_prompt",
                )
            )
        ):
            raise BusinessException("视频修复不能携带普通生视频参数", 422)
        from applications.hidata_backend.shared.media.errors import MediaProcessingError
        from applications.hidata_backend.shared.media.subtitle_mask_service import (
            load_subtitle_mask,
            normalize_subtitle_mask,
        )

        automatic_state = None
        source_url = request.videos[0]
        try:
            if automatic:
                from applications.hidata_aiend.src.service.subtitle_auto_service import prepare_auto_subtitles
                mask_bytes, mask_report, automatic_state = prepare_auto_subtitles(source_url, ws_client)
                source_url = automatic_state["source_url"]
            else:
                mask_bytes, mask_report = normalize_subtitle_mask(
                    load_subtitle_mask(request.images[0].url), padding=0
                )
        except MediaProcessingError as exc:
            raise BusinessException(exc.message, 422) from exc
        # Snapshot the checked mask, so mutation/expiry of the original URL
        # cannot change the paid repair after our validation.
        mask_stream = io.BytesIO(mask_bytes)
        mask_stream.name = "subtitle-mask.png"
        mask_url = ws_client.upload(mask_stream, timeout=30)
        payload = {
            "video": source_url,
            "mask_image": mask_url,
            "prompt": request.prompt,
            "enable_base64_output": False,
        }
        data = ws_client._unwrap_data(
            ws_client.request("POST", context.model_id, json=payload)
        )
        identifier = str(data.get("id") or "").strip()
        if not identifier:
            raise BusinessException("视频修复未返回任务标识", 502)
        return ProviderJobResponse(
            state="submitted",
            provider_task_id=identifier,
            provider_state={
                "requires_mask_compositing": True,
                "mask_preflight": mask_report,
                **({"automatic_repair": automatic_state} if automatic_state else {}),
            },
            poll_after_seconds=3,
        )

    def poll_job(self, identifier, provider_state, context):
        data = ws_client._unwrap_data(
            ws_client.request("GET", f"predictions/{quote(identifier, safe='')}/result")
        )
        if str(data.get("id") or "") != identifier:
            raise BusinessException("视频修复任务标识不匹配", 502)
        status = str(data.get("status") or "").lower()
        if status in ws_client.TERMINAL_FAILURE_STATUSES:
            from applications.hidata_aiend.src.utils.provider_terminal import terminal_provider_error
            raise BusinessException("视频字幕修复任务失败", 422, provider_error=terminal_provider_error(
                provider_task_id=identifier, provider_status=status))
        if status != "completed":
            if status not in {"created", "queued", "pending", "processing"}:
                raise BusinessException("视频修复任务状态无效", 502)
            return ProviderJobResponse(
                state="processing",
                provider_task_id=identifier,
                provider_state=provider_state,
                poll_after_seconds=3,
            )
        outputs = data.get("outputs")
        if (
            not isinstance(outputs, list)
            or len(outputs) != 1
            or not isinstance(outputs[0], str)
            or not outputs[0].startswith("https://")
        ):
            raise BusinessException("视频修复结果不是单个HTTPS视频", 502)
        return ProviderJobResponse(
            state="completed",
            provider_task_id=identifier,
            provider_state=provider_state,
            result={
                "provider_name": context.provider_code,
                "provider_task_id": identifier,
                "model": context.model_id,
                "videos": [{"url": outputs[0]}],
                "provider_metadata": {"requires_mask_compositing": True},
                "usage": data.get("usage"),
            },
        )


ws_video = WsVideo()
