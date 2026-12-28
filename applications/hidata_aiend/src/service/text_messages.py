from typing import Any

from applications.hidata_aiend.src.schema.text_schema import TextGenerateRequest


def build_text_messages(request: TextGenerateRequest) -> list[dict[str, Any]]:
    """Preserve text-only requests and encode owned image references explicitly."""
    messages: list[dict[str, Any]] = []
    if request.system_prompt:
        messages.append({"role": "system", "content": request.system_prompt})
    content: Any = request.prompt
    if request.images:
        content = [{"type": "text", "text": request.prompt}] + [
            {"type": "image_url", "image_url": {"url": url}}
            for url in request.images
        ]
    messages.append({"role": "user", "content": content})
    return messages
