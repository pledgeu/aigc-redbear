"""Exercise the deployment catalog without a live provider, database or credentials."""
from copy import deepcopy
import json

import pytest

from applications.hidata_aiend.src.provider.redbearhub import catalog
from applications.hidata_aiend.src.utils.exception import BusinessException


@pytest.fixture(autouse=True)
def local_rates(monkeypatch):
    monkeypatch.setenv("REDBEARHUB_API_KEY", "offline-test-only")
    monkeypatch.delenv("REDBEARHUB_BASE_URL", raising=False)
    monkeypatch.setenv("REDBEARHUB_MODEL_POINTS_JSON", json.dumps(dict.fromkeys(catalog.MODEL_IDS, 17)))


def media(role="reference_image"):
    kind = role.rsplit("_", 1)[1] if role in ("reference_audio", "reference_video") else "image"
    return {"role": role, "type": kind, "url": f"https://media.example.org/{kind}"}


def quote(model="kling-image-4.0", *, files=None, **params):
    return catalog.prepare_quote({"model": model, "prompt": "小船", "parameters": params, "inputs": files or []})


def test_complete_catalog_maps_without_credentials(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
    setup_django()
    from applications.hidata_backend.hidata_common_backend.src.service.hispeed_catalog_sync import _mapped_models

    monkeypatch.delenv("REDBEARHUB_API_KEY")
    monkeypatch.delenv("REDBEARHUB_MODEL_POINTS_JSON")
    data = catalog.catalog()
    assert len(data["items"]) == len(_mapped_models(data)) == 24
    models = {card["id"]: card for card in data["items"]}
    assert catalog.MODEL_IDS == models.keys()
    assert models["happywan"]["file_inputs"]["max_files"] == 70
    for name in ("happywan", "happywan-prime"):
        assert models[name]["parameters"]["duration"]["enum"] == [-1, *range(4, 46)]
    assert models["seedance2.6-flash"]["file_inputs"]["max_files"] == 20
    assert models["seedance2.0-mini"]["file_inputs"]["max_files"] == 15
    assert "watermark" not in models["seedance-2.5-flash-s"]["parameters"]
    assert models["seedance2.6"]["parameters"]["resolution"]["enum"] == ["720p", "1080p", "4k"]
    models["kling-image-4.0"]["defaults"]["resolution"] = "broken"
    assert catalog.catalog()["items"][0]["defaults"]["resolution"] == "2k"
    with pytest.raises(BusinessException, match="REDBEARHUB_API_KEY"):
        quote()


@pytest.mark.parametrize("model", sorted(catalog.MODEL_IDS))
def test_every_card_accepts_canvas_defaults_and_round_trips_its_quote(model):
    card = next(card for card in catalog.catalog()["items"] if card["id"] == model)
    inputs = [media(role["role"]) for role in card["file_inputs"]["roles"] if role["required"]]
    if model == "happyhorse-1.1-i2v":
        inputs.append(media())
    request = {"model": model, "prompt": "夜色下的城市", "inputs": inputs, "parameters": card["defaults"]}
    original = deepcopy(request)
    receipt = catalog.prepare_quote(request)
    assert receipt == {"quoted_points": 17, "request": {
        "model": model, "prompt": request["prompt"], "parameters": request["parameters"],
        "max_points": 17, "input_files": inputs,
    }}
    path, payload = catalog.validate_submission(receipt["request"])
    assert path.startswith("/") and payload
    assert original == request
    assert "offline-test-only" not in str((receipt, payload, card))


@pytest.mark.parametrize("rates", [
    "", "[]", "{}", "not-json", '{"kling-image-4.0":true}', '{"kling-image-4.0":0}', '{"kling-image-4.0":-1}',
    '{"kling-image-4.0":1.5}', '{"kling-image-4.0":"1"}', '{"kling-image-4.0":9223372036854775808}',
])
def test_tariff_required_on_quote_and_again_on_submit(monkeypatch, rates):
    request = quote()["request"]
    monkeypatch.setenv("REDBEARHUB_MODEL_POINTS_JSON", rates)
    with pytest.raises(BusinessException, match="REDBEARHUB_MODEL_POINTS_JSON"):
        quote()
    with pytest.raises(BusinessException) as raised:
        catalog.validate_submission(request)
    assert raised.value.status_code == 503 and raised.value.submission_rejected


def test_submission_rejects_changed_price_or_key_removed(monkeypatch):
    request = quote()["request"]
    monkeypatch.setenv("REDBEARHUB_MODEL_POINTS_JSON", '{"kling-image-4.0":16}')
    with pytest.raises(BusinessException, match="重新报价"):
        catalog.validate_submission(request)
    monkeypatch.delenv("REDBEARHUB_API_KEY")
    with pytest.raises(BusinessException, match="REDBEARHUB_API_KEY"):
        catalog.validate_submission(request)


@pytest.mark.parametrize(("model", "params", "files"), [
    ("unknown-model", {}, []),
    ("kling-image-4.0", {"resolution": "1k"}, []),
    ("kling-image-4.0", {"n": True}, []),
    ("kling-image-4.0", {"result_type": "series", "n": 2}, []),
    ("kling-image-4.0", {"callback_url": "https://example.org"}, []),
    ("kling-4.5-preview", {"draft_id": "abc_video_1"}, []),
    ("happyhorse-1.1-r2v", {}, []),
    ("happywan", {"duration": 46}, []),
    ("happywan", {"duration": 2}, []),
    ("happywan-prime", {"duration": 3}, []),
    ("happywan-prime", {"reference_task_type": "edit"}, []),
    ("magi-2", {"seed": 4294967296}, []),
    ("magi-2", {}, [media()] * 11),
    ("magi-2", {}, [{**media(), "type": "audio"}]),
    ("magi-2", {}, [{**media(), "url": "https://127.0.0.1/private?signature=test-only"}]),
    ("seedance2.0", {}, [media("reference_audio")]),
    ("seedance2.0-fast", {"duration": 16}, []),
    ("seedance2.5", {"ratio": "1:1"}, [media("first_frame")]),
    ("seedance2.6-s", {"watermark": False}, []),
    ("seedance2.6-flash", {}, [media("reference_video")] * 6),
    ("qwen3.6-flash", {"max_tokens": 4097}, []),
    ("qwen3.6-flash", {"max_tokens": 0}, []),
    ("qwen3.6-flash", {"stream": True}, []),
    ("qwen3.6-flash", {"messages": [{"role": "user", "content": "替换"}]}, []),
    ("qwen3.6-flash", {}, [media()]),
])
def test_invalid_request_is_rejected_before_quote(model, params, files):
    with pytest.raises(BusinessException) as raised:
        quote(model, files=files, **params)
    assert raised.value.status_code == 422 and "test-only" not in str(raised.value)


def test_sparse_quote_keeps_the_original_body_and_applies_defaults_on_submit():
    files = [media()]
    receipt = quote("happywan", files=files, generate_audio=False)
    files[0]["url"] = "https://changed.example.org/file"
    assert receipt["request"]["parameters"] == {"generate_audio": False}
    _, payload = catalog.validate_submission(receipt["request"])
    assert payload["input"]["media"][0]["url"] == media()["url"]
    assert payload["parameters"]["reference_task_type"] == "reference"
    assert payload["parameters"]["resolution"] == "1080P"
    assert payload["parameters"]["audio"] is False


def test_preflight_blocks_unapproved_gateway_and_incomplete_receipts(monkeypatch):
    receipt = quote()["request"]
    with pytest.raises(BusinessException):
        catalog.validate_submission({k: v for k, v in receipt.items() if k != "input_files"})
    monkeypatch.setenv("REDBEARHUB_BASE_URL", "https://example.org/v1")
    with pytest.raises(BusinessException, match="REDBEARHUB_BASE_URL"):
        quote()


def test_documented_modes_and_media_roles():
    for model in ("happywan", "happywan-prime"):
        assert quote(model, duration=4)["request"]["parameters"]["duration"] == 4
    page = quote(files=[media("supplier_style_refer_image")], skill="webpage", resolution="1k")
    path, payload = catalog.validate_submission(page["request"])
    assert path == "/long-image-generation/kling-image-4.0"
    assert payload["contents"][1]["type"] == "style_refer_image"
    assert quote("happyhorse-1.1-i2v")["request"]["input_files"] == []
    assert quote("magi-2", seed=0)["request"]["parameters"]["seed"] == 0
    draft = quote("seedance2.5", draft=True)
    assert catalog.validate_submission(draft["request"])[1]["resolution"] == "480p"


def test_text_catalog_matches_common_quote_and_preserves_system_prompt(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
    setup_django()
    from applications.hidata_backend.hidata_common_backend.src.service import hispeed_gateway
    from applications.hidata_backend.hidata_common_backend.src.service.hispeed_catalog_sync import _mapped_models

    models = _mapped_models(catalog.catalog())
    text = next(row for row in models.values() if row["model_type"] == "text")
    assert text["input_types"] == ["text"] and text["default_params"] == {"max_tokens": 1024}
    metadata = next(v for v in text["pricing_config"].values() if isinstance(v, dict) and v.get("id"))

    def quote_locally(action, body):
        assert action == "quote"
        return catalog.prepare_quote(body)

    monkeypatch.setattr(hispeed_gateway, "_call", quote_locally)
    receipt = hispeed_gateway.quote(metadata, {"system_prompt": "写一行", "max_tokens": 96}, [], "海边")
    assert receipt["max_points"] == 17
    path, payload = catalog.validate_submission(receipt)
    assert path == "/v1/chat/completions"
    assert payload["model"] == "qwen3.6-flash" and payload["max_tokens"] == 96
    assert payload["messages"] == [{"role": "user", "content": "写一行\n\n海边"}]
    assert payload["stream"] is False and payload["enable_thinking"] is False


def test_live_models_use_the_configured_key_and_only_implemented_routes(monkeypatch):
    import httpx

    def models(url, **kwargs):
        assert url == "https://www.aicrb.com/v1/models"
        assert kwargs["headers"]["Authorization"] == "Bearer offline-test-only"
        assert kwargs["follow_redirects"] is False and kwargs["trust_env"] is False
        return httpx.Response(200, request=httpx.Request("GET", url),
                              json={"data": [{"id": name} for name in ("Seedance 2.0", "qwen3.6-flash", "unknown")]})

    monkeypatch.setattr(httpx, "get", models)
    assert {card["id"] for card in catalog.available_models()["items"]} == {"seedance2.0", "qwen3.6-flash"}
    monkeypatch.setattr(httpx, "get", lambda url, **kwargs: httpx.Response(403))
    assert not catalog.available_models()["items"]
    monkeypatch.setattr(httpx, "get", lambda url, **kwargs: httpx.Response(200, request=httpx.Request("GET", url),
                                                                        json={"bad": []}))
    with pytest.raises(BusinessException, match="保留"):
        catalog.available_models()


def test_display_only_quote_stops_before_client_call(monkeypatch):
    from applications.hidata_aiend.src.controller import hispeed_catalog_controller as controller

    monkeypatch.setattr(controller, "REDBEARHUB", True)
    monkeypatch.delenv("REDBEARHUB_API_KEY")
    monkeypatch.setattr(controller.client, "prepare_quote", lambda _: pytest.fail("sent a quote"))
    with pytest.raises(BusinessException, match="暂未开放生成"):
        controller.quote({"model": "happywan", "prompt": "test"})
