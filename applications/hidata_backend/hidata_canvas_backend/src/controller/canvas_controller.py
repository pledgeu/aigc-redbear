from __future__ import annotations
from applications.hidata_backend.hidata_canvas_backend.src.schema.canvas_contract_schema import CanvasPromptCheckSchema
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_prompt_safety import validate_canvas_prompt
from typing import Any

from fastapi import APIRouter, Depends, Header, Path, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field

from applications.hidata_backend.hidata_canvas_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_canvas_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_canvas_backend.src.schema.canvas_contract_schema import (
    CanvasRunRequestSchema,
    CanvasViewSchema,
    CanvasWriteSchema,
)
from applications.hidata_backend.hidata_canvas_backend.src.schema.canvas_schema import (
    CanvasSaveSchema,
    CanvasStatusUpdateSchema,
)
from applications.hidata_backend.hidata_canvas_backend.src.schema.common_schema import (
    ResponseApi,
    success_response,
)
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_contract_service import (
    canvas_contract_service,
)
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_generation_service import (
    CanvasGenerationService,
)
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_revision_service import (
    CanvasRevisionService,
)
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_service import (
    CanvasService,
)
from applications.hidata_backend.hidata_canvas_backend.src.utils.jwt_util import (
    get_current_user_id,
)

CANVAS_BACKEND_TAG = "hidata_canvas_backend模块"
canvas_router = APIRouter(prefix="/api/canvas", tags=[CANVAS_BACKEND_TAG])


def _access_token(request: Request) -> str:
    token = request.cookies.get(settings.JWT_COOKIE_NAME or "access_token")
    return str(token or "")


def _csrf_tokens(request: Request) -> tuple[str, str]:
    return (
        str(request.cookies.get("csrf_token") or ""),
        str(request.headers.get("x-csrf-token") or ""),
    )


def _task_payload(task: Any) -> dict[str, Any]:
    data = task.model_dump(mode="json")
    if not data.get("reconciliation_manual_required"):
        data.pop("reconciliation_manual_required", None)
        data.pop("retry_after_ms", None)
    output_items = data.pop("outputs", [])
    first_output = output_items[0] if output_items else {}
    data["outputs"] = {
        **(first_output if isinstance(first_output, dict) else {}),
        "items": output_items,
        "task_id": data["task_id"],
    }
    data["canvas_id"] = str(data["canvas_id"])
    return data


@canvas_router.post("/prompt/check", response_model=ResponseApi[dict[str, Any]])
def check_canvas_prompt(request: CanvasPromptCheckSchema, user_id: int = Depends(get_current_user_id)):
    validate_canvas_prompt(request.prompt)
    return success_response({"allowed": True})


@canvas_router.post(
    "", response_model=ResponseApi[dict[str, Any]], status_code=status.HTTP_200_OK
)
@django_db_connection
def save_canvas(
    request: CanvasWriteSchema,
    user_id: int = Depends(get_current_user_id),
):
    canvas = canvas_contract_service.upsert(user_id=user_id, request=request)
    return success_response(canvas_contract_service.serialize(canvas))


@canvas_router.get("", response_model=ResponseApi[list[dict[str, Any]]])
@django_db_connection
def list_canvases(
    limit: int = Query(default=20, ge=1, le=100),
    user_id: int = Depends(get_current_user_id),
):
    return success_response(canvas_contract_service.list(user_id=user_id, limit=limit))


@canvas_router.post('/quote-node', response_model=ResponseApi[dict[str, Any]])
@django_db_connection
def quote_canvas_node(
    request: CanvasRunRequestSchema,
    http_request: Request,
    user_id: int = Depends(get_current_user_id),
):
    csrf_cookie_token, csrf_header_token = _csrf_tokens(http_request)
    return success_response(CanvasGenerationService.quote_node(
        user_id=user_id, request=request, access_token=_access_token(http_request),
        csrf_cookie_token=csrf_cookie_token, csrf_header_token=csrf_header_token,
    ))


@canvas_router.post(
    "/run-node",
    response_model=ResponseApi[dict[str, Any]],
    status_code=status.HTTP_202_ACCEPTED,
)
@django_db_connection
def run_canvas_node(
    request: CanvasRunRequestSchema,
    http_request: Request,
    idempotency_key: str = Header(
        ...,
        alias="Idempotency-Key",
        min_length=8,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$",
    ),
    user_id: int = Depends(get_current_user_id),
):
    canvas = canvas_contract_service.upsert(user_id=user_id, request=request)
    csrf_cookie_token, csrf_header_token = _csrf_tokens(http_request)
    task = CanvasGenerationService.run_node(
        user_id=user_id,
        canvas_id=canvas.id,
        node_id=request.node_id,
        expected_revision=canvas.revision,
        expected_quote=request.expected_quote,
        idempotency_key=idempotency_key,
        access_token=_access_token(http_request),
        csrf_cookie_token=csrf_cookie_token,
        csrf_header_token=csrf_header_token,
    )
    return success_response(_task_payload(task))


