from typing import Any

from pydantic import BaseModel


class ResponseApi[T](BaseModel):
    """
    Canvas Backend 统一接口响应结构。
    """

    code: int = 200
    message: str = "操作成功"
    success: bool = True
    data: T | None = None


def success_response(
    data: Any = None,
    message: str = "操作成功",
) -> ResponseApi[Any]:
    """
    创建成功响应。
    """
    return ResponseApi(
        code=200,
        message=message,
        success=True,
        data=data,
    )


def error_response(
    message: str = "操作失败",
    code: int = 400,
) -> ResponseApi[Any]:
    """
    创建失败响应。
    """
    return ResponseApi(
        code=code,
        message=message,
        success=False,
        data=None,
    )
