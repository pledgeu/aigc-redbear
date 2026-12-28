from ..config.celery_app import celery_app
from ..service.open_webhook_service import DISPATCH_LEASE_SECONDS, deliver, sweep


@celery_app.task(name="hidata.open_webhook.deliver", ignore_result=True, soft_time_limit=15, time_limit=20)
def deliver_event(event_id: str, lease: str):
    deliver(event_id, lease)


@celery_app.task(name="hidata.open_webhook.sweep", ignore_result=True, bind=True)
def sweep_events(self):
    # Existing Beat instances send no headers and retain the full sweep.
    fast = (self.request.headers or {}).get("hispeed_application_only") is True
    sweep(lambda event_id, lease: deliver_event.apply_async(args=[event_id, lease], expires=DISPATCH_LEASE_SECONDS),
          applications_only=fast)