@canvas_router.get("/tasks/{task_id}", response_model=ResponseApi[dict[str, Any]])
@django_db_connection
def get_canvas_node_task(
    http_request: Request,
    task_id: str = Path(
        min_length=1,
        max_length=64,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$",
    ),
    user_id: int = Depends(get_current_user_id),
):
    task = CanvasGenerationService.get_node_task(
        user_id=user_id,
        task_id=task_id,
        access_token=_access_token(http_request),
    )
    return success_response(_task_payload(task))


@canvas_router.get("/{canvas_id}", response_model=ResponseApi[dict[str, Any]])
@django_db_connection
def get_canvas(
    canvas_id: int = Path(ge=1),
    user_id: int = Depends(get_current_user_id),
):
    return success_response(
        canvas_contract_service.get(user_id=user_id, canvas_id=canvas_id)
    )


@canvas_router.put("/{canvas_id}", response_model=ResponseApi[dict[str, Any]])
@django_db_connection
def replace_canvas(
    request: CanvasSaveSchema,
    canvas_id: int = Path(ge=1),
    user_id: int = Depends(get_current_user_id),
):
    canvas = CanvasService.save_canvas(
        user_id=user_id,
        canvas_id=canvas_id,
        request_data=request,
    )
    return success_response(canvas_contract_service.serialize(canvas))


@canvas_router.patch("/{canvas_id}/view", response_model=ResponseApi[dict[str, Any]])
@django_db_connection
def save_canvas_view(
    request: CanvasViewSchema,
    canvas_id: int = Path(ge=1),
    user_id: int = Depends(get_current_user_id),
):
    return success_response(
        canvas_contract_service.save_view(user_id=user_id, canvas_id=canvas_id, request=request)
    )


@canvas_router.patch("/{canvas_id}/status", response_model=ResponseApi[dict[str, Any]])
@django_db_connection
def update_canvas_status(
    request: CanvasStatusUpdateSchema,
    canvas_id: int = Path(ge=1),
    user_id: int = Depends(get_current_user_id),
):
    canvas = CanvasService.update_canvas_status(
        user_id=user_id,
        canvas_id=canvas_id,
        request_data=request,
    )
    return success_response(canvas_contract_service.serialize(canvas))


@canvas_router.delete("/{canvas_id}", response_model=ResponseApi[dict[str, Any]])
@django_db_connection
def delete_canvas(
    canvas_id: int = Path(ge=1),
    revision: int = Query(ge=1),
    user_id: int = Depends(get_current_user_id),
):
    canvas = CanvasService.delete_canvas(
        user_id=user_id,
        canvas_id=canvas_id,
        expected_revision=revision,
    )
    return success_response(canvas_contract_service.serialize(canvas))


class CanvasRestoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=1)


@canvas_router.get("/{canvas_id}/revisions", response_model=ResponseApi[dict[str, Any]])
@django_db_connection
def canvas_revisions(
    canvas_id: int = Path(ge=1),
    before: int | None = Query(default=None, ge=1),
    limit: int = Query(default=30, ge=1, le=100),
    user_id: int = Depends(get_current_user_id),
):
    return success_response(
        CanvasRevisionService.list(user_id, canvas_id, before, limit)
    )


@canvas_router.get(
    "/{canvas_id}/revisions/{revision}", response_model=ResponseApi[dict[str, Any]]
)
@django_db_connection
def canvas_revision(
    canvas_id: int = Path(ge=1),
    revision: int = Path(ge=1),
    user_id: int = Depends(get_current_user_id),
):
    return success_response(
        CanvasRevisionService.snapshot(user_id, canvas_id, revision)
    )


@canvas_router.post(
    "/{canvas_id}/revisions/{revision}/restore",
    response_model=ResponseApi[dict[str, Any]],
)
@django_db_connection
def restore_canvas_revision(
    request: CanvasRestoreRequest,
    canvas_id: int = Path(ge=1),
    revision: int = Path(ge=1),
    idempotency_key: str = Header(
        ...,
        alias="Idempotency-Key",
        min_length=8,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$",
    ),
    user_id: int = Depends(get_current_user_id),
):
    restored = CanvasRevisionService.restore(
        user_id, canvas_id, revision, request.expected_revision, idempotency_key
    )
    return success_response(canvas_contract_service.serialize(restored))
