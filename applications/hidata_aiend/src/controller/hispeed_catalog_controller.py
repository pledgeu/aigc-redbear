"""Private client API for the backend. The application key stays in AIEND."""
from fastapi import APIRouter, Depends

from applications.hidata_aiend.src.controller.internal_auth import service_auth
from applications.shared.model_gateway import INTERNAL_PATH, REDBEARHUB

if REDBEARHUB:
    from applications.hidata_aiend.src.provider.redbearhub import catalog as client
else:
    from applications.hidata_aiend.src.provider.hispeed import client
from applications.hidata_aiend.src.schema.common_schema import success_response

router = APIRouter(prefix=INTERNAL_PATH, dependencies=[Depends(service_auth)], include_in_schema=False)


@router.post("/catalog")
def catalog():
    return success_response(data=client.available_models() if REDBEARHUB else client.catalog())


@router.post("/quote")
def quote(body: dict):
    return success_response(data=client.prepare_quote(body))
