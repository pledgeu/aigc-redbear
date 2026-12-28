from fastapi import (
    APIRouter,
    Depends,
    Header,
    Path,
    Query,
    status as http_status,
)

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_common_backend.src.schema.generation_schema import (
    GenerateTaskCreateSchema,
    GenerateTaskDetailResponseSchema,
    GenerateTaskPageResponseSchema,
    GenerateTaskQuoteResponseSchema,
    GenerationQuotaResponseSchema,
)
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import (
    GenerateService,
)
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
    get_current_user_id,
)

generation_router = APIRouter(
    prefix="/api/generation", tags=["hidata_common_backend模块"]
)


@generation_router.get("/quota", response_model=GenerationQuotaResponseSchema)
@django_db_connection
def get_generation_quota(user_id: int = Depends(get_current_user_id)):
    """
    查询当前用户实时生成额度。

    返回套餐生成开关、当前并发任务数、
    今日任务使用量及剩余额度。

    响应仅表示查询时刻的状态，
    创建任务时服务端仍会重新校验。
    """
    return GenerateService.get_generation_quota(user_id)


@generation_router.post("/quote", response_model=GenerateTaskQuoteResponseSchema)
@django_db_connection
def quote_generate_task(
    request: GenerateTaskCreateSchema, user_id: int = Depends(get_current_user_id)
):
    """
    查询生成任务预计消耗积分。

    请求结构与正式创建任务完全一致。

    该接口只进行用户、模型、参数、输入文件和价格校验，
    不创建生成任务、不冻结积分，也不调用AIEND。

    返回报价积分、报价凭证和过期时间。
    客户端创建任务时必须原样回传报价凭证，
    服务端按该凭证锁定冻结积分。
    """
    return GenerateService.quote_task(user_id=user_id, request=request)


@generation_router.post(
    "/tasks",
    response_model=GenerateTaskDetailResponseSchema,
    status_code=http_status.HTTP_202_ACCEPTED,
)
@django_db_connection
def create_generate_task(
    request: GenerateTaskCreateSchema,
    quote_token: str = Header(
        ...,
        alias="X-Generation-Quote-Token",
        min_length=1,
        max_length=2048,
        description="报价接口返回的服务端签名报价凭证",
    ),
    idempotency_key: str = Header(
        ...,
        alias="Idempotency-Key",
        min_length=8,
        max_length=128,
        pattern=(
            r"^[A-Za-z0-9]"
            r"[A-Za-z0-9._:-]*$"
        ),
        description=(
            "生成任务幂等键；同一用户对同一请求重复提交时，必须使用相同的幂等键"
        ),
    ),
    expected_quote: int | None = Header(default=None, ge=0, alias="X-Generation-Expected-Point"),
    user_id: int = Depends(get_current_user_id),
):
    """
    创建生成任务

    接口只负责：
    - 校验任务
    - 创建pending任务
    - 冻结所需积分
    - 返回任务信息

    客户端必须通过Idempotency-Key请求头
    提供当前生成请求的幂等键。

    客户端还必须通过X-Generation-Quote-Token请求头
    原样回传报价接口签发的有效凭证。

    使用相同幂等键和相同请求内容重复提交时，
    返回第一次创建的任务，
    不会重复创建任务或冻结积分。

    AI生成过程在响应返回后执行。
    """
    task = GenerateService.create_task(
        user_id=user_id,
        request=request,
        idempotency_key=idempotency_key,
        quote_token=quote_token,
        **({"expected_quote": expected_quote} if expected_quote is not None else {}),
    )

    GenerateService.dispatch_task(task_pk=task.id)

    return task


@generation_router.get("/tasks", response_model=GenerateTaskPageResponseSchema)
@django_db_connection
def list_generate_tasks(
    task_status: str | None = Query(
        default=None,
        alias="status",
        max_length=20,
        description=("任务状态：pending、processing、success、failed、cancelled"),
    ),
    task_type: str | None = Query(
        default=None, max_length=50, description="生成任务类型"
    ),
    model_code: str | None = Query(
        default=None, max_length=100, description="AI模型编码"
    ),
    offset: int = Query(default=0, ge=0, description="分页偏移量"),
    limit: int = Query(default=20, ge=1, le=100, description="每页数量"),
    user_id: int = Depends(get_current_user_id),
):
    """
    分页查询当前用户的生成任务

    支持按照任务状态、任务类型和模型编码筛选。
    """
    return GenerateService.list_user_tasks(
        user_id=user_id,
        status=task_status,
        task_type=task_type,
        model_code=model_code,
        offset=offset,
        limit=limit,
    )


@generation_router.get(
    "/tasks/{task_id}", response_model=GenerateTaskDetailResponseSchema
)
@django_db_connection
def get_generate_task(
    task_id: str = Path(..., min_length=1, max_length=64, description="任务编号"),
    user_id: int = Depends(get_current_user_id),
):
    """
    根据任务编号查询当前用户任务详情

    前端可以轮询该接口取得任务状态和结果。
    """
    return GenerateService.get_user_task(user_id=user_id, task_id=task_id)


@generation_router.post(
    "/tasks/{task_id}/cancel", response_model=GenerateTaskDetailResponseSchema
)
@django_db_connection
def cancel_generate_task(
    task_id: str = Path(..., min_length=1, max_length=64, description="任务编号"),
    user_id: int = Depends(get_current_user_id),
):
    """
    取消尚未开始处理的任务

    只允许取消pending任务。
    已进入processing的任务暂不支持取消。
    """
    return GenerateService.cancel_task(user_id=user_id, task_id=task_id)


@generation_router.get("/submissions/{idempotency_key}", response_model=GenerateTaskDetailResponseSchema)
@django_db_connection
def recover_submission(idempotency_key: str = Path(min_length=8, max_length=128), user_id: int = Depends(get_current_user_id)):
    from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
    from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
    task = GenerateTask.objects.filter(user_id=user_id, idempotency_key=idempotency_key).first()
    if task is None:
        raise BusinessException("生成请求尚未创建", 404)
    return GenerateService.get_user_task(user_id=user_id, task_id=task.task_id)


@generation_router.post("/prompt/polish")
@django_db_connection
def polish_prompt(payload: dict, user_id: int = Depends(get_current_user_id)):
    from applications.hidata_backend.hidata_common_backend.src.config.aiend_client import AiendClient, AiendClientError
    from applications.hidata_backend.hidata_common_backend.src.schema.common_schema import success_response
    from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
    try:
        return success_response(data=AiendClient()._post("/prompt_api/polish", {"data": payload}))
    except AiendClientError as exc:
        raise BusinessException(exc.message, exc.status_code) from exc
