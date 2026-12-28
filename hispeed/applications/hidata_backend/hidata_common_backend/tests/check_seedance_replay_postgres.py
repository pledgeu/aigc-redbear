"""Run in a separate pytest --noconftest process. PostgreSQL uses a private temporary socket."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path
import runpy

from django.db import connection, transaction
import pytest

fixture = runpy.run_path(str(Path(__file__).resolve().parents[4] /
                             "deploy/releases/20261212-hispeed-commercial-runtime/test_admission_postgres.py"))
platform = fixture["platform"]


@pytest.fixture(scope="module")
def seedance_db(platform):
    from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import UserPointAccount, PointTransaction
    from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTaskOutput
    from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenApplicationFile, OpenModelPublication
    from applications.hidata_backend.hidata_common_backend.src.model.open_webhook_model import OpenWebhookConfig, OpenWebhookDelivery
    from applications.hidata_backend.hidata_common_backend.src.service import open_publication_version_service as versions
    from applications.hidata_backend.shared.providers import dreamkey as d

    with connection.schema_editor() as editor:
        for table in (UserPointAccount, PointTransaction, File, GenerateTaskOutput, OpenApplicationFile,
                      OpenWebhookConfig, OpenWebhookDelivery):
            editor.create_model(table)
    provider = AiProvider.objects.create(code="dreamkey", name="Test")
    model = AiModel.objects.create(code=d.CODE, provider=provider, name=d.NAME, model_type="video",
        input_types=["text", "image"], output_types=["video"], default_params={}, pricing_config=d.pricing())
    row = OpenModelPublication.objects.create(public_id=d.CODE, model=model, display_name="Seedance 2.5",
        task_type="text_to_video", input_schema=d.input_schema(), enabled=True)
    versions.record_initial(row, retail_multiplier="1.6")
    return d


@pytest.mark.parametrize("with_image", [False, True])
@pytest.mark.parametrize("changed", [False, True])
def test_seedance_full_quota_race(platform, seedance_db, monkeypatch, with_image, changed):
    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import UserPointAccount, PointTransaction
    from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenApplicationFile
    from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
    from applications.hidata_backend.hidata_common_backend.src.service import seedance_service as seedance
    from applications.hidata_backend.hidata_common_backend.src.service import membership_points_service, storage_quota_service
    from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService, redis_util
    from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
    from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import ShowcaseStorage

    monkeypatch.setattr(ShowcaseStorage, "build_access_url", lambda key, **_: "https://offline.invalid/" + key)
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: GlobalPricingPolicySchema(
        point_value_cny="0.01", target_margin_rate="0.5", usd_cny_rate="7"))
    monkeypatch.setattr(GenerateService, "_validate_generation_entitlement", lambda _: {})
    monkeypatch.setattr(storage_quota_service, "ensure_storage_available", lambda *_: None)
    monkeypatch.setattr(membership_points_service, "sync_account", lambda account: account)
    monkeypatch.setattr(redis_util, "acquire_lock", lambda **_: "lock")
    monkeypatch.setattr(redis_util, "release_lock", lambda **_: True)
    sent = []
    monkeypatch.setattr(GenerateService, "dispatch_task", lambda task_pk: sent.append(task_pk))
    owner = fixture["caller"](platform)
    wallet = UserPointAccount.objects.create(user_id=owner.user_id, balance=10000)
    key = platform.issue_key(owner, "test")
    caller = platform.authenticate(key["secret"])
    content = [{"type": "text", "text": "paper boat"}]
    if with_image:
        image = File.objects.create(user_id=owner.user_id, file_name="boat.png", file_type="image",
            mime_type="image/png", file_ext=".png", file_size=100, storage_type="oss",
            storage_path=f"hidata_ai/users/{owner.user_id}/images/" + "a" * 32 + ".png",
            metadata={"source": "open_platform", "media_info": {"width": 640, "height": 640}})
        OpenApplicationFile.objects.create(file=image, application_id=owner.app_id)
        content.append({"type": "image_url", "image_url": {"file_id": image.pk}})
    body = {"model": seedance_db.MODEL_ID, "content": content, "resolution": "480p", "duration": 4}
    retry_body = {**body, "duration": 5} if changed else body
    with ThreadPoolExecutor(1) as pool:
        with transaction.atomic():
            winner = seedance.create(caller, body, "same-request")
            # Verify that the retry really waits for the winning transaction.
            retry = fixture["competing_transaction"](pool, seedance.create, caller, retry_body, "same-request")
        if changed:
            with pytest.raises(platform.OpenError) as error:
                retry.result(timeout=5)
            assert (error.value.status, error.value.code) == (409, "idempotency_conflict")
        else:
            assert retry.result(timeout=5)["task_id"] == winner["task_id"]
    wallet.refresh_from_db()
    assert len(sent) == PointTransaction.objects.filter(user_id=owner.user_id).count() == 1
    assert (wallet.balance, wallet.frozen_balance) == (10000 - winner["quoted_points"], winner["quoted_points"])
    hold = Decimal(wallet.frozen_balance) * Decimal("0.01")
    updated = platform.edit_key(owner, key["id"], {"spend_limit_cny": hold})
    assert Decimal(updated["reserved_cny"]) == hold and Decimal(updated["remaining_cny"]) == 0
    seedance.delete_task(caller, winner["task_id"])
    wallet.refresh_from_db()
    assert (wallet.balance, wallet.frozen_balance) == (10000, 0)
