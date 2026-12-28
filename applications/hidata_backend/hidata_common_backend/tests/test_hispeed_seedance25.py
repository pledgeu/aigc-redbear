"""Common -> AIEND -> simulated HiSpeed with actual billing and recovery code."""
from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_common_backend.src.config.model_capabilities import get_model_capabilities
from applications.hidata_backend.hidata_common_backend.src.config.provider_timeout import job_submit_read_timeout
from applications.hidata_backend.hidata_common_backend.src.schema.generation_schema import (
    GenerateTaskDetailResponseSchema, GenerateTaskInputFileSchema,
)
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service import module_pricing_service as tariffs
from applications.hidata_backend.hidata_common_backend.src.service import generation_service as service
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService
from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import FAMILY_ROUTES
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.providers import hispeed


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: GlobalPricingPolicySchema(
        point_value_cny=".01", target_margin_rate=".5", usd_cny_rate="7.2", minimum_charge_points=1,
        settlement_overage_policy="charge_balance_if_available"))
    monkeypatch.setattr(tariffs, "read_tariff", lambda *a: None)


def quote(params, files=()):
    return PricingService.calculate_quote(hispeed.pricing(), params, list(files), "纸船",
                                          model_code=hispeed.CODE, model_type="video")


@pytest.mark.parametrize("resolution,rate,video_rate,per_second", [
    ("480p", "72.8", "43.68", 9608), ("720p", "72.8", "43.68", 21600),
    ("1080p", "80.08", "47.84", 48600), ("4k", "32.24", "19.76", 194400),
])
@pytest.mark.parametrize("durations", [[], [2], [5, 7], [None]])
def test_offline_reservation_and_independent_charged_points(monkeypatch, resolution, rate, video_rate, per_second, durations):
    files = [{"role": "reference_video", "duration": n} for n in durations]
    result = quote({"resolution": resolution, "duration": 5.0}, files)
    seconds = 5 + ((30 if None in durations else max(5, sum(durations))) if durations else 0)
    tokens = (Decimal("1.1") * seconds * per_second).to_integral_value(rounding=ROUND_CEILING)
    cost = (tokens * Decimal(video_rate if durations else rate) / 1000000).quantize(Decimal(".01"), rounding=ROUND_CEILING)
    assert result.provider_cost_cny == result.sale_amount_cny == cost
    assert result.point == cost * 100
    assert result.pricing_snapshot["policy"]["settlement_overage_policy"] == "cap_at_quote"
    monkeypatch.setattr(tariffs, "read_tariff", lambda *a: pytest.fail("must use the saved snapshot"))
    receipt = {"usage": {"charged_points": 283, "provider_cost_cny": "2.83", "total_tokens": 123}}
    settled = PricingService.calculate_settlement(result.pricing_snapshot, receipt)
    assert settled.point == 283 and settled.provider_cost_cny == Decimal("2.83")
    with pytest.raises(BusinessException):
        PricingService.calculate_settlement(result.pricing_snapshot, {"usage": {"total_tokens": 123}})


@pytest.mark.parametrize("sale", [
    {"mode": "multiplier", "multiplier": "2"},
    {"mode": "fixed", "unit_price_cny": "99", "billing_unit": "second"},
])
def test_hispeed_price_ignores_canvas_tariffs(monkeypatch, sale):
    override = tariffs.ModuleTariff(revision=3, sale=sale)
    monkeypatch.setattr(tariffs, "read_tariff", lambda name, code: override if name == "canvas" else None)
    result = quote({"duration": "4"})
    assert result.point == 308
    assert result.pricing_snapshot["commercial"]["sale"] == {"mode": "multiplier", "multiplier": "1"}
    assert result.pricing_snapshot["commercial"]["revision"] == 3
    monkeypatch.setattr(tariffs, "read_tariff", lambda *a: pytest.fail("settlement must use the locked snapshot"))
    assert PricingService.calculate_settlement(result.pricing_snapshot,
        {"usage": {"charged_points": 283, "provider_cost_cny": "2.83"}}).point == 283


def test_hispeed_admin_allows_only_the_original_price():
    from applications.hidata_backend.hidata_common_backend.src.service.token6688_video_pricing import validate_tariff

    validate_tariff(hispeed.CODE, tariffs.ModuleTariff(sale=hispeed.SALE))
    for sale, cost in (
        ({"mode": "multiplier", "multiplier": "1.6"}, None),
        ({"mode": "multiplier", "multiplier": "0.9"}, None),
        ({"mode": "fixed", "unit_price_cny": "1"}, None),
        (hispeed.SALE, hispeed.pricing()),
    ):
        with pytest.raises(BusinessException, match="原价结算"):
            validate_tariff(hispeed.CODE, tariffs.ModuleTariff(sale=sale, cost_config=cost))


