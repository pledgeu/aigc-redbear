from applications.hidata_aiend.src.provider.moonshot.ms_text.ms_kimi_k3 import MsKimiK3


class MsKimiK31Pro(MsKimiK3):
    """K3.1 Pro shares the K3 credentials and Chat Completions contract."""

    model_code = "kimi-k3.1-pro"
    display_name = "Kimi K3.1 Pro"

    @staticmethod
    def _build_messages(request):
        # K3.1 Pro accepts image bytes, not public image URLs. Keep the unified
        # API's URL contract and use the existing DNS-pinned public downloader.
        import base64
        import io
        from PIL import Image, UnidentifiedImageError
        from applications.hidata_backend.shared.media.subtitle_mask_service import download_public_media
        from applications.hidata_aiend.src.utils.exception import BusinessException

        messages = MsKimiK3._build_messages(request)
        if not request.images:
            return messages
        content = messages[-1]["content"]
        for part in content[1:]:
            url = part["image_url"]["url"]
            if url.startswith("data:image/"):
                raw = base64.b64decode(url.split(",", 1)[1], validate=True)
            else:
                raw = download_public_media(url, max_bytes=20 * 1024 * 1024,
                                            timeout_seconds=30, label="Kimi参考图片")
            try:
                with Image.open(io.BytesIO(raw)) as image:
                    if image.format not in {"PNG", "JPEG", "WEBP"} or getattr(image, "n_frames", 1) != 1:
                        raise BusinessException("Kimi参考图片需为单帧PNG、JPEG或WebP", 400)
                    mime = Image.MIME[image.format]
                    image.verify()
            except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
                raise BusinessException("Kimi参考图片无法解码", 400) from exc
            part["image_url"]["url"] = f"data:{mime};base64,{base64.b64encode(raw).decode()}"
        return messages
