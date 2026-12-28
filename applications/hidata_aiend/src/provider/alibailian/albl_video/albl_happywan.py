from applications.hidata_backend.shared.providers import happywan
from applications.hidata_backend.shared.providers.token6688 import Token6688Error
from applications.hidata_aiend.src.utils.exception import BusinessException


class AlblHappyWan:
    model_code = happywan.MODEL_CODE
    uses_http_api = True
    http_submit_path = "/services/aigc/video-generation/video-synthesis"

    @classmethod
    def build_params(cls, request, context):
        if context.model_id != happywan.MODELS[cls.model_code]["model_id"]:
            raise BusinessException("HappyWan模型版本与计费配置不匹配", 400)
        try:
            return happywan.build_body(request.model_dump(), context.model_id)
        except Token6688Error as exc:
            raise BusinessException(str(exc), exc.status) from exc


class AlblHappyWanPrime(AlblHappyWan):
    model_code = happywan.PRIME_MODEL_CODE
