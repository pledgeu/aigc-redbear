from django.db.models import Q
from fastapi import APIRouter, Depends, HTTPException, Path, Query
from starlette.responses import RedirectResponse

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.schema.common_schema import (
    success_response,
)
from applications.hidata_backend.hidata_common_backend.src.schema.project_review_schema import (
    ProjectReviewReadRequest,
)
from applications.hidata_backend.hidata_common_backend.src.service.project_review_service import (
    read_review_projects,
    require_review_role,
)
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
    get_current_user_id,
)

project_review_router = APIRouter(prefix="/api/project-review", tags=["项目只读审阅"])


def authorize(reviewer_id: int):
    require_review_role(
        User.objects.filter(id=reviewer_id).only("id", "role", "status").first()
    )


@project_review_router.get("/users/{owner_id}/media/{file_id}")
@django_db_connection
def read_review_media(
    owner_id: int = Path(gt=0),
    file_id: int = Path(gt=0),
    user_id: int = Depends(get_current_user_id),
):
    authorize(user_id)
    from applications.hidata_backend.hidata_common_backend.src.controller.upload_controller import (
        _provider_url,
    )
    from applications.hidata_backend.hidata_common_backend.src.mapper.files_mapper import (
        FileMapper,
    )

    record = FileMapper.get_user_file_by_id(user_id=owner_id, file_id=file_id)
    if record is None:
        raise HTTPException(404, "文件不存在或不属于所选用户")
    return RedirectResponse(
        _provider_url(record),
        status_code=307,
        headers={
            "Cache-Control": "private, no-store",
            "Referrer-Policy": "no-referrer",
        },
    )


@project_review_router.get("/users")
@django_db_connection
def list_users(
    search: str = Query(default="", max_length=100),
    page: int = Query(default=1, ge=1, le=3334),
    user_id: int = Depends(get_current_user_id),
):
    authorize(user_id)
    users = User.objects.exclude(status=3).exclude(role="project_viewer")
    if search.strip():
        users = users.filter(
            Q(account__icontains=search.strip()) | Q(username__icontains=search.strip())
        )
    total = users.count()
    return success_response(
        {
            "items": list(
                users.order_by("id").values("id", "account", "username", "status")[
                    (page - 1) * 30 : page * 30
                ]
            ),
            "total": total,
        }
    )


@project_review_router.get("/users/{owner_id}")
@django_db_connection
def get_owner(owner_id: int = Path(gt=0), user_id: int = Depends(get_current_user_id)):
    authorize(user_id)
    target = (
        User.objects.filter(id=owner_id)
        .exclude(status=3)
        .values("id", "account", "username", "status")
        .first()
    )
    if target is None:
        raise HTTPException(404, "用户不存在")
    return success_response(target)


@project_review_router.get("/users/{owner_id}/projects/{category}")
@django_db_connection
def get_projects(
    category: str,
    owner_id: int = Path(gt=0),
    project_id: str | None = Query(default=None, min_length=1, max_length=100),
    offset: int = Query(default=0, ge=0, le=100000),
    limit: int = Query(default=30, ge=1, le=100),
    search: str = Query(default="", max_length=100),
    user_id: int = Depends(get_current_user_id),
):
    authorize(user_id)
    if not User.objects.filter(id=owner_id).exclude(status=3).exists():
        raise HTTPException(404, "用户不存在")
    data = read_review_projects(
        category,
        ProjectReviewReadRequest(
            owner_id=owner_id,
            project_id=project_id,
            offset=offset,
            limit=limit,
            search=search,
        ),
        user_id,
    )
    return success_response(data)
