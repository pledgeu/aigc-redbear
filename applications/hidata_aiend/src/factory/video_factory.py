from applications.hidata_aiend.src.factory.provider_factory import (
    ProviderFactory,
    lazy_provider,
)


class VideoFactory(ProviderFactory):
    """Resolve video models through the provider-qualified registry."""

    def __init__(self) -> None:
        super().__init__(
            modality="video",
            model_label="视频",
            handlers={
                "hispeed": lazy_provider("applications.hidata_aiend.src.provider.hispeed.video", "hispeed_video"),
                "dreamkey": lazy_provider("applications.hidata_aiend.src.provider.dreamkey.video", "dreamkey_video"),
                "token6688_video_stable": lazy_provider("applications.hidata_aiend.src.provider.token6688.video", "stable_token_video"),
                "token6688_video": lazy_provider("applications.hidata_aiend.src.provider.token6688.video", "token_video"),
                "token6688": lazy_provider("applications.hidata_aiend.src.provider.token6688.magi_video", "magi_video"),
                "xiaojuzi": lazy_provider("applications.hidata_aiend.src.provider.xiaojuzi.xiaojuzi_video", "xiaojuzi_video"),
                "apiyi": lazy_provider("applications.hidata_aiend.src.provider.apiyi.grok", "grok_video"),
                "jinchuan": lazy_provider(
                    "applications.hidata_aiend.src.provider.jinchuan.jinchuan_video",
                    "jinchuan_video",
                ),
                "tencent_vod": lazy_provider("applications.hidata_aiend.src.provider.tencent_vod.media", "vod_video"),
                "rayix": lazy_provider(
                    "applications.hidata_aiend.src.provider.rayix.rayix_video",
                    "rayix_video",
                ),
                "tencent_tokenhub": lazy_provider(
                    "applications.hidata_aiend.src.provider.tencent_tokenhub.tencent_video",
                    "tencent_video",
                ),
                "huoshanfangzhou": lazy_provider(
                    "applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_video.hsfz_video",
                    "hsfz_video",
                ),
                "wavespeed": lazy_provider(
                    "applications.hidata_aiend.src.provider.wavespeed.ws_video.ws_video",
                    "ws_video",
                ),
                "alibailian": lazy_provider(
                    "applications.hidata_aiend.src.provider.alibailian.albl_video.albl_video",
                    "albl_video",
                ),
                "moma": lazy_provider(
                    "applications.hidata_aiend.src.provider.moma.mm_video.mm_video",
                    "mm_video",
                ),
                "minimax": lazy_provider(
                    "applications.hidata_aiend.src.provider.minimax.mx_video.mx_video",
                    "mx_video",
                ),
                "osprey": lazy_provider(
                    "applications.hidata_aiend.src.provider.osprey.osprey_video",
                    "osprey_video",
                ),
                "oasis": lazy_provider(
                    "applications.hidata_aiend.src.provider.oasis.oas_video.oas_video",
                    "oas_video",
                ),
                "keling": lazy_provider(
                    "applications.hidata_aiend.src.provider.keling.kl_video.kl_video",
                    "kl_video",
                ),
                "spacex_ai": lazy_provider(
                    "applications.hidata_aiend.src.provider.spacex_ai.sa_video.sa_video",
                    "sa_video",
                ),
            },
        )


    def get_model(self, model: str):
        handler, context = super().get_model(model)
        if context.provider_code == "xiaojuzi" and context.model_code == "xiaojuzi-seedance-2-5-stable":
            from applications.hidata_aiend.src.provider.xiaojuzi.xiaojuzi_video import xiaojuzi_stable_video
            handler = xiaojuzi_stable_video
        if context.provider_code == "xiaojuzi" and context.model_code == "xiaojuzi-seedance-2-5-480p-a1":
            from applications.hidata_aiend.src.provider.xiaojuzi.xiaojuzi_video import xiaojuzi_a1_video
            handler = xiaojuzi_a1_video
        if context.provider_code == "wavespeed" and context.model_code.startswith("ws-grok-video"):
            from applications.hidata_aiend.src.provider.wavespeed.ws_video.ws_grok_imagine import ws_grok_video
            handler = ws_grok_video
        if context.provider_code == "rayix" and context.model_code == "rayix-minimax-h3":
            from applications.hidata_aiend.src.provider.rayix.rayix_minimax import rayix_minimax
            handler = rayix_minimax
        if context.provider_code == "xiaojuzi" and context.model_code == "xiaojuzi-seedance-2-5-full":
            from applications.hidata_aiend.src.provider.xiaojuzi.xiaojuzi_video import xiaojuzi_full_video
            handler = xiaojuzi_full_video
        return handler, context


video_factory = VideoFactory()
