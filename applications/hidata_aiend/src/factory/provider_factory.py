from __future__ import annotations

from importlib import import_module
from typing import Any

from applications.hidata_aiend.src.config.env import get_env
from applications.hidata_aiend.src.factory.model_registry import (
    ModelRegistry,
    model_registry,
)
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext


class LazyProviderHandler:
    """Import a provider implementation only when its model is invoked."""

    def __init__(
        self,
        module_path: str,
        attribute_name: str,
    ) -> None:
        self.module_path = module_path
        self.attribute_name = attribute_name
        self._handler: Any | None = None

    def load(self) -> Any:
        if self._handler is not None:
            return self._handler

        try:
            module = import_module(self.module_path)
        except ModuleNotFoundError as exc:
            raise RuntimeError(
                f"Provider依赖未安装：{self.module_path} ({exc.name})"
            ) from exc

        self._handler = getattr(module, self.attribute_name)
        return self._handler


def lazy_provider(
    module_path: str,
    attribute_name: str,
) -> LazyProviderHandler:
    return LazyProviderHandler(module_path, attribute_name)


class ProviderFactory:
    """Shared provider/model resolver used by all generation factories."""

    def __init__(
        self,
        *,
        modality: str,
        model_label: str,
        handlers: dict[str, Any],
        registry: ModelRegistry = model_registry,
    ) -> None:
        self.modality = modality
        self.model_label = model_label
        self.registry = registry
        self.models = registry.get_modality_models(modality)
        self.handlers = {key: handler for key, handler in handlers.items() if key in self.models}

    def get_model(self, model: str) -> tuple[Any, ProviderContext]:
        # Qualified references and durable job recovery never change providers.
        code = model.strip().lower()
        routing = self.registry.routing.get(self.modality, {}).get(code) if "/" not in code else None
        if routing:
            route = (get_env(routing["environment"]) or routing["default"]).strip().lower()
            if route not in routing["providers"]:
                raise RuntimeError(f"{routing['environment']} selects an unsupported provider")
            model = f"{route}/{code}"
        resolved = self.registry.resolve(
            self.modality, model, model_label=self.model_label
        )
        handler = self.handlers.get(resolved.provider_code)
        if handler is None:
            raise RuntimeError(
                f"{self.model_label}Provider尚未注册：{resolved.provider_code}"
            )
        if isinstance(handler, LazyProviderHandler):
            handler = handler.load()
        if not callable(getattr(handler, "generate", None)):
            raise RuntimeError(
                f"{self.model_label}Provider尚未实现：{resolved.provider_code}"
            )

        model_id = get_env(resolved.model_env) or resolved.model_default
        if not isinstance(model_id, str) or not model_id.strip():
            raise RuntimeError(
                f"{self.model_label}模型环境变量未配置：{resolved.model_env}"
            )
        context = ProviderContext(
            provider_code=resolved.provider_code,
            model_code=resolved.handler_model_code,
            model_id=model_id.strip(),
            model_ref=resolved.model_ref,
        )
        return handler, context
