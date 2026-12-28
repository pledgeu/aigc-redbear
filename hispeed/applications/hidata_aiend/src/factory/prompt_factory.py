from typing import Any

from applications.hidata_aiend.src.config.yaml_loader import (
    yaml_loader,
)
from applications.hidata_aiend.src.utils.exception import (
    BusinessException,
)


class PromptFactory:
    """
    平台提示词模板工厂。

    负责：
    1. 加载提示词配置
    2. 校验提示词配置结构
    3. 根据分类和模板编码取得系统提示词
    """

    def __init__(self, filename: str = "prompt.yaml"):
        config = yaml_loader.load(filename)

        if not isinstance(config, dict):
            raise RuntimeError("提示词配置文件格式不正确")

        self.config: dict[
            str,
            Any,
        ] = config

    @staticmethod
    def _normalize_key(value: str, field_name: str) -> str:
        """
        标准化提示词分类或模板编码
        """
        if not isinstance(value, str):
            raise BusinessException(
                message=f"{field_name}必须是字符串", status_code=400
            )

        normalized_value = value.strip().lower()

        if not normalized_value:
            raise BusinessException(message=f"{field_name}不能为空", status_code=400)

        return normalized_value

    def get_prompt(self, category: str, prompt_key: str) -> str:
        """
        根据分类和模板编码取得系统提示词
        """
        category = self._normalize_key(category, "提示词分类")

        prompt_key = self._normalize_key(prompt_key, "提示词模板编码")

        category_config = self.config.get(category)

        if not isinstance(category_config, dict):
            raise BusinessException(
                message=(f"不支持的提示词分类：{category}"), status_code=400
            )

        prompt_config = category_config.get(prompt_key)

        if prompt_config is None:
            raise BusinessException(
                message=(f"提示词模板不存在：{category}/{prompt_key}"), status_code=400
            )

        if not isinstance(prompt_config, dict):
            raise RuntimeError(f"提示词模板配置格式不正确：{category}/{prompt_key}")

        system_prompt = prompt_config.get("system_prompt")

        if not isinstance(system_prompt, str):
            raise RuntimeError(f"提示词模板缺少system_prompt：{category}/{prompt_key}")

        system_prompt = system_prompt.strip()

        if not system_prompt:
            raise RuntimeError(
                f"提示词模板system_prompt不能为空：{category}/{prompt_key}"
            )

        return system_prompt


prompt_factory = PromptFactory()
