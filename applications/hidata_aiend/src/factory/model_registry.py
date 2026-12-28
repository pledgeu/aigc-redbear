from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from applications.hidata_aiend.src.config.yaml_loader import yaml_loader
from applications.hidata_aiend.src.utils.exception import BusinessException


@dataclass(frozen=True, slots=True)
class ResolvedModel:
    """A validated model route resolved from the v2 registry."""

    modality: str
    provider_code: str
    model_code: str
    handler_model_code: str
    model_env: str
    model_default: str = ""

    @property
    def model_ref(self) -> str:
        return f"{self.provider_code}/{self.model_code}"


class ModelRegistry:
    """Resolve provider-qualified model references from ``model.yaml``."""

    SCHEMA_VERSION = 2
    MODALITIES = {"text", "image", "video", "audio"}

    def __init__(self, config: dict[str, Any] | None = None) -> None:
        loaded_config = config if config is not None else yaml_loader.load("model.yaml")
        if not isinstance(loaded_config, dict):
            raise RuntimeError("模型配置文件格式不正确")
        if loaded_config.get("schema_version") != self.SCHEMA_VERSION:
            raise RuntimeError(f"model.yaml schema_version必须为{self.SCHEMA_VERSION}")

        models = loaded_config.get("models")
        if not isinstance(models, dict):
            raise RuntimeError("模型配置缺少models节点")

        self.defaults = loaded_config.get("defaults", {})
        self.routing = loaded_config.get("routing", {})
        self._models: dict[str, dict[str, dict[str, dict[str, Any]]]] = {}
        self._unqualified_index: dict[str, dict[str, list[ResolvedModel]]] = {}
        for modality in self.MODALITIES:
            providers = models.get(modality)
            if not isinstance(providers, dict):
                raise RuntimeError(f"模型配置缺少models.{modality}节点")
            self._models[modality] = self._validate_modality(modality, providers)
            self._unqualified_index[modality] = self._build_index(modality)

    def resolve(
        self, modality: str, model_reference: str, *, model_label: str = ""
    ) -> ResolvedModel:
        label = f"{model_label}模型" if model_label else "模型"
        if modality not in self.MODALITIES:
            raise RuntimeError(f"不支持的模型模态：{modality}")
        if not isinstance(model_reference, str):
            raise BusinessException(f"{label}标识必须是字符串", 400)

        normalized_reference = model_reference.strip().lower()
        if not normalized_reference:
            raise BusinessException(f"{label}标识不能为空", 400)

        if "/" in normalized_reference:
            provider_code, model_code = normalized_reference.split("/", 1)
            if not provider_code or not model_code or "/" in model_code:
                raise BusinessException(f"{label}标识格式必须为provider/model", 400)
            resolved = self._resolve_qualified(modality, provider_code, model_code)
            if resolved is None:
                raise BusinessException(f"不支持的{label}：{normalized_reference}", 400)
            return resolved

        matches = self._unqualified_index[modality].get(normalized_reference, [])
        if not matches:
            raise BusinessException(f"不支持的{label}：{normalized_reference}", 400)
        if len(matches) > 1:
            default_provider = self.defaults.get(modality, {}).get(normalized_reference)
            if default_provider:
                selected = next((item for item in matches if item.provider_code == default_provider), None)
                if selected is not None:
                    return selected
            candidates = ", ".join(item.model_ref for item in matches)
            raise BusinessException(
                f"{label}名称存在多个供应商，请使用provider/model：{candidates}", 400
            )
        return matches[0]

    def get_modality_models(
        self, modality: str
    ) -> dict[str, dict[str, dict[str, Any]]]:
        if modality not in self.MODALITIES:
            raise RuntimeError(f"不支持的模型模态：{modality}")
        return self._models[modality]

    def _validate_modality(
        self, modality: str, providers: dict[Any, Any]
    ) -> dict[str, dict[str, dict[str, Any]]]:
        normalized_providers: dict[str, dict[str, dict[str, Any]]] = {}
        for raw_provider, raw_models in providers.items():
            provider_code = self._normalize_key(raw_provider, "供应商")
            if provider_code in normalized_providers:
                raise RuntimeError(f"供应商编码重复：{provider_code}")
            if not isinstance(raw_models, dict) or not raw_models:
                raise RuntimeError(f"models.{modality}.{provider_code}必须包含模型配置")

            normalized_models: dict[str, dict[str, Any]] = {}
            for raw_model, raw_config in raw_models.items():
                model_code = self._normalize_key(raw_model, "模型")
                if model_code in normalized_models:
                    raise RuntimeError(f"模型编码重复：{provider_code}/{model_code}")
                if not isinstance(raw_config, dict):
                    raise RuntimeError(
                        f"模型配置格式不正确：{provider_code}/{model_code}"
                    )
                model_env = raw_config.get("model_env")
                if not isinstance(model_env, str) or not model_env.strip():
                    raise RuntimeError(
                        f"模型未正确配置model_env：{provider_code}/{model_code}"
                    )
                handler_model_code = raw_config.get("handler_model_code", model_code)
                if (
                    not isinstance(handler_model_code, str)
                    or not handler_model_code.strip()
                ):
                    raise RuntimeError(
                        f"handler_model_code格式不正确：{provider_code}/{model_code}"
                    )
                normalized_models[model_code] = {
                    "model_env": model_env.strip(),
                    "model_default": str(raw_config.get("model_default") or "").strip(),
                    "handler_model_code": handler_model_code.strip().lower(),
                }
            normalized_providers[provider_code] = normalized_models
        return normalized_providers

    def _build_index(self, modality: str) -> dict[str, list[ResolvedModel]]:
        index: dict[str, list[ResolvedModel]] = {}
        for provider_code, models in self._models[modality].items():
            for model_code, config in models.items():
                resolved = ResolvedModel(
                    modality=modality,
                    provider_code=provider_code,
                    model_code=model_code,
                    handler_model_code=config["handler_model_code"],
                    model_env=config["model_env"],
                    model_default=config.get("model_default", ""),
                )
                index.setdefault(model_code, []).append(resolved)
        for matches in index.values():
            matches.sort(key=lambda item: item.model_ref)
        return index

    def _resolve_qualified(
        self, modality: str, provider_code: str, model_code: str
    ) -> ResolvedModel | None:
        provider_models = self._models[modality].get(provider_code)
        if provider_models is None:
            return None
        config = provider_models.get(model_code)
        if config is None:
            return None
        return ResolvedModel(
            modality=modality,
            provider_code=provider_code,
            model_code=model_code,
            handler_model_code=config["handler_model_code"],
            model_env=config["model_env"],
                    model_default=config.get("model_default", ""),
        )

    @staticmethod
    def _normalize_key(value: Any, label: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise RuntimeError(f"{label}编码必须是非空字符串")
        normalized = value.strip().lower()
        if "/" in normalized:
            raise RuntimeError(f"{label}编码不能包含/：{normalized}")
        return normalized


model_registry = ModelRegistry()
