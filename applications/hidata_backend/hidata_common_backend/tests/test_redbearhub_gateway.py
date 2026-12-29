"""Test against the production provider using only in-memory transports."""
from types import SimpleNamespace
from unittest.mock import Mock
import pytest

from applications.hidata_aiend.src.provider.redbearhub import catalog
from applications.hidata_aiend.src.utils.exception import BusinessException as AIEndError
from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()
from applications.hidata_backend.hidata_common_backend.src.schema.generation_schema import GenerateTaskCreateSchema
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service import (
    hispeed_gateway as gateway, model_access_service as access, module_pricing_service as sales,
)
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService
from applications.hidata_backend.hidata_common_backend.src.service.hispeed_catalog_sync import _mapped_models
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.shared.providers import hispeed as provider


@pytest.fixture
def hub(monkeypatch):
    monkeypatch.setattr(provider, "PROVIDER_CODE", "redbearhub")
    monkeypatch.setattr(provider, "PREFIX", "redbearhub-")
    monkeypatch.setattr(provider, "REDBEARHUB", True)
    monkeypatch.setattr(provider, "REQUEST_KEY", "redbearhub_request")
    monkeypatch.setenv("REDBEARHUB_API_KEY", "offline-only")
    monkeypatch.setenv("REDBEARHUB_MODEL_POINTS_JSON", '{"qwen3.6-flash":17,"happywan":43}')
    monkeypatch.setattr(sales, "read_tariff", lambda *_: None)
    policy = GlobalPricingPolicySchema(point_value_cny="0.01", target_margin_rate="0.5", usd_cny_rate="7")
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: policy)
    monkeypatch.setattr(gateway, "_call", lambda action, body: catalog.prepare_quote(body))
    return _mapped_models(catalog.catalog())


@pytest.mark.parametrize("model_id, family, price", [("qwen3.6-flash", "text", 17), ("happywan", "video", 43)])
def test_hub_pricing_and_dispatch(hub, model_id, family, price, monkeypatch):
    code = "redbearhub-" + model_id
    model = SimpleNamespace(**hub[code], code=code, provider=SimpleNamespace(code="redbearhub"))
    monkeypatch.setattr(access, "select_generation_model", lambda *_: model)
    assert not provider.is_allowed("hispeed", "hispeed-" + model_id)
    data = GenerateTaskCreateSchema(model_code=code, prompt="test", task_type="text_to_" + family)
    _, _, _, quote = GenerateService._prepare_generation_request(1, data)
    assert quote.point == price
    frozen = quote.pricing_snapshot["redbearhub_request"]
    assert frozen["model"] == model_id and frozen["max_points"] == price
    assert "hispeed_request" not in quote.pricing_snapshot
    task = SimpleNamespace(task_id="GTlocal", model=model, pricing_snapshot=quote.pricing_snapshot)
    result = {"model": model_id, "provider_name": "redbearhub", "provider_task_id": "test-result",
              "usage": {"charged_points": price}}
    post = Mock(return_value={"state": "completed", "provider_task_id": "test-result", "result": result})
    monkeypatch.setattr(gateway.aiend_client, "provider_job", post)
    save = Mock()
    assert gateway.advance(task, {"model_code": code, "provider_code": "redbearhub"}, {}, save) == result
    assert post.call_args.args[0]["model"] == "redbearhub/" + model_id
    if family == "text":
        assert [c.args[0]["phase"] for c in save.call_args_list] == ["submitting", "completed"]
    assert PricingService.calculate_settlement(quote.pricing_snapshot, result).point == price


def test_canvas_whole_seconds_are_quoted_as_integers_without_rounding(hub):
    # CanvasNodeSchema serializes an integer duration as a float.
    metadata = hub["redbearhub-happywan"]["pricing_config"]["redbearhub"]
    params = {"duration": 4.0, "resolution": "480P", "ratio": "16:9", "generate_audio": False}
    receipt = gateway.quote(metadata, params, [], "海边")
    assert type(receipt["parameters"]["duration"]) is int
    assert receipt["parameters"]["duration"] == 4
    assert catalog.validate_submission(receipt)[1]["parameters"]["duration"] == 4
    with pytest.raises(AIEndError, match="duration"):
        gateway.quote(metadata, {**params, "duration": 4.5}, [], "海边")


