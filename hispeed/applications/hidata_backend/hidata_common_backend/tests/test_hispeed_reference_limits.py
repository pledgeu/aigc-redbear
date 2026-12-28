"""Reference modes and quality limits missing from pinned publication schemas."""
import json

import pytest

from applications.hidata_backend.hidata_common_backend.tests.test_hispeed_input_generation import (
    GenerateTask, PointTransaction, auth, chain, environment, import_supplier, input_runtime, make_app, supplier_runtime,
    tick, upload_references,
)
from applications.hidata_backend.shared.providers.open_runtime_protocol import compile_card, media_parameters, runtime_payload


def _card(name, quality="standard"):
    return compile_card({"type": "video", "name": name, "param_schema": {
        "mode": {"type": "enum", "enum": ["text-to-video", "reference", "first-frame", "first-last", "keyframes", "extend"]},
        "quality": {"type": "string", "default": quality},
        "images": {"type": "upload", "max_items": 30},
        "videos": {"type": "upload", "max_items": 10},
        "audios": {"type": "upload", "max_items": 10},
    }})


def _files(images=0, videos=0, audios=0):
    return [{"role": "supplier_" + field, "public_url": f"https://input.example/{field}/{index}"}
            for field, count in (("images", images), ("videos", videos), ("audios", audios))
            for index in range(count)]


@pytest.mark.parametrize("model,quality,count,blocked", [
    ("seedance-2-5-special", "flash", 1, "first-frame"),
    ("seedance-2-5-promo", "flash", 1, "first-frame"),
    ("seedance-2-0-special", "高清", 1, "first-frame"),
    ("kling-v4", "flash", 2, "first-last"),
])
def test_auto_mode_respects_quality_but_never_rewrites_an_explicit_choice(model, quality, count, blocked):
    catalog = _card(model, quality)
    files = _files(count)
    supplied = {}
    assert media_parameters(catalog, supplied, files, {}) == {"mode": "reference"}
    assert supplied == {}
    assert media_parameters(catalog, {}, files, {"quality": "standard"}) == {"mode": blocked}
    assert media_parameters(catalog, {"quality": quality}, files, {"quality": "standard"})["mode"] == "reference"
    with pytest.raises(ValueError, match="档位"):
        media_parameters(catalog, {"mode": blocked}, files, {})
    assert media_parameters(_card("other", quality), {}, files, {}) == {"mode": blocked}


@pytest.mark.parametrize("name", ["seedance-2-5", "seedance-2-5-promo", "seedance-2-5-special"])
def test_flash_limits_apply_independently_to_each_media_type(name):
    catalog = _card(name)
    flash = {"quality": "flash"}
    assert media_parameters(catalog, flash, _files(10, 5, 5), {})["mode"] == "reference"
    for files, message in [(_files(11), "10 张"), (_files(1, 6), "5 段"), (_files(1, 1, 6), "5 段")]:
        with pytest.raises(ValueError, match=message):
            media_parameters(catalog, flash, files, {})
        assert media_parameters(catalog, {"quality": "标准"}, files, {})["mode"] == "reference"
    if name == "seedance-2-5":
        assert media_parameters(catalog, flash, _files(1), {})["mode"] == "first-frame"
        assert media_parameters(catalog, flash, _files(2), {})["mode"] == "first-last"


@pytest.mark.parametrize("resolution", ["480p", "1080p"])
def test_special_standard_first_frame_requires_720p_without_changing_explicit_user_mode(resolution):
    catalog = _card("seedance-2-5-special", "标准")
    files = _files(1)
    defaults = {"resolution": resolution}
    assert media_parameters(catalog, {}, files, defaults) == {"mode": "reference"}
    first = {"mode": "first-frame"}
    with pytest.raises(ValueError, match="720p"):
        media_parameters(catalog, first, files, defaults)
    assert first == {"mode": "first-frame"}
    assert media_parameters(catalog, {"resolution": "720p"}, files, defaults)["mode"] == "first-frame"
    assert media_parameters(catalog, first, files, {}) == first
    assert media_parameters(catalog, {"mode": "reference"}, files, defaults) == {"mode": "reference"}
    assert media_parameters(catalog, {}, [], defaults) == {}


