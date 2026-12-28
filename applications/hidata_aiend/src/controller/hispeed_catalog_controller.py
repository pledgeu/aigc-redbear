"""Private client API for the backend. The application key stays in AIEND."""
from fastapi import APIRouter, Depends

from applications.hidata_aiend.src.controller.internal_auth import service_auth
from applications.hidata_aiend.src.provider.hispeed import client
from applications.hidata_aiend.src.schema.common_schema import success_response

router = APIRouter(prefix="/internal/hispeed", dependencies=[Depends(service_auth)], include_in_schema=False)


@router.post("/catalog")
def catalog():
    return success_response(data=client.catalog())


@router.post("/quote")
def quote(body: dict):
    return success_response(data=client.prepare_quote(body))
