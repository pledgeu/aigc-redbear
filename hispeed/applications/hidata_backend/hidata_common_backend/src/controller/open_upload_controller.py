from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, ConfigDict, Field

from ..config.django_config import django_db_connection
from .open_platform_controller import PlatformRoute, by_key, by_app, by_session
from ..service import open_upload_service as uploads


class UploadTicketRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str = Field(min_length=1, max_length=255)
    size: int = Field(strict=True, gt=0, le=200 * 1024 * 1024)
    content_type: str | None = Field(default=None, max_length=100)


router = APIRouter(prefix="/api/open/v1/files", route_class=PlatformRoute, tags=["HiSpeed Open API"])
developer_router = APIRouter(prefix="/api/developers/applications/{app_id}/files", route_class=PlatformRoute, tags=["Developer Console"], dependencies=[Depends(by_session)])


@router.post("/uploads", status_code=201)
@django_db_connection
def create_upload(body: UploadTicketRequest, caller=Depends(by_key)):
    return uploads.create_upload(caller, body.filename, body.size, body.content_type)


@router.post("/uploads/{file_id}/complete")
@django_db_connection
def complete(file_id: int, caller=Depends(by_key)):
    return uploads.finalize_upload(caller, file_id)


@developer_router.post("/uploads", status_code=201)
@django_db_connection
def console_upload(body: UploadTicketRequest, caller=Depends(by_app)):
    ticket = uploads.create_upload(caller, body.filename, body.size, body.content_type)
    ticket["complete_url"] = f"/api/developers/applications/{caller.app_id}/files/uploads/{ticket['file_id']}/complete"
    return ticket


@developer_router.post("/uploads/{file_id}/complete")
@django_db_connection
def console_complete(file_id: int, caller=Depends(by_app)):
    return uploads.finalize_upload(caller, file_id)


@router.get("/{file_id}/content")
@django_db_connection
def content(file_id: int, token: str = Query(min_length=1, max_length=4096),
            range_header: Annotated[str | None, Header(alias="Range")] = None):
    return uploads.input_content(file_id, token, range_header)
