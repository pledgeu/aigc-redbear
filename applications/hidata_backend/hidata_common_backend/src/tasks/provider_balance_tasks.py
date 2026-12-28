from applications.hidata_backend.hidata_common_backend.src.config.celery_app import celery_app
from applications.hidata_backend.hidata_common_backend.src.service.provider_balance_service import ProviderBalanceService


@celery_app.task(name="hidata.ops.settle_provider_balances", ignore_result=True)
def settle_provider_balances():
    ProviderBalanceService.settle()
    return ProviderBalanceService.notify_low_balances()
