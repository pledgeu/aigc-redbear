from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Path, Query, Response

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.schema.common_schema import (
    ResponseApi,
    success_response,
)
from applications.hidata_backend.hidata_common_backend.src.schema.showcase_schema import (
    CanvasShareRequest,
    ShowcaseAdminProjectPageResponse,
    ShowcaseAdminProjectResponse,
    ShowcaseModerationRequest,
    ShowcaseProjectDetailResponse,
    ShowcaseProjectPageResponse,
    ShowcaseProjectSelectionPage,
    ShowcaseProjectStatus,
    ShowcaseProjectType,
    ShowcasePublishRequest,
    ShowcaseRecoveryResponse,
    ShowcaseRemixRequest,
    ShowcaseRemixResponse,
    ShowcaseReplayResponse,
)
from applications.hidata_backend.hidata_common_backend.src.service.showcase_guard_service import (
    ShowcaseGuardService,
)
from applications.hidata_backend.hidata_common_backend.src.service.showcase_service import (
    ShowcaseService,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
    get_current_user_id,
)


def require_showcase_enabled():
    if not settings.SHOWCASE_ENABLED:
        raise BusinessException("作品广场尚未配置，请联系管理员", 503)


def protect_showcase_cache(response: Response):
    response.headers["Cache-Control"] = "private, no-store"


showcase_router = APIRouter(
    prefix="/api/showcase",
    dependencies=[Depends(require_showcase_enabled), Depends(protect_showcase_cache)],
    tags=["作品广场"],
)


@showcase_router.post("/shares", response_model=ResponseApi[ShowcaseProjectDetailResponse])
@django_db_connection
def submit_canvas_share(request: CanvasShareRequest, user_id: int = Depends(get_current_user_id)):
    from applications.hidata_backend.hidata_common_backend.src.mapper.users_mapper import UserMapper
    user = UserMapper.get_user_by_id(user_id)
    if user is None or user.status != 1:
        raise BusinessException("账号不可用", 403)
    ShowcaseGuardService.enforce(user_id, "publish")
    result = ShowcaseService.publish(user_id, request, share=True)
    if result["status"] == "pending":
        result = ShowcaseService.finalize_publication(user_id, result["public_id"])
    return success_response(result, "分享已提交，等待管理员审核")


