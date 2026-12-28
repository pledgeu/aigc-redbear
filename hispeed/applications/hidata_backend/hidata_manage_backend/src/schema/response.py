from typing import Any, Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class ResponseApi(BaseModel, Generic[T]):
    code: int = 200
    message: str = "操作成功"
    success: bool = True
    data: T | None = None


def success_response(data: Any = None, message: str = "操作成功"):
    return ResponseApi(data=data, message=message)


def error_response(message: str, code: int):
    return ResponseApi(code=code, message=message, success=False)
