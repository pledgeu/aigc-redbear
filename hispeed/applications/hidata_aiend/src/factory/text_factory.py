from applications.hidata_aiend.src.factory.provider_factory import (
    ProviderFactory,
    lazy_provider,
)


class TextFactory(ProviderFactory):
    """Resolve text models through the provider-qualified registry."""

    def __init__(self) -> None:
        super().__init__(
            modality="text",
            model_label="文本",
            handlers={
                "azure_openai": lazy_provider(
                    "applications.hidata_aiend.src.provider.azure_openai.azure_text",
                    "azure_text",
                ),
                "huoshanfangzhou": lazy_provider(
                    "applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_text.hsfz_text",
                    "hsfz_text",
                ),
                "wavespeed": lazy_provider(
                    "applications.hidata_aiend.src.provider.wavespeed.ws_text.ws_text",
                    "ws_text",
                ),
                "alibailian": lazy_provider(
                    "applications.hidata_aiend.src.provider.alibailian.albl_text.albl_text",
                    "albl_text",
                ),
                "moma": lazy_provider(
                    "applications.hidata_aiend.src.provider.moma.mm_text.mm_text",
                    "mm_text",
                ),
                "moonshot": lazy_provider(
                    "applications.hidata_aiend.src.provider.moonshot.ms_text.ms_text",
                    "ms_text",
                ),
            },
        )


text_factory = TextFactory()
