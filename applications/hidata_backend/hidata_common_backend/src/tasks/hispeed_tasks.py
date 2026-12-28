from ..config.celery_app import celery_app
from ..service.hispeed_gateway import refresh_catalog


@celery_app.task(name="app.catalog.sync", ignore_result=True)
def sync_catalog_models():
    return refresh_catalog()
