"""Planning endpoints; media generation stays in the durable provider pipeline."""
from typing import Any
from fastapi import APIRouter
from pydantic import BaseModel, Field
from applications.hidata_aiend.src.schema.common_schema import success_response
from applications.hidata_aiend.src.service.prompt_polish_service import polish_prompt

planning_router = APIRouter(tags=["planning"])

class PlanningRequest(BaseModel):
    data: dict[str, Any] = Field(default_factory=dict)

@planning_router.post("/prompt_api/polish")
async def polish(request: PlanningRequest):
    return success_response(data=await polish_prompt(request.data))
