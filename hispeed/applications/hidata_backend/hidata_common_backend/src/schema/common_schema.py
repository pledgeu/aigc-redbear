from typing import Any

from pydantic import BaseModel


class ResponseApi[T](BaseModel):
    code: int = 200

    message: str = "操作成功"

    success: bool = True

    data: T | None = None


def success_response(data: Any = None, message: str = "操作成功"):
    return ResponseApi(code=200, message=message, success=True, data=data)


def error_response(message: str = "操作失败", code: int = 400):
    return ResponseApi(code=code, message=message, success=False, data=None)