@pytest.mark.parametrize("params,files", [
    ({"duration": 3}, []), ({"duration": 31}, []), ({"duration": 4.5}, []),
    ({"generation_mode": "video_edit"}, []), ({"generation_mode": "video_extend"}, []),
    ({"ratio": "9:99"}, []), ({"resolution": "8k"}, []),
    ({"provider_options": {"_task_no": "user-controlled"}}, []),
    ({}, [{"role": "reference_audio", "duration": "NaN"}]),
    ({}, [{"role": "reference_audio", "duration": 15.01}] * 2),
    ({}, [{"role": "reference_video", "duration": 1}]),
    ({}, [{"role": "input_video", "duration": 25}, {"role": "reference_video", "duration": 6}]),
    ({}, [{"role": "reference_audio", "mime_type": "audio/ogg"}]),
    ({}, [{"role": "first_frame", "file_size": 30 * 1024**2}]),
])
def test_reject_unsupported_inputs_before_billing(params, files):
    with pytest.raises(BusinessException):
        quote(params, files)


def model():
    return SimpleNamespace(code=hispeed.CODE, name=hispeed.NAME, provider=SimpleNamespace(code="hispeed"),
                           input_types=["text", "image", "audio", "video"], output_types=["video"], model_type="video")


def test_own_route_omni_audio_and_frames():
    assert "hispeed" not in FAMILY_ROUTES["seedance2.5"]
    assert get_model_capabilities(hispeed.CODE) == hispeed.capabilities()
    assert GenerateService._validate_model_and_task(model(), "text_to_video")["allowed_roles"] == {"reference_audio"}
    for other in ("reference_audio", "reference_image"):
        refs = [GenerateTaskInputFileSchema(file_id=i, role=role) for i, role in enumerate(["first_frame", other], 1)]
        with pytest.raises(BusinessException, match="首尾帧"):
            GenerateService._validate_model_capabilities(model(), "image_to_video", refs)


