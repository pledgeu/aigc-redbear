from applications.hidata_backend.hidata_manage_backend.src.controller.open_platform_controller import router as open_platform_router
from applications.hidata_backend.hidata_manage_backend.src.controller.sms_controller import router as sms_router
from applications.hidata_backend.hidata_manage_backend.src.controller.ai_controller import (
    model_router,
    provider_router,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.auth_controller import (
    router as auth_router,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.billing_controller import (
    router as billing_router,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.commercial_controller import (
    router as commercial_router,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.content_controller import (
    router as content_router,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.dashboard_controller import (
    router as dashboard_router,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.health_controller import (
    router as health_router,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.logs_controller import (
    router as logs_router,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.model_policy_controller import (
    router as model_policy_router,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.referral_controller import (
    router as referral_router,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.system_controller import (
    router as system_router,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.users_controller import (
    router as users_router,
)
from applications.hidata_backend.hidata_manage_backend.src.controller.operations_controller import (
    router as operations_router,
)

admin_routers = [
    open_platform_router,
    sms_router,
    referral_router,
    model_policy_router,
    commercial_router,
    health_router,
    auth_router,
    logs_router,
    users_router,
    system_router,
    billing_router,
    content_router,
    dashboard_router,
    provider_router,
    model_router,
    operations_router,
]

__all__ = ["admin_routers"]