@pytest.mark.parametrize("value", ["", "wrong", "0", "99", "17,99"])
def test_test_account_gate_prevents_quotes_creation_and_dispatch(hub, monkeypatch, value):
    monkeypatch.setenv("APP_GENERATION_TEST_USER_ID", value)
    data = GenerateTaskCreateSchema(model_code="redbearhub-qwen3.6-flash", prompt="test", task_type="text_to_text")
    task = SimpleNamespace(user_id=17, model=SimpleNamespace(code=data.model_code),
                           pricing_snapshot={"redbearhub_request": {"model": "qwen3.6-flash"}})
    for action in (lambda: GenerateService._prepare_generation_request(17, data),
                   lambda: GenerateService._create_task(17, data, "k", "t"),
                   lambda: gateway.advance(task, {"model_code": data.model_code}, {}, Mock())):
        with pytest.raises(gateway.BusinessException) as caught:
            action()
        assert caught.value.status_code == 403
    monkeypatch.setenv("APP_GENERATION_TEST_USER_ID", "17")
    gateway.check_generation_access(17)


@pytest.fixture
def priced(hub, monkeypatch):
    monkeypatch.setenv("REDBEARHUB_VIDEO_PRICING", "terminal_v1")

    def quote(model="happywan", resolution="480p", duration=4, media=(), **params):
        code = "redbearhub-" + model
        files = [{"file_type": kind, "role": "reference_" + kind, "duration": seconds,
                  "public_url": f"https://assets.example.com/{index}"}
                 for index, (kind, seconds) in enumerate(media)]
        return PricingService.calculate_quote(
            model_code=code, model_type="video", pricing_config=hub[code]["pricing_config"],
            params={"resolution": resolution, "duration": duration, "ratio": "16:9", **params},
            input_files=files, prompt="测试")

    return quote


def _bill(quote, **usage):
    snapshot = quote.pricing_snapshot
    return PricingService.calculate_settlement(snapshot, {
        "model": snapshot["redbearhub_request"]["model"], "provider_name": "redbearhub",
        "provider_task_id": "original", "usage": {"charged_points": quote.point, **usage}
    }, provider_task_id="original")


def test_all_metered_scenarios_revalidate_before_dispatch(priced):
    from applications.shared.redbearhub_video import RATES
    from decimal import Decimal, ROUND_CEILING
    count = 0
    assert len(RATES) == 14
    for model, card in RATES.items():
        for tier, rates in card["tiers"].items():
            for lane in set(rates) & {"text", "image", "video"}:
                media = {"text": [], "image": [("image", None)], "video": [("video", 3)]}[lane]
                quote = priced(model, tier, media=media)
                request = quote.pricing_snapshot["redbearhub_request"]
                _, payload = catalog.validate_submission(request)
                assert "video_meter" not in str(payload)
                assert request["max_points"] == quote.point
                assert request["video_meter"]["lane"] == lane
                if card["unit"] == "second":
                    result = _bill(quote, output_video_duration=4, input_video_duration=3 if media else 0)
                    expected = 4 * Decimal(rates[lane])
                    if lane == "video":
                        expected += 3 * Decimal(rates.get("input_video", 0))
                    assert quote.point == result.point
                else:
                    result = _bill(quote, completion_tokens=12345, total_tokens=23456)
                    expected = Decimal(rates[lane]) * 12345 / 1_000_000
                assert result.sale_amount_cny == expected
                assert result.point == int((expected * 100).to_integral_value(rounding=ROUND_CEILING))
                count += 1
    assert count == 90


def test_materials_are_added_before_rounding_and_reconciled_by_usage(priced):
    from decimal import Decimal
    q = priced("happywan-prime", "480P", duration=4.0, media=[("video", 1), ("image", None), ("video", 2)])
    assert q.point == 201  # 1.386 + 0.6237, rounded once
    settled = _bill(q, duration=6, output_video_duration=4, input_video_duration=2)
    assert settled.point == 181  # 1.386 + 0.4158
    assert settled.sale_amount_cny == Decimal("1.8018")
    assert settled.pricing_snapshot["settlement_result"]["video_bill"]["input_cny"] == "0.4158"
    assert "settlement_result" not in q.pricing_snapshot
    assert priced(media=[("image", None)]).point == 94
    assert priced(media=[("video", 4)]).point == 188
    assert priced("magi-2", "1080p", media=[("video", None)]).point == 184
    assert _bill(priced("magi-2", "1080p"), output_video_duration=9).point == 184


