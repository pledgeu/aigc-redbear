"""Apply a complete gateway model list to the local catalog."""

from django.db import transaction
from django.db.models import Case, When
from django.utils import timezone
from pydantic import TypeAdapter

from applications.hidata_backend.shared.providers import hispeed
from ..model.ai_model import AiModel, AiProvider
from ..schema.open_platform_schema import PublicId, PublicModelList

# Remember a local disable even while the key has lost access to the model.
UNAVAILABLE = 2
UNAVAILABLE_DISABLED = 4
UNAVAILABLE_STATUSES = (UNAVAILABLE, UNAVAILABLE_DISABLED)
_PUBLIC_ID = TypeAdapter(PublicId)
_FIELDS = ("name", "model_type", "input_types", "output_types", "default_params", "pricing_config")


def lock_provider():
    """Serialize catalog writers on the same provider row in the caller's transaction."""
    endpoint = hispeed.ENDPOINT
    if hispeed.REDBEARHUB:
        endpoint = "https://www.aicrb.com/v1"
    return AiProvider.objects.select_for_update().get_or_create(
        code=hispeed.PROVIDER_CODE,
        defaults={"name": hispeed.DISPLAY_NAME, "provider_type": "api", "config": {"endpoint": endpoint}},
    )


def _mapped_models(payload):
    # Only items contains the full key scope. The OpenAI data field is a subset.
    try:
        items = PublicModelList.model_validate(payload).items
        models = {}
        seen = set()
        for item in items:
            _PUBLIC_ID.validate_python(item.id)
            if item.id in seen:
                raise ValueError
            seen.add(item.id)
            mapped = hispeed.catalog_model(item.model_dump(mode="json"))
            if mapped is None:
                continue
            code = mapped["code"]
            if code in models:
                raise ValueError
            models[code] = {key: mapped[key] for key in _FIELDS}
        return models
    except (KeyError, TypeError, ValueError):
        # Avoid passing upstream response data into application logs.
        raise ValueError("模型目录格式错误或模型编号重复") from None


def sync_catalog(payload: dict) -> int:
    """Apply an authoritative snapshot. Missing keys or revoked access use empty items.

    Fetch errors must not be turned into an empty list. Validation and transport
    take place before the transaction, so a failed refresh leaves the last catalog intact.
    """
    from .ai_service import AiService

    if not hispeed.uses_hispeed_catalog():
        raise RuntimeError("仅可同步当前应用的模型目录")
    models = _mapped_models(payload)
    with transaction.atomic():
        provider, created = lock_provider()
        current = {
            model.code: model for model in
            AiModel.objects.select_for_update().filter(code__in=models).order_by("id")
        }
        if any(model.provider_id != provider.pk for model in current.values()):
            raise ValueError("模型编号与既有服务商冲突，拒绝覆盖")

        now = timezone.now()
        retired = AiModel.objects.filter(provider=provider, status__in=(0, 1, 3)).exclude(
            code__in=models,
        ).update(
            status=Case(When(status=1, then=UNAVAILABLE), default=UNAVAILABLE_DISABLED), updated_at=now,
        )
        new, changed = [], []
        active = 0
        for code, values in models.items():
            model = current.get(code)
            if model is None:
                model = AiModel(code=code, provider=provider, **values)
                new.append(model)
            elif model.status in UNAVAILABLE_STATUSES or any(getattr(model, k) != v for k, v in values.items()):
                for key, value in values.items():
                    setattr(model, key, value)
                if model.status in UNAVAILABLE_STATUSES:
                    model.status = 1 if model.status == UNAVAILABLE else 3
                model.updated_at = now
                changed.append(model)
            if model.status == 1 and provider.status == 1:
                active += 1

        AiModel.objects.bulk_create(new)
        AiModel.objects.bulk_update(changed, [*_FIELDS, "status", "updated_at"])
        if created or retired or new or changed:
            transaction.on_commit(AiService.clear_catalog_cache, robust=True)
    return active
