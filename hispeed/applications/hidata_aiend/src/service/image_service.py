from applications.hidata_aiend.src.factory.image_factory import (
    image_factory,
)
from applications.hidata_aiend.src.schema.image_schema import (
    ImageGenerateRequest,
    ImageGenerateResponse,
)


class ImageService:
    """
    图片生成业务服务
    """

    def generate(self, request: ImageGenerateRequest) -> ImageGenerateResponse:
        """
        执行图片生成。

        1. 根据模型编码取得Provider
        2. 获取不可变ProviderContext
        3. 将公共请求和Provider上下文分别传入Provider
        """
        handler, context = image_factory.get_model(request.model)

        return handler.generate(request=request, context=context)


image_service = ImageService()
