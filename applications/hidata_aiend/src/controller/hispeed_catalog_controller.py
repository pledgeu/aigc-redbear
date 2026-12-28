"""Private client API for the backend. The application key stays in AIEND."""
from fastapi import APIRouter, Depends

from applications.hidata_aiend.src.controller.internal_auth import service_auth
from applications.hidata_aiend.src.config.env import get_env
from applications.hidata_aiend.src.schema.common_schema import success_response
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.shared.model_gateway import INTERNAL_PATH, REDBEARHUB

if REDBEARHUB:
    from applications.hidata_aiend.src.provider.redbearhub import catalog as client
else:
    from applications.hidata_aiend.src.provider.hispeed import client

router = APIRouter(prefix=INTERNAL_PATH, dependencies=[Depends(service_auth)], include_in_schema=False)


@router.post("/catalog")
def catalog():
    return success_response(data=client.available_models() if REDBEARHUB else client.catalog())


@router.post("/quote")
def quote(body: dict):
    if REDBEARHUB and not (get_env("REDBEARHUB_API_KEY") or "").strip():
        raise BusinessException("模型目前仅供浏览，暂未开放生成", 422, submission_rejected=True)
    return success_response(data=client.prepare_quote(body))