def test_no_fixed_price_bypass_and_no_unverified_usage(priced):
    for bad in [None, -1, 0, "nan", "Inf", True]:
        with pytest.raises(gateway.BusinessException):
            priced(media=[("video", bad)])
    for model in ("seedance2.0-mini", "seedance2.5-s", "seedance2.6-s"):
        with pytest.raises(gateway.BusinessException):
            priced(model)
    with pytest.raises(gateway.BusinessException):
        priced("happyhorse-1.0-video-edit", "480p", media=[("video", 4)])
    q = priced("seedance2.0", "4k")
    assert _bill(q, total_tokens=100000).point == 208
    for invalid in [None, 0, True, -1, "900", 1.5]:
        with pytest.raises(gateway.BusinessException):
            _bill(q, completion_tokens=invalid, output_video_duration=4)
    with pytest.raises(gateway.BusinessException):
        _bill(priced(duration=-1))
    assert _bill(priced(duration=-1), output_video_duration=5).point == 117


def test_snapshot_keeps_authorized_rates_and_rejects_changed_submission(priced, monkeypatch):
    from applications.shared.redbearhub_video import RATES
    original = priced()
    request = original.pricing_snapshot["redbearhub_request"]
    with pytest.raises(AIEndError):
        catalog.validate_submission({**request, "max_points": 1})
    with pytest.raises(AIEndError):
        catalog.validate_submission({**request, "parameters": {**request["parameters"], "duration": 5}})
    monkeypatch.setitem(RATES["happywan"]["tiers"]["480p"], "text", "1.75")
    with pytest.raises(AIEndError):
        catalog.validate_submission(request)
    assert _bill(original, output_video_duration=4).point == 94
    assert priced().point == 700
    with pytest.raises(gateway.BusinessException):
        PricingService.calculate_settlement(original.pricing_snapshot, {
            "model": "happywan", "provider_name": "redbearhub", "provider_task_id": "other",
            "usage": {"output_video_duration": 4}}, provider_task_id="original")


def test_only_public_video_models_have_terminal_prices(priced, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.controller import ai_controller
    from applications.hidata_backend.hidata_common_backend.src.schema.ai_schema import PublicModelDirectory
    visible = PublicModelDirectory(items=[
        {"code": "redbearhub-happywan", "model_type": "video", "name": "HappyWan"},
        {"code": "redbearhub-seedance2.0-s", "model_type": "video", "name": "Not priced"}])
    monkeypatch.setattr(ai_controller.AiService, "public_model_directory", lambda: visible)
    prices = ai_controller.public_video_prices()
    assert prices.point_value_cny == "0.01"
    assert len(prices.items) == 3
    assert prices.items[0].model_dump() == dict(code="redbearhub-happywan", resolution="480p",
        unit="second", text="0.234", image="0.234", video="0.234", input_video="0.234")


def test_late_usage_from_same_job_can_fill_missing_count_but_cannot_change_it(priced, monkeypatch):
    quote = priced("seedance2.5", "720p")
    assert quote.provider_cost_cny is None and quote.pricing_snapshot["quote_result"]["provider_cost_cny"] is None
    task = SimpleNamespace(pricing_snapshot=quote.pricing_snapshot, model=SimpleNamespace(model_type="video"))
    saved = {"provider_task_id": "existing"}
    result = {**saved, "model": "seedance2.5", "provider_name": "redbearhub", "usage": {"charged_points": quote.point}}
    full = {**result, "usage": {**result["usage"], "completion_tokens": 40000}}
    poll = Mock(return_value={**saved, "state": "completed", "result": full})
    monkeypatch.setattr(gateway.aiend_client, "provider_job", poll)
    refreshed = gateway.refresh_media(task, saved, result)
    assert poll.call_args.args[0]["action"] == "poll"
    assert PricingService.calculate_settlement(quote.pricing_snapshot, refreshed).point == 224
    with pytest.raises(gateway.BusinessException):
        gateway.refresh_media(task, saved, {**result, "usage": {"completion_tokens": 123}})


def test_seedance_reference_receipt_and_reservation_example(priced):
    q = priced("seedance2.0", "720p", duration=5)
    meter = q.pricing_snapshot["redbearhub_request"]["video_meter"]
    assert meter["reservation"]["quantity"] == "108900"
    assert q.point == _bill(q, completion_tokens=108900).point == 401
    reference = priced("seedance2.0", "720p", duration=5, media=[("video", 4)])
    assert _bill(reference, completion_tokens=108900).point == 244
