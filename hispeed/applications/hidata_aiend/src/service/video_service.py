from applications.hidata_aiend.src.factory.video_factory import (
    video_factory,
)
from applications.hidata_aiend.src.schema.video_schema import (
    VideoGenerateRequest,
    VideoGenerateResponse,
)


class VideoService:
    """
    视频生成业务服务
    """

    def generate(self, request: VideoGenerateRequest) -> VideoGenerateResponse:
        """
        执行视频生成。

        1. 根据模型编码取得Provider
        2. 获取不可变ProviderContext
        3. 将公共请求和Provider上下文分别传入Provider
        """
        handler, context = video_factory.get_model(request.model)

        return handler.generate(request=request, context=context)


video_service = VideoService()
