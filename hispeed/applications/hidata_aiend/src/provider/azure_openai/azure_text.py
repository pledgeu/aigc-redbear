"""Azure GPT-6 Astra through the deployment-based Chat Completions API."""

from __future__ import annotations

from urllib.parse import quote

import requests

from applications.hidata_aiend.src.config.env import get_env
from applications.hidata_aiend.src.schema.text_schema import TextGenerateResponse
from applications.hidata_aiend.src.utils.exception import BusinessException


class AzureText:
    @staticmethod
    def build_params(request, context):
        if context.model_code != "gpt-6-astra":
            raise BusinessException("Azure文本模型尚未注册", 400)
        if not request.thinking or request.reasoning_effort not in (
            None,
            "low",
            "medium",
            "high",
        ):
            raise BusinessException(
                "Astra当前文本通道支持low、medium、high思考强度，不能关闭思考", 400
            )
        if (
            request.provider_options
            or request.stop
            or request.frequency_penalty is not None
            or request.presence_penalty is not None
            or request.logprobs
            or request.top_logprobs is not None
        ):
            raise BusinessException("Astra当前文本通道不支持这些扩展参数", 400)
        limit = request.max_completion_tokens or request.max_tokens or 8192
        if limit > 128000:
            raise BusinessException("Astra生成总Token上限不能超过128000", 400)
        messages = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        content = request.prompt
        if request.images:
            content = [{"type": "text", "text": request.prompt}] + [
                {"type": "image_url", "image_url": {"url": url}}
                for url in request.images
            ]
        messages.append({"role": "user", "content": content})
        params = {
            "model": context.model_id,
            "messages": messages,
            "stream": False,
            "max_completion_tokens": limit,
            "reasoning_effort": request.reasoning_effort or "low",
        }
        # Only forward intentional sampling overrides, not generic schema defaults.
        for field in ("temperature", "top_p", "response_format"):
            if (
                field in request.model_fields_set
                and getattr(request, field) is not None
            ):
                params[field] = getattr(request, field)
        return params

    def generate(self, request, context):
        from applications.hidata_aiend.src.provider.azure_openai.azure_image import (
            AzureImage,
        )

        params = self.build_params(request, context)
        endpoint, key, _ = AzureImage.connection_config()
        version = (
            get_env("AZURE_OPENAI_TEXT_API_VERSION") or "2024-12-01-preview"
        ).strip()
        url = f"{endpoint}/openai/deployments/{quote(context.model_id, safe='')}/chat/completions"
        try:
            response = requests.post(
                url,
                params={"api-version": version},
                headers={"api-key": key},
                json=params,
                timeout=(10, 600),
                allow_redirects=False,
            )
        except requests.RequestException:
            raise BusinessException(
                "Azure文本提交结果不确定，未自动重复提交", 424
            ) from None
        if response.status_code != 200:
            raise BusinessException(
                "Azure文本请求失败，请核查部署、配额与内容审核；未自动重复提交",
                424,
                provider_error={
                    "provider": "azure_openai",
                    "status_code": response.status_code,
                },
            )
        try:
            payload = response.json()
            choice = payload["choices"][0]
            content = choice["message"]["content"]
            if not isinstance(content, str) or not content.strip():
                raise ValueError("Missing text")
            usage = payload.get("usage")
            if isinstance(usage, dict):
                writes = (usage.get("prompt_tokens_details") or {}).get(
                    "cache_write_tokens", 0
                ) or 0
                usage["cache_write_tokens"] = writes
                usage["billing_input_tokens"] = max(
                    0, usage.get("prompt_tokens", 0) - writes
                )
            return TextGenerateResponse(
                provider_name=context.provider_code,
                provider_request_id=payload.get("id"),
                model=payload.get("model") or context.model_id,
                created=payload.get("created") or 0,
                content=content,
                finish_reason=choice.get("finish_reason"),
                usage=usage,
                provider_metadata={"model_code": context.model_code},
            )
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            raise BusinessException("Azure文本结果无效，未自动重复提交", 424) from None


azure_text = AzureText()
