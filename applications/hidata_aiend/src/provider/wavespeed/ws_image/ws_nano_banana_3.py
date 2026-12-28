from applications.hidata_backend.shared.providers import nano_banana_3 as nano
from applications.hidata_backend.shared.providers.token6688 import Token6688Error
from applications.hidata_aiend.src.utils.exception import BusinessException


class WsNanoBanana3T2I:
    model_code = nano.TEXT

    @classmethod
    def build_params(cls, request, context):
        if context.model_id.strip("/") != nano.MODEL_IDS[cls.model_code]:
            raise BusinessException("Nano Banana 3模型配置与文生/编辑模式不匹配", 400)
        try:
            return nano.build_body(request.model_dump(), edit=cls.model_code == nano.EDIT)
        except Token6688Error as exc:
            raise BusinessException(str(exc), exc.status) from exc


class WsNanoBanana3Edit(WsNanoBanana3T2I):
    model_code = nano.EDIT
