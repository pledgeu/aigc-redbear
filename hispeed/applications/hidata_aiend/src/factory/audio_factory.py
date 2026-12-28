from applications.hidata_aiend.src.factory.provider_factory import (
    ProviderFactory,
    lazy_provider,
)


class AudioFactory(ProviderFactory):
    """Resolve audio models through the provider-qualified registry."""

    def __init__(self) -> None:
        super().__init__(
            modality="audio",
            model_label="音频",
            handlers={
                "token6688_audio": lazy_provider("applications.hidata_aiend.src.provider.token6688.audio", "suno_audio"),
                "huoshanfangzhou": lazy_provider(
                    "applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_audio.hsfz_audio",
                    "hsfz_audio",
                ),
                "wavespeed": lazy_provider(
                    "applications.hidata_aiend.src.provider.wavespeed.ws_audio.ws_audio",
                    "ws_audio",
                ),
                "alibailian": lazy_provider(
                    "applications.hidata_aiend.src.provider.alibailian.albl_audio.albl_audio",
                    "albl_audio",
                ),
                "moma": lazy_provider(
                    "applications.hidata_aiend.src.provider.moma.mm_audio.mm_audio",
                    "mm_audio",
                ),
            },
        )


audio_factory = AudioFactory()
