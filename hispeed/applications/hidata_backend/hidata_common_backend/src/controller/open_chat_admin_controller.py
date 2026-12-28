"""Attach to the existing administrator-authenticated model management router."""
from fastapi import APIRouter, Query
from ..service.open_chat_reconciliation import Resolution, resolve, pending


def routes(admin_dependency):
    from .open_platform_controller import PlatformRoute
    router = APIRouter(route_class=PlatformRoute)
    @router.get('/chat-reconciliations')
    def queue(limit: int = Query(default=50, ge=1, le=100), admin=admin_dependency):
        return {'success': True, 'code': 200, 'message': 'success', 'data': {'items': pending(limit)}}
    @router.post('/requests/{task_id}/chat-reconciliation')
    def reconcile(task_id: str, body: Resolution, admin=admin_dependency):
        return {'success': True, 'code': 200, 'message': 'success',
                'data': resolve(admin.user_id, task_id, body)}
    return router
