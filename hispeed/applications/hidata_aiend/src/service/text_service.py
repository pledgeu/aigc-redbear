from applications.hidata_aiend.src.factory.prompt_factory import (
    prompt_factory,
)
from applications.hidata_aiend.src.factory.text_factory import (
    text_factory,
)
from applications.hidata_aiend.src.schema.text_schema import (
    TextGenerateRequest,
    TextGenerateResponse,
)
from applications.hidata_aiend.src.utils.exception import (
    BusinessException,
)


class TextService:
    """
    文本生成业务服务
    """

    DEFAULT_PROMPT_KEY = "optimizer"

    @staticmethod
    def _resolve_system_prompt(request: TextGenerateRequest) -> str:
        """
        解析最终使用的系统提示词。

        优先级：
        1. 调用方传入的system_prompt
        2. prompt_key对应的平台模板
        3. 默认optimizer模板
        """
        if request.system_prompt is not None:
            system_prompt = request.system_prompt.strip()

            if not system_prompt:
                raise BusinessException(
                    message="system_prompt不能为空", status_code=400
                )

            return system_prompt

        prompt_key = request.prompt_key or TextService.DEFAULT_PROMPT_KEY

        return prompt_factory.get_prompt(category="text", prompt_key=prompt_key)

    def generate(self, request: TextGenerateRequest) -> TextGenerateResponse:
        """
        执行文本生成。

        1. 解析平台系统提示词
        2. 获取Provider及其上下文
        3. 创建Provider内部请求副本
        4. 调用Provider
        """
        system_prompt = self._resolve_system_prompt(request)

        handler, context = text_factory.get_model(request.model)

        if request.images and (
            (context.provider_code, context.model_code) not in {
                ("huoshanfangzhou", "doubao-seed-2-1-pro"),
                ("moonshot", "kimi-k3"), ("moonshot", "kimi-k3.1-pro"),
            }
        ):
            raise BusinessException("当前文本模型尚未适配图片理解输入", 422)

        provider_request = request.model_copy(update={"system_prompt": (system_prompt)})

        return handler.generate(request=provider_request, context=context)


text_service = TextService()
