"""RayiX MiniMax v2 uses the same durable decoding contract as official H3."""

from applications.hidata_aiend.src.provider.minimax.mx_video.mx_h3 import MxH3
from applications.hidata_aiend.src.provider.minimax.mx_video.mx_video import MxVideo
from applications.hidata_aiend.src.provider.rayix.rayix_transport import RayixTransport
from applications.hidata_aiend.src.utils.exception import BusinessException


class RayixH3(MxH3):
    model_code = "rayix-minimax-h3"
    SUPPORTED_RESOLUTIONS = {"768p": "768P"}

    @classmethod
    def build_params(cls, request, context):
        if request.resolution is None:
            request = request.model_copy(update={"resolution": "768p"})
        return super().build_params(request, context)


class RayixMiniMax(MxVideo):
    MODEL_HANDLERS = {RayixH3.model_code: RayixH3}
    client = RayixTransport(minimax=True)

    def submit_job(self, request, context):
        try:
            return super().submit_job(request, context)
        except BusinessException as exc:
            if exc.status_code >= 500:
                raise BusinessException(
                    "RayiX H3提交结果不确定，禁止自动重复提交", 424
                ) from None
            raise


rayix_minimax = RayixMiniMax()