@pytest.mark.parametrize("files", [_files(1, 0, 1), _files(1, 1), _files(1, 1, 1)])
def test_special_economy_mixed_references_require_flash_without_a_global_1080p_ban(files):
    catalog = _card("seedance-2-5-special", "标准")
    with pytest.raises(ValueError, match="720p.*Flash"):
        media_parameters(catalog, {"resolution": "480p"}, files, {})
    for params in ({"quality": "flash", "resolution": "480p"}, {"resolution": "720p"}, {"resolution": "1080p"}):
        assert media_parameters(catalog, params, files, {}) == {**params, "mode": "reference"}
    promo = _card("seedance-2-5-promo", "标准")
    assert media_parameters(promo, {"resolution": "480p"}, files, {})["mode"] == "reference"


@pytest.mark.parametrize("name,limit", [("kling-v4", 15), ("magi-2", 17)])
def test_combined_limit_is_stricter_than_sum_of_role_limits(name, limit):
    catalog = _card(name)
    videos = 5 if name == "kling-v4" else 3
    full = _files(10, videos, limit - 10 - videos)
    assert media_parameters(catalog, {}, full, {}) == {"mode": "reference"}
    with pytest.raises(ValueError, match=str(limit)):
        media_parameters(catalog, {}, [*full, *_files(audios=1)], {})


@pytest.mark.parametrize("model", ["seedance-2-5", "seedance-2-0-official", "kling-v4"])
def test_extension_takes_one_source_video(model):
    catalog = _card(model)
    params = {"mode": "extend", "quality": "flash" if model == "kling-v4" else "标准"}
    assert media_parameters(catalog, params, _files(videos=1), {}) == params
    with pytest.raises(ValueError, match="续写"):
        media_parameters(catalog, params, _files(videos=2), {})
    if model == "kling-v4":
        with pytest.raises(ValueError, match="续写"):
            media_parameters(catalog, params, _files(1, 1), {})
        # The supplier accepts standard extension despite a narrower UI card.
        assert media_parameters(catalog, {"mode": "extend"}, _files(videos=1), {})["mode"] == "extend"
    else:
        assert media_parameters(catalog, params, _files(1, 1), {}) == params


def test_kling_frame_modes_only_take_ordered_images():
    catalog = _card("kling-v4")
    for mode in ("first-frame", "keyframes"):
        files = _files(10)
        params = media_parameters(catalog, {"mode": mode}, files, {})
        body = runtime_payload(catalog, "kling-v4", "test", params, files)
        assert body["params"]["images"] == [item["public_url"] for item in files]
        assert body["params"]["mode"] == mode
        for invalid in ([], _files(11), _files(2, 1), _files(2, 0, 1)):
            with pytest.raises(ValueError):
                media_parameters(catalog, {"mode": mode}, invalid, {})
    with pytest.raises(ValueError, match="关键帧"):
        media_parameters(catalog, {"mode": "keyframes"}, _files(1), {})
    with pytest.raises(ValueError, match="档位"):
        media_parameters(catalog, {"mode": "keyframes", "quality": "flash"}, _files(2), {})
    with pytest.raises(ValueError, match="首帧"):
        media_parameters(_card("other"), {"mode": "first-frame"}, _files(2), {})


def test_kling_only_preserves_sound_from_a_reference_clip():
    catalog = _card("kling-v4")
    keep = {"keep_original_audio": True}
    assert media_parameters(catalog, keep, _files(1, 1), {})["mode"] == "reference"
    with pytest.raises(ValueError, match="保留原声"):
        media_parameters(catalog, keep, _files(1), {})
    with pytest.raises(ValueError, match="保留原声"):
        media_parameters(catalog, {**keep, "mode": "edit"}, _files(videos=1), {})
    assert media_parameters(catalog, {"keep_original_audio": False}, _files(1), {})["mode"] == "first-frame"


