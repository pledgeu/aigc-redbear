from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()
from applications.hidata_backend.hidata_canvas_backend.src.model.canvas_model import Canvas
from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import RUNTIME_MODEL_PRICING_CONFIGS
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.service.story_planner_pricing import saved_planner_matches


def test_planner_quote_and_settlement_use_owned_graph_and_frozen_sale_rule(monkeypatch):
    model = "kimi-k3"
    prompt = "分镜素材🎬"
    context = {"canvas_id": 2, "canvas_no": "CN2", "node_id": "planner"}
    nodes = [
        {"id": "root", "type": "text", "config": {"output_mode": "story_production"}},
        {"id": "planner", "type": "text", "inputs": {"prompt": prompt, "model": model},
         "data": {"storyKey": "plan", "storyTask": True, "storyOwner": "root", "storyRun": "r1"}},
    ]
    lookup = MagicMock()
    lookup.return_value.values_list.return_value.first.return_value = nodes
    monkeypatch.setattr(Canvas, "objects", SimpleNamespace(filter=lookup))
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: GlobalPricingPolicySchema(
        point_value_cny=".01", target_margin_rate=".80", minimum_charge_points=1, usd_cny_rate="7"))

    args = dict(user_id=3, model_type="text", model_code=model, pricing_config=RUNTIME_MODEL_PRICING_CONFIGS[model],
                commercial={"module": "canvas", "sale": {"mode": "fixed", "unit_price_cny": "7"}},
                params={"canvas_context": context, "max_completion_tokens": 16000}, input_files=[], prompt=prompt)
    quote = PricingService.calculate_quote(**args)
    lookup.assert_called_once_with(pk=2, user_id=3, canvas_no="CN2",
        nodes__contains=[{"id": "planner", "data": {"storyKey": "plan", "storyTask": True}}])
    assert quote.sale_amount_cny == quote.provider_cost_cny * 2
    assert quote.point == 321
    settled = PricingService.calculate_settlement(quote.pricing_snapshot, {"output_count": 1, "usage": {"prompt_tokens": 500, "completion_tokens": 1000}})
    assert settled.provider_cost_cny == Decimal(".11")
    assert settled.point == 22
    assert PricingService.calculate_quote(**{**args, "prompt": "普通文本"}).point == 700
    assert not saved_planner_matches(nodes, "root", prompt, model)
    assert not saved_planner_matches(nodes, "planner", prompt, "another-model")
    del nodes[0]
    assert not saved_planner_matches(nodes, "planner", prompt, model)
