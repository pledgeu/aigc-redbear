from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import jwt

from applications.hidata_backend.hidata_canvas_backend.src.client.storage_function_client import (
    storage_function_client,
)
from applications.hidata_backend.hidata_canvas_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_canvas_backend.src.schema.upload_schema import (
    CanvasUploadConfirmSchema,
    CanvasUploadIssueSchema,
    CanvasUploadResultSchema,
    CanvasUploadSessionSchema,
)
from applications.hidata_backend.hidata_canvas_backend.src.utils.exception import (
    BusinessException,
)


class UploadService:
    TOKEN_TYPE = "canvas-direct-upload"

    @staticmethod
    def _media_type(content_type: str) -> str:
        return content_type.split("/", 1)[0]

    @staticmethod
    def _suffix(filename: str) -> str:
        suffix = Path(filename).suffix.lower()
        if not suffix or len(suffix) > 12 or not suffix[1:].isalnum():
            return ".bin"
        return suffix

    @classmethod
    def issue(
        cls, *, user_id: int, request: CanvasUploadIssueSchema
    ) -> CanvasUploadSessionSchema:
        object_key = (
            f"canvas/users/{user_id}/{datetime.now(UTC):%Y/%m/%d}/"
            f"{uuid4().hex}{cls._suffix(request.filename)}"
        )
        expires_at = datetime.now(UTC) + timedelta(minutes=15)
        claims = {
            "type": cls.TOKEN_TYPE,
            "sub": str(user_id),
            "object_key": object_key,
            "filename": request.filename,
            "content_type": request.content_type,
            "content_length": request.content_length,
            "exp": expires_at,
        }
        upload_token = jwt.encode(
            claims,
            settings.JWT_SECRET,
            algorithm=settings.JWT_ALGORITHM or "HS256",
        )
        session = storage_function_client.invoke(
            "issue_upload",
            {
                "object_key": object_key,
                "content_type": request.content_type,
                "content_length": request.content_length,
                "expires_in": 900,
            },
        )
        return CanvasUploadSessionSchema.model_validate(
            {**session, "upload_token": upload_token}
        )

    @classmethod
    def confirm(
        cls, *, user_id: int, request: CanvasUploadConfirmSchema
    ) -> CanvasUploadResultSchema:
        try:
            claims: dict[str, Any] = jwt.decode(
                request.upload_token,
                settings.JWT_SECRET,
                algorithms=[settings.JWT_ALGORITHM or "HS256"],
            )
        except jwt.PyJWTError as exc:
            raise BusinessException("上传凭证无效或已过期", status_code=401) from exc
        if claims.get("type") != cls.TOKEN_TYPE or claims.get("sub") != str(user_id):
            raise BusinessException("上传凭证不属于当前用户", status_code=403)

        verified = storage_function_client.invoke(
            "verify_upload",
            {
                "object_key": claims["object_key"],
                "content_length": claims["content_length"],
            },
        )
        if verified.get("status") != "completed":
            raise BusinessException("OSS 尚未确认收到文件", status_code=409)
        return CanvasUploadResultSchema(
            url=str(verified["object_url"]),
            key=str(claims["object_key"]),
            media_type=cls._media_type(str(claims["content_type"])),
            content_type=str(claims["content_type"]),
            filename=str(claims["filename"]),
            size=int(claims["content_length"]),
        )


upload_service = UploadService()
