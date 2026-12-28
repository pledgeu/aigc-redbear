from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from django.db import transaction

from applications.hidata_backend.hidata_common_backend.src.config.django_config import django_db_connection
from applications.hidata_backend.hidata_common_backend.src.model.system_model import SupportTicket
from applications.hidata_backend.hidata_common_backend.src.schema.common_schema import success_response
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import get_current_user_id

router = APIRouter(prefix="/api/support", tags=["用户工单"])


class TicketInput(BaseModel):
    subject: str = Field(min_length=2, max_length=160)
    description: str = Field(min_length=5, max_length=10000)
    priority: str = Field(default="normal", pattern="^(low|normal|high|urgent)$")


def _serialize(ticket: SupportTicket):
    return {
        "id": ticket.id,
        "subject": ticket.subject,
        "description": ticket.description,
        "status": ticket.status,
        "priority": ticket.priority,
        "reply": ticket.reply,
        "created_at": ticket.created_at,
        "updated_at": ticket.updated_at,
        "resolved_at": ticket.resolved_at,
    }


@router.post("/tickets")
@django_db_connection
@transaction.atomic
def create_ticket(body: TicketInput, user_id: int = Depends(get_current_user_id)):
    ticket = SupportTicket.objects.create(
        user_id=user_id,
        subject=body.subject.strip(),
        description=body.description.strip(),
        priority=body.priority,
    )
    return success_response(data=_serialize(ticket), message="问题单已提交")


@router.get("/tickets")
@django_db_connection
def list_tickets(
    status: str = Query(default="", max_length=20),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    user_id: int = Depends(get_current_user_id),
):
    query = SupportTicket.objects.filter(user_id=user_id)
    if status:
        query = query.filter(status=status)
    total = query.count()
    return success_response(
        data={"items": [_serialize(t) for t in query.order_by("-created_at")[offset : offset + limit]], "total": total, "offset": offset, "limit": limit}
    )
