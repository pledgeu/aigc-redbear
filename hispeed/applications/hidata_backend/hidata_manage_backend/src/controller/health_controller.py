from fastapi import APIRouter

from applications.hidata_backend.hidata_manage_backend.src.schema import (
    success_response,
)

router = APIRouter()


@router.get("/")
def health_check():
    return success_response({"status": "ok"}, "HiSpeed admin backend is running")
