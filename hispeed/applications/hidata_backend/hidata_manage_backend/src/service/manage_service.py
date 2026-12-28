from __future__ import annotations

from applications.hidata_backend.hidata_manage_backend.src.service.ai_config_service import (
    AiConfigManageService,
)
from applications.hidata_backend.hidata_manage_backend.src.service.billing_service import (
    BillingManageService,
)
from applications.hidata_backend.hidata_manage_backend.src.service.common_service import (
    AdminCommonService,
)
from applications.hidata_backend.hidata_manage_backend.src.service.content_service import (
    ContentManageService,
)
from applications.hidata_backend.hidata_manage_backend.src.service.dashboard_service import (
    DashboardManageService,
)
from applications.hidata_backend.hidata_manage_backend.src.service.operations_service import (
    OperationsManageService,
)
from applications.hidata_backend.hidata_manage_backend.src.service.system_service import (
    SystemManageService,
)
from applications.hidata_backend.hidata_manage_backend.src.service.user_service import (
    UserManageService,
)


class ManageService(
    UserManageService,
    SystemManageService,
    BillingManageService,
    OperationsManageService,
    AiConfigManageService,
    ContentManageService,
    DashboardManageService,
    AdminCommonService,
):
    pass