@pytest.mark.parametrize("name,quality,parameter,bad,good", [
    ("seedance-2-5-promo", "flash", "resolution", "1080p", "480p"),
    ("seedance-2-5-special", "flash", "resolution", "1080p", "720p"),
    ("seedance-2-5", "flash", "resolution", "1080p", "720p"),
    ("seedance-2-0-official", "mini", "resolution", "1080p", "720p"),
    ("seedance-2-0-promo", "fast", "resolution", "1080p", "480p"),
    ("seedance-2-0-promo", "标准", "aspect_ratio", "adaptive", "1:1"),
    ("seedance-2-0-special", "高清", "aspect_ratio", "1:1", "21:9"),
    ("kling-v4", "flash", "resolution", "1080p", "720p"),
    ("kling-v4", "flash", "duration", "21", "20"),
])
def test_tier_specific_options_consider_publication_defaults_and_user_overrides(name, quality, parameter, bad, good):
    catalog = _card(name, quality)
    defaults = {parameter: bad}
    files = _files(1, 1)
    with pytest.raises(ValueError):
        media_parameters(catalog, {}, files, defaults)
    assert media_parameters(catalog, {parameter: good}, files, defaults)["mode"] == "reference"
    assert media_parameters(catalog, {}, [], defaults) == {}  # Existing text-only contract.


def test_resolution_and_ratio_constraints_remain_scoped_to_the_affected_supplier_tiers():
    catalog = _card("seedance-2-0-special", "标准")
    with pytest.raises(ValueError, match="720p"):
        media_parameters(catalog, {"resolution": "480p"}, _files(1, 0, 1), {})
    assert media_parameters(catalog, {"resolution": "480p"}, _files(1, 1), {})["mode"] == "reference"
    assert media_parameters(catalog, {"resolution": "720p"}, _files(1, 1, 1), {})["mode"] == "reference"
    assert media_parameters(_card("kling-v4"), {"aspect_ratio": "adaptive"}, _files(1, 1), {})["mode"] == "reference"
    assert media_parameters(_card("kling-v4", "flash"), {"mode": "edit", "duration": "30"},
                            _files(videos=1), {})["mode"] == "edit"


def test_flash_single_image_uses_reference_for_both_estimate_and_submit(input_runtime, supplier_runtime, tmp_path):
    env, calls, state, _ = input_runtime
    model = "seedance-2-5-promo"
    card = next(item for item in state["cards"] if item["type"] == "video")
    card["name"] = model
    card["param_schema"]["quality"] = {"type": "enum", "enum": ["标准", "flash"], "default": "标准"}
    import_supplier(supplier_runtime[1])
    _, key = make_app(env, "flash")
    files, _ = upload_references(env, key, ["image"], tmp_path)
    params = {"quality": "flash"}
    payload = {"model": model, "prompt": "hello", "parameters": params, "input_files": files}
    before = len(calls)
    for action in ("quotes", "generations"):
        bad = {**payload, "parameters": {**params, "mode": "first-frame"}}
        response = env.external.post("/api/open/v1/" + action, headers=auth(key), json=bad)
        assert response.status_code == 422
    assert len(calls) == before and not GenerateTask.objects.exists() and not PointTransaction.objects.exists()
    assert env.external.post("/api/open/v1/quotes", headers=auth(key), json=payload).status_code == 200
    headers = {**auth(key), "Idempotency-Key": "flash-reference"}
    result = env.external.post("/api/open/v1/generations", headers=headers, json=payload)
    assert result.status_code == 202
    task = GenerateTask.objects.get()
    tick(task)
    sent, = [json.loads(body)["params"] for _, path, body in calls if path.endswith("/model-runtime/invoke")]
    estimates = [json.loads(body)["params"] for _, path, body in calls if path == "/v1/pricing-estimate"]
    assert estimates and all(estimate == sent for estimate in estimates)
    assert sent["mode"] == "reference" and len(sent["images"]) == 1
    assert env.external.post("/api/open/v1/generations", headers=headers, json=payload).json()["task_id"] == task.task_id
    assert PointTransaction.objects.filter(transaction_type="task_cost").count() == 1
