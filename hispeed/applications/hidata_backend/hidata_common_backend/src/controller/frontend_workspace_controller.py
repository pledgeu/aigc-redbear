"""Public workspace read endpoints; generation remains in GenerationController."""
from typing import Literal

from fastapi import APIRouter, Depends, Query

from applications.hidata_backend.hidata_common_backend.src.config.django_config import django_db_connection
from applications.hidata_backend.hidata_common_backend.src.schema.common_schema import ResponseApi, success_response
from applications.hidata_backend.hidata_common_backend.src.service.frontend_workspace_service import FrontendWorkspaceService
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import get_current_user_id

frontend_workspace_router = APIRouter(prefix="/api/generation", tags=["workspace-reads"])


@frontend_workspace_router.get("/pricing-policy", response_model=ResponseApi[dict])
@django_db_connection
def pricing_policy(user_id: int = Depends(get_current_user_id)):
    return success_response(FrontendWorkspaceService.pricing_policy(user_id))


@frontend_workspace_router.get("/usage", response_model=ResponseApi[dict])
@django_db_connection
def usage(page: int = Query(default=1, ge=1), page_size: int = Query(default=20, ge=1, le=100),
          kind: Literal["all", "image", "video", "music", "text"] = "all",
          model: str = Query(default="all", max_length=128), days: int = Query(default=0, ge=0, le=36600),
          user_id: int = Depends(get_current_user_id)):
    return success_response(FrontendWorkspaceService.usage(user_id, page=page, page_size=page_size,
                                                         kind=kind, model=model, days=days))
