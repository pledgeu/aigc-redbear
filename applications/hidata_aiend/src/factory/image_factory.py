from applications.hidata_aiend.src.factory.provider_factory import (
    ProviderFactory,
    lazy_provider,
)


class ImageFactory(ProviderFactory):
    """Resolve image models through the provider-qualified registry."""

    def __init__(self) -> None:
        super().__init__(
            modality="image",
            model_label="图片",
            handlers={
                "apiyi": lazy_provider(
                    "applications.hidata_aiend.src.provider.apiyi.apiyi_image", "apiyi_image"
                ),
                "tencent_vod": lazy_provider("applications.hidata_aiend.src.provider.tencent_vod.media", "vod_image"),
                "azure_openai": lazy_provider(
                    "applications.hidata_aiend.src.provider.azure_openai.azure_image",
                    "azure_image",
                ),
                "tencent_tokenhub": lazy_provider(
                    "applications.hidata_aiend.src.provider.tencent_tokenhub.tencent_image",
                    "tencent_image",
                ),
                "huoshanfangzhou": lazy_provider(
                    "applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_image.hsfz_image",
                    "hsfz_image",
                ),
                "wavespeed": lazy_provider(
                    "applications.hidata_aiend.src.provider.wavespeed.ws_image.ws_image",
                    "ws_image",
                ),
                "alibailian": lazy_provider(
                    "applications.hidata_aiend.src.provider.alibailian.albl_image.albl_image",
                    "albl_image",
                ),
                "moma": lazy_provider(
                    "applications.hidata_aiend.src.provider.moma.mm_image.mm_image",
                    "mm_image",
                ),
                "keling": lazy_provider(
                    "applications.hidata_aiend.src.provider.keling.kl_image.kl_image",
                    "kl_image",
                ),
                "spacex_ai": lazy_provider(
                    "applications.hidata_aiend.src.provider.spacex_ai.sa_image.sa_image",
                    "sa_image",
                ),
            },
        )


    def get_model(self, model: str):
        handler, context = super().get_model(model)
        if context.provider_code == "apiyi" and context.model_code.startswith("grok-image"):
            from applications.hidata_aiend.src.provider.apiyi.grok import grok_image
            return grok_image, context
        if context.provider_code == "wavespeed" and context.model_code.startswith("ws-grok-image"):
            from applications.hidata_aiend.src.provider.wavespeed.ws_image.ws_grok_imagine import ws_grok_image
            handler = ws_grok_image
        return handler, context


image_factory = ImageFactory()
