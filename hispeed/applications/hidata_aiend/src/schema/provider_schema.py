from dataclasses import dataclass, field
from typing import Any, Literal

ProviderJobState = Literal["submitted", "processing", "completed"]


@dataclass(frozen=True, slots=True)
class ProviderJobResponse:
    """供应商异步任务的统一内部响应。"""

    state: ProviderJobState
    provider_task_id: str
    poll_after_seconds: int | None = None
    provider_state: dict[str, Any] = field(default_factory=dict)
    result: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class ProviderContext:
    """
    Provider调用上下文

    保存Factory解析后的模型路由结果。

    provider_code：
        供应商编码，例如huoshanfangzhou。

    model_code：
        平台模型编码，
        例如doubao-seed-2-1-pro。

    model_id：
        供应商真实模型ID，
        例如doubao-seed-2-1-pro-260628。

    model_ref：
        注册表中的规范模型标识，格式为provider/model。
    """

    provider_code: str

    model_code: str

    model_id: str

    model_ref: str | None = None

    def __post_init__(self):
        """
        清理并校验上下文字段
        """
        provider_code = self.provider_code.strip()

        model_code = self.model_code.strip()

        model_id = self.model_id.strip()

        model_ref = (
            self.model_ref.strip()
            if isinstance(self.model_ref, str)
            else f"{provider_code}/{model_code}"
        )

        if not provider_code:
            raise ValueError("provider_code不能为空")

        if not model_code:
            raise ValueError("model_code不能为空")

        if not model_id:
            raise ValueError("model_id不能为空")

        if not model_ref or "/" not in model_ref:
            raise ValueError("model_ref必须使用provider/model格式")

        # frozen=True时需要通过object.__setattr__
        # 完成初始化阶段的标准化。
        object.__setattr__(self, "provider_code", provider_code)

        object.__setattr__(self, "model_code", model_code)

        object.__setattr__(self, "model_id", model_id)

        object.__setattr__(self, "model_ref", model_ref)
