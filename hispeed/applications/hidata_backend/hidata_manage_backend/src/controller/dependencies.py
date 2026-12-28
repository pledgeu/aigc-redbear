from fastapi import Depends

from applications.hidata_backend.hidata_manage_backend.src.utils import require_admin

ADMIN_REQUIRED = Depends(require_admin)
