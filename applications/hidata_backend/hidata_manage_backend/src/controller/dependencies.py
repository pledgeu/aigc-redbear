from fastapi import Depends, HTTPException

from applications.hidata_backend.hidata_manage_backend.src.utils import require_admin

ADMIN_REQUIRED = Depends(require_admin)


def require_payment_service(_admin=ADMIN_REQUIRED):
    """Historical billing data remains readable while payments are offline."""
    raise HTTPException(status_code=404, detail="当前应用暂未开通支付服务")


PAYMENT_REQUIRED = Depends(require_payment_service)