def test_private_remix_is_signed_for_public_oss_at_submission(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import showcase_storage
    from applications.hidata_backend.hidata_common_backend.src.config import oss_client

    original = {"id": 42, "private_showcase_remix": True, "public_url": "expired", "role": "reference_image"}
    task = SimpleNamespace(user_id=2, task_id="GT1", task_type="image_to_video", model=model(),
                           prompt="纸船", negative_prompt=None, input_files=[original], params={})
    owned = SimpleNamespace(metadata={"source": "showcase_remix"},
                            storage_path="hidata_ai/users/2/images/" + "a" * 32 + ".png")
    lookup = Mock(return_value=owned)
    monkeypatch.setattr(service.FileMapper, "get_user_file_by_id", lookup)
    private = Mock()
    public = Mock()
    public.presign.return_value.url = "https://media.invalid/owned.png?signature=temporary"
    monkeypatch.setattr(showcase_storage, "oss_client", private)
    monkeypatch.setattr(oss_client, "model_input_signer", lambda: public)
    result = GenerateService._build_aiend_payload(task)
    lookup.assert_called_once_with(2, 42)
    private.presign.assert_not_called()
    assert public.presign.call_args.args[0].key == owned.storage_path
    assert result["images"][0]["url"] == public.presign.return_value.url
    assert original["public_url"] == "expired"


def test_worker_submit_checkpoint_poll_and_recover_without_second_post(monkeypatch):
    from applications.hidata_aiend.src.controller.provider_job_controller import ProviderJobRequest, run_provider_job

    monkeypatch.setenv("HISPEED_API_KEY", "mock-only")
    monkeypatch.setenv("AIEND_INTERNAL_SERVICE_SECRET", "internal-only")
    monkeypatch.delenv("HISPEED_ENDPOINT", raising=False)
    monkeypatch.delenv("HISPEED_SEEDANCE_25_MODEL", raising=False)
    gt = "GT-local-001"
    task = SimpleNamespace(task_id=gt, id=1, model=model(), user_id=2, provider_task_id=None, started_at=None,
        task_type="video_to_video", result_summary={}, prompt="纸船", negative_prompt=None,
        params={"duration": 5, "generate_audio": False}, input_files=[
            {"role": role, "duration": 4, "public_url": "https://media.invalid/" + role}
            for role in ("reference_image", "reference_video", "reference_audio")])
    result = quote(task.params, task.input_files)
    external = "GT-hispeed-001"
    url = "https://hispeed.hidata.art/api/compat/wavespeed/v3/media/GT-hispeed-001/7?token=opaque%2Fdata"
    source = Mock(side_effect=[
        httpx.Response(200, json={"id": external, "status": "queued"}),
        httpx.Response(200, json={"id": external, "status": "running"}, headers={"Retry-After": "17"}),
        httpx.Response(200, json={"id": external, "status": "succeeded", "model": hispeed.MODEL_ID,
            "content": {"video_url": url}, "charged_points": 289, "usage": {"total_tokens": 38700}}),
    ])
    monkeypatch.setattr(httpx, "request", source)
    def internal(payload):
        assert payload["model"] == "hispeed/" + hispeed.CODE
        assert job_submit_read_timeout(payload["model"]) > 120
        return run_provider_job(ProviderJobRequest(**payload), x_service_secret="internal-only").data
    monkeypatch.setattr(service.aiend_client, "provider_job", internal)
    monkeypatch.setattr(service.GenerationMapper, "save_provider_job", Mock(return_value=1))
    monkeypatch.setattr(GenerateService, "_schedule_provider_poll", Mock())
    advance = GenerateService._advance_routed_generation
    assert advance(task) is None
    assert task.result_summary["_provider_job"]["provider_task_id"] == external
    task.input_files = []  # A recovered poll must not require still-valid references.
    assert advance(task) is None
    assert task.result_summary["_provider_job"]["poll_after_seconds"] == 17
    response = advance(task)
    assert response == advance(task)
    assert [call.args[0] for call in source.call_args_list] == ["POST", "GET", "GET"]
    submitted = source.call_args_list[0].kwargs
    assert submitted["headers"]["Idempotency-Key"] == "hidata:" + gt
    assert submitted["json"]["content"][0] == {"type": "text", "text": "纸船"}
    assert [item["role"] for item in submitted["json"]["content"][1:]] == [
        "reference_image", "reference_video", "reference_audio"]
    assert response["videos"][0]["url"] == url
    assert PricingService.calculate_settlement(result.pricing_snapshot, response).point == 289


def test_unknown_submission_stays_reserved_and_balance_rejection_is_private():
    assert GenerateService._is_hispeed_job({"route": {"provider_code": "hispeed"}})
    now = datetime.now(timezone.utc)
    public = GenerateTaskDetailResponseSchema(id=1, task_id="retained", model_code=hispeed.CODE,
        task_type="text_to_video", status="failed", progress=0, quoted_point=308, cost_point=0,
        submitted_at=now, created_at=now, updated_at=now, error_code="PROVIDER_BALANCE_INSUFFICIENT",
        error_message="HiSpeed 额度不足 private").model_dump()
    assert public["error_code"] == "VIDEO_ROUTE_UNAVAILABLE"
    assert public["error_message"] == "当前视频线路暂不可用，请切换模型或稍后再试。"


def test_catalog_for_older_clients_and_admin_preview():
    config, commercial = tariffs.commercial_context(module="canvas", model_code=hispeed.CODE,
        media_type="video", pricing_config=hispeed.pricing())
    rule = config["quote_rule"]
    assert rule["strategy"] == "video_duration" and rule["minimum_input_duration_matches_output"]
    assert Decimal(rule["price_per_second"]["480p"]) * 5 == Decimal("3.8470432")
    assert Decimal(rule["price_per_second"]["480p_with_video_input"]) > 0
    preview = PricingService.calculate_quote(config, hispeed.DEFAULT_PARAMS, [], "示例", commercial=commercial)
    assert preview.point == 385
    assert quote({"duration": None, "resolution": None, "ratio": None}).point == 385


@pytest.mark.parametrize("points", [289, 385, 400])
def test_wallet_refunds_unused_points_and_caps_overage(monkeypatch, points):
    result = quote({"duration": 5})
    assert result.point == 385
    task = SimpleNamespace(quoted_point=result.point, task_id="GT-1", pricing_snapshot=result.pricing_snapshot,
                           id=1, user_id=2)
    account = SimpleNamespace(balance=1000, frozen_balance=result.point)
    frozen = SimpleNamespace(change_amount=-result.point, metadata={"status": "frozen"}, save=Mock())
    billing = Mock()
    billing.get_point_account_for_update.return_value = account
    billing.get_related_point_transaction.side_effect = lambda **kw: frozen if kw["transaction_type"] == "task_cost" else None
    monkeypatch.setattr(service, "BillingMapper", billing)
    cost = Decimal(points) / 100
    actual = PricingService.calculate_settlement(result.pricing_snapshot,
        {"usage": {"charged_points": points, "provider_cost_cny": str(cost)}})
    assert actual.provider_cost_cny == cost
    for _ in range(2):
        assert GenerateService._settle_points(task, actual.point) == min(385, points)
    assert account.balance == 1000 + max(385 - points, 0)
    assert account.frozen_balance == 0
    assert billing.create_point_transaction.call_count == int(points < 385)