@showcase_router.get("/materials", response_model=ResponseApi[ShowcaseProjectPageResponse])
@django_db_connection
def list_shared_materials(
    destination: Literal["square", "library", "users"] = "square",
    library_name: Annotated[str | None, Query(max_length=50)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    _user_id: int = Depends(get_current_user_id),
):
    return success_response(
        ShowcaseService.list_shared_materials(destination, library_name, offset, limit, _user_id),
        "获取分享素材成功",
    )


@showcase_router.get(
    "/source-projects",
    response_model=ResponseApi[ShowcaseProjectSelectionPage],
)
@django_db_connection
def list_owned_source_projects(
    project_type: Annotated[
        ShowcaseProjectType | None,
        Query(),
    ] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    user_id: int = Depends(get_current_user_id),
):
    ShowcaseService.require_publisher(user_id)
    return success_response(
        ShowcaseService.list_owned_projects(
            user_id,
            project_type,
            offset,
            limit,
        ),
        "获取可发布项目成功",
    )


@showcase_router.post(
    "/projects",
    response_model=ResponseApi[ShowcaseProjectDetailResponse],
)
@django_db_connection
def publish_showcase_project(
    request: ShowcasePublishRequest,
    user_id: int = Depends(get_current_user_id),
):
    ShowcaseService.require_publisher(user_id)
    ShowcaseGuardService.enforce(user_id, "publish")
    result = ShowcaseService.publish(user_id, request)
    if result["status"] == "pending":
        result = ShowcaseService.finalize_publication(
            user_id,
            result["public_id"],
        )
    message = (
        "项目已发布"
        if result["status"] == "published"
        else "项目快照已保存，等待资源处理或审核"
    )
    return success_response(result, message)


@showcase_router.get(
    "/projects",
    response_model=ResponseApi[ShowcaseProjectPageResponse],
)
@django_db_connection
def list_showcase_projects(
    project_type: Annotated[
        ShowcaseProjectType | None,
        Query(),
    ] = None,
    category: Annotated[
        str | None,
        Query(max_length=50),
    ] = None,
    keyword: Annotated[
        str | None,
        Query(max_length=200),
    ] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    _user_id: int = Depends(get_current_user_id),
):
    return success_response(
        ShowcaseService.list_public_projects(
            project_type=project_type,
            category=category,
            keyword=keyword,
            offset=offset,
            limit=limit,
        ),
        "获取作品广场成功",
    )


@showcase_router.get(
    "/home-templates/{template_key}",
    response_model=ResponseApi[ShowcaseProjectDetailResponse],
)
@django_db_connection
def get_home_template(
    template_key: Annotated[
        str,
        Path(min_length=1, max_length=64, description="首页一键模板标识"),
    ],
    _user_id: int = Depends(get_current_user_id),
):
    return success_response(
        ShowcaseService.get_home_template(template_key),
        "获取一键模板成功",
    )


@showcase_router.post(
    "/projects/{public_id}/finalize",
    response_model=ResponseApi[ShowcaseProjectDetailResponse],
)
@django_db_connection
def finalize_showcase_project(
    public_id: Annotated[UUID, Path(description="作品广场项目公开ID")],
    user_id: int = Depends(get_current_user_id),
):
    ShowcaseService.require_publisher(user_id)
    ShowcaseGuardService.enforce(user_id, "finalize")
    return success_response(
        ShowcaseService.finalize_publication(user_id, public_id),
        "作品项目资源固化并发布成功",
    )


@showcase_router.get(
    "/projects/{public_id}/replay",
    response_model=ResponseApi[ShowcaseReplayResponse],
)
@django_db_connection
def replay_showcase_project(
    public_id: Annotated[UUID, Path(description="作品广场项目公开ID")],
    background_tasks: BackgroundTasks,
    user_id: int = Depends(get_current_user_id),
):
    # View de-duplication talks to Redis and must never hold the immutable
    # replay snapshot behind an analytics dependency. FastAPI runs this only
    # after the response has been sent to the browser.
    background_tasks.add_task(
        ShowcaseService.record_replay_view,
        public_id,
        user_id,
    )
    return success_response(
        ShowcaseService.replay(public_id, user_id, record_view=False),
        "获取只读回放成功",
    )


@showcase_router.post(
    "/projects/{public_id}/remix",
    response_model=ResponseApi[ShowcaseRemixResponse],
)
@django_db_connection
def remix_showcase_project(
    public_id: Annotated[UUID, Path(description="作品广场项目公开ID")],
    request: ShowcaseRemixRequest,
    user_id: int = Depends(get_current_user_id),
):
    ShowcaseGuardService.enforce(user_id, "remix")
    return success_response(
        ShowcaseService.remix(user_id, public_id, request),
        "做同款项目创建成功",
    )


@showcase_router.get(
    "/admin/projects",
    response_model=ResponseApi[ShowcaseAdminProjectPageResponse],
)
@django_db_connection
def list_admin_showcase_projects(
    status: Annotated[ShowcaseProjectStatus | None, Query()] = None,
    project_type: Annotated[ShowcaseProjectType | None, Query()] = None,
    keyword: Annotated[str | None, Query(max_length=200)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    user_id: int = Depends(get_current_user_id),
):
    return success_response(
        ShowcaseService.list_admin_projects(
            user_id,
            status=status,
            project_type=project_type,
            keyword=keyword,
            offset=offset,
            limit=limit,
        ),
        "获取作品审核列表成功",
    )


@showcase_router.post(
    "/admin/projects/{public_id}/moderate",
    response_model=ResponseApi[ShowcaseAdminProjectResponse],
)
@django_db_connection
def moderate_showcase_project(
    public_id: Annotated[UUID, Path(description="作品广场项目公开ID")],
    request: ShowcaseModerationRequest,
    user_id: int = Depends(get_current_user_id),
):
    return success_response(
        ShowcaseService.moderate(user_id, public_id, request),
        "作品审核操作成功",
    )


@showcase_router.post(
    "/admin/recovery/stale-remixes",
    response_model=ResponseApi[ShowcaseRecoveryResponse],
)
@django_db_connection
def recover_stale_showcase_remixes(
    user_id: int = Depends(get_current_user_id),
):
    return success_response(
        ShowcaseService.recover_stale_remixes(user_id),
        "超时做同款任务恢复完成",
    )


@showcase_router.get(
    "/projects/{public_id}",
    response_model=ResponseApi[ShowcaseProjectDetailResponse],
)
@django_db_connection
def get_showcase_project(
    public_id: Annotated[UUID, Path(description="作品广场项目公开ID")],
    _user_id: int = Depends(get_current_user_id),
):
    return success_response(
        ShowcaseService.get_public_project(public_id, _user_id),
        "获取广场项目成功",
    )


@showcase_router.get(
    "/admin/projects/{public_id}/replay",
    response_model=ResponseApi[ShowcaseReplayResponse],
)
@django_db_connection
def preview_admin_showcase(
    public_id: UUID, user_id: int = Depends(get_current_user_id)
):
    return success_response(
        ShowcaseService.admin_replay(user_id, public_id), "获取审核快照成功"
    )
