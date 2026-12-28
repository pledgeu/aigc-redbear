from __future__ import annotations

from typing import Any, ClassVar
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, model_validator


def validate_bounded_json(
    value: Any,
    *,
    max_depth: int = 12,
    max_array_items: int = 2000,
    max_object_keys: int = 256,
    max_string_length: int = 200_000,
    max_total_values: int = 20_000,
) -> Any:
    """拒绝虽然是合法 JSON、但不适合持久化或遍历的超大请求。"""
    remaining = max_total_values

    def visit(current: Any, depth: int) -> None:
        nonlocal remaining
        remaining -= 1
        if remaining < 0:
            raise ValueError("请求JSON包含过多字段或元素")
        if depth > max_depth:
            raise ValueError(f"请求JSON嵌套不能超过{max_depth}层")
        if isinstance(current, str):
            if len(current) > max_string_length:
                raise ValueError("请求JSON中的文本超过长度限制")
            return
        if isinstance(current, list):
            if len(current) > max_array_items:
                raise ValueError("请求JSON中的数组元素过多")
            for item in current:
                visit(item, depth + 1)
            return
        if isinstance(current, dict):
            if len(current) > max_object_keys:
                raise ValueError("请求JSON中的对象字段过多")
            for key, item in current.items():
                if not isinstance(key, str) or len(key) > 128:
                    raise ValueError("请求JSON包含无效字段名")
                visit(item, depth + 1)

    visit(value, 0)
    return value


def validate_media_url(value: str | None) -> str | None:
    """接受 HTTP(S)、站内鉴权媒体地址和资源 URI。"""
    if value is None:
        return None

    normalized = value.strip()
    if not normalized:
        return None
    if normalized.startswith(
        (
            "/api/upload/content/",
            "/api/upload/image-content",
            "/api/upload/media-content",
            "asset://",
        )
    ):
        return normalized

    parsed = urlparse(normalized)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("媒体地址必须是HTTP(S)、站内鉴权地址或asset URI")
    return normalized


class StrictRequestModel(BaseModel):
    """画布请求模型的统一严格校验策略。"""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        validate_assignment=True,
    )

    json_max_depth: ClassVar[int] = 12
    json_max_array_items: ClassVar[int] = 2000
    json_max_object_keys: ClassVar[int] = 256
    json_max_string_length: ClassVar[int] = 200_000
    json_max_total_values: ClassVar[int] = 20_000

    @classmethod
    def value_budget(cls, value: Any) -> int:
        return cls.json_max_total_values

    @model_validator(mode="before")
    @classmethod
    def validate_request_shape(cls, value: Any) -> Any:
        return validate_bounded_json(
            value,
            max_depth=cls.json_max_depth,
            max_array_items=cls.json_max_array_items,
            max_object_keys=cls.json_max_object_keys,
            max_string_length=cls.json_max_string_length,
            max_total_values=cls.value_budget(value),
        )
