from applications.hidata_aiend.src.factory.audio_factory import (
    audio_factory,
)
from applications.hidata_aiend.src.schema.audio_schema import (
    AudioGenerateRequest,
    AudioGenerateResponse,
)


class AudioService:
    """
    音频生成业务层。
    """

    def generate(self, request: AudioGenerateRequest) -> AudioGenerateResponse:
        """
        根据平台模型编码选择Provider并生成音频。
        """
        handler, context = audio_factory.get_model(request.model)

        return handler.generate(request=request, context=context)


audio_service = AudioService()
