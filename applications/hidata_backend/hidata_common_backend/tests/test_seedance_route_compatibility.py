"""Persisted Canvas requests must retain their meaning when switching suppliers."""
# ruff: noqa: E402
from copy import deepcopy
from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()
from applications.hidata_backend.hidata_common_backend.src.service.generation_provider_payload import (
    build_generation_provider_payload,
)
from applications.hidata_backend.hidata_common_backend.src.service.model_route_compatibility import (
    route_preserves_request,
)


def request(mode="omni_reference", roles=("reference_image",), duration=12.0):
    primary = SimpleNamespace(code="jinchuan-seedance-2-0", provider=SimpleNamespace(code="jinchuan"))
    backup = SimpleNamespace(code="rayix-seedance-2-0", provider=SimpleNamespace(code="rayix"))
    task = SimpleNamespace(model=primary, task_type="image_to_video" if roles else "text_to_video",
                           params={"generation_mode": mode, "duration": duration,
                                   "resolution": "720p", "ratio": "16:9", "generate_audio": True},
                           input_files=[{"role": role, "public_url": f"https://example.com/{index}.png"}
                                        for index, role in enumerate(roles)],
                           prompt="A blue ball", negative_prompt=None)
    return task, backup


@pytest.mark.parametrize("mode,roles", [
    ("omni_reference", ("reference_image", "reference_image", "reference_audio")),
    ("omni_reference", ("reference_image", "reference_video")),
    ("omni_reference", ()),
    ("first_last_frame", ("first_frame", "last_frame")),
    ("first_last_frame", ("first_frame",)),
])
def test_canvas_modes_preserve_real_payload_and_persisted_identity(mode, roles):
    task, backup = request(mode, roles)
    before = deepcopy(vars(task))
    assert route_preserves_request(task, backup, build_generation_provider_payload)
    assert vars(task) == before


@pytest.mark.parametrize("duration", [4.0, 5.0, 12.0, 15.0])
def test_whole_second_canvas_floats_match_supported_durations(duration):
    task, backup = request(duration=duration)
    assert route_preserves_request(task, backup, build_generation_provider_payload)


@pytest.mark.parametrize("duration", [3.0, 4.5, 16.0, float("nan"), float("inf"), True])
def test_out_of_range_fractional_and_nonfinite_durations_do_not_switch(duration):
    task, backup = request(duration=duration)
    assert not route_preserves_request(task, backup, build_generation_provider_payload)


@pytest.mark.parametrize("mode", ["video_edit", "video_extend", "unknown_mode"])
def test_unsupported_operations_are_not_reinterpreted_as_reference(mode):
    task, backup = request(mode=mode)
    assert not route_preserves_request(task, backup, build_generation_provider_payload)


def test_four_k_and_excess_materials_do_not_silently_downgrade():
    task, backup = request()
    task.params["resolution"] = "4k"
    assert not route_preserves_request(task, backup, build_generation_provider_payload)
    task, backup = request(roles=("reference_image",) * 10)
    assert not route_preserves_request(task, backup, build_generation_provider_payload)


def test_supplier_owned_reference_assets_do_not_cross_suppliers():
    task, backup = request()
    task.input_files[0]["public_url"] = "asset://ast-provider-owned"
    assert not route_preserves_request(task, backup, build_generation_provider_payload)


@pytest.mark.parametrize("changed_prompt", [False, True])
def test_only_exact_platform_reference_prefix_can_differ(monkeypatch, changed_prompt):
    from applications.hidata_backend.hidata_common_backend.src.service import generation_provider_payload
    prefix = "Platform binding for image 1"
    monkeypatch.setattr(generation_provider_payload, "build_seedance_reference_prompt",
                        lambda *args: prefix, raising=False)
    task, backup = request(duration=5)

    def build(execution):
        payload = build_generation_provider_payload(execution)
        if execution.model is backup:
            payload["prompt"] = prefix + "\n" + payload["prompt"] + (" changed instruction" if changed_prompt else "")
        return payload

    assert route_preserves_request(task, backup, build) is (not changed_prompt)
