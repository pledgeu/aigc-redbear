"""Monthly benefit maintenance using the existing isolated maintenance queue."""

from applications.hidata_backend.hidata_common_backend.src.config.celery_app import (
    celery_app,
)
from applications.hidata_backend.hidata_common_backend.src.service.membership_points_service import (
    refresh_membership_accounts,
)


@celery_app.task(name="hidata.billing.refresh_memberships", ignore_result=True)
def refresh_memberships():
    refresh_membership_accounts()
