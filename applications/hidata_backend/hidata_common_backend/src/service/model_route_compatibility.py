"""Require equal request payloads and supported capabilities before changing channels."""
import json
import math
from types import SimpleNamespace
from applications.hidata_backend.hidata_common_backend.src.config.model_capabilities import get_model_capabilities
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


def _comparison_payload(payload):
    comparable = {key: value for key, value in payload.items() if key != "model"}
    if str(payload.get("model", "")).rsplit("/", 1)[-1] not in {
        "jinchuan-seedance-2-0", "rayix-seedance-2-0",
    }:
        return comparable
    # The legacy runtime adds a deterministic RayiX material-binding prefix.
    # Ignore only the exact prefix its own builder generates for these inputs;
    # arbitrary prompt changes and every media/parameter field still compare.
    from applications.hidata_backend.hidata_common_backend.src.service import generation_provider_payload
    bind = getattr(generation_provider_payload, "build_seedance_reference_prompt", None)
    if callable(bind):
        prefix = bind("", "rayix-seedance-2-0", payload.get("images") or [],
                      payload.get("videos") or [], payload.get("audios") or [])
        prompt = comparable.get("prompt")
        if prefix and isinstance(prompt, str) and prompt.startswith(prefix + "\n"):
            comparable["prompt"] = prompt[len(prefix) + 1:]
    return comparable


def route_preserves_request(task, candidate, build):
    if candidate.code == task.model.code and candidate.provider.code == task.model.provider.code:
        return True
    original = build(task)
    capabilities = get_model_capabilities(candidate.code, candidate.provider.code)
    for parameter, allowed_key in (("resolution", "resolutions"), ("size", "resolutions"), ("ratio", "ratios"), ("duration", "durations"), ("quality", "qualities")):
        allowed = capabilities.get(allowed_key)
        value = original.get(parameter)
        if parameter == "duration" and value is None:
            # A filtered invalid duration must not become a backup's default.
            value = (getattr(task, "params", {}) or {}).get("duration")
        if value is not None and allowed is not None:
            if parameter == "duration" and type(value) in (int, float):
                # Persisted Canvas numbers may be 5.0; compare seconds by value.
                if not math.isfinite(value) or value not in allowed:
                    return False
            elif str(value).lower() not in {str(item).lower() for item in allowed}:
                return False
    mode = (getattr(task, "params", {}) or {}).get("generation_mode") or {"image_to_image": "image_edit"}.get(task.task_type, task.task_type)
    inputs = getattr(task, "input_files", []) or []
    if task.task_type.endswith("_to_video"):
        # Canvas input modes and catalog task capabilities use different names.
        if mode == "omni_reference":
            mode = "reference_to_video" if inputs else "text_to_video"
        elif mode == "first_last_frame":
            mode = "image_to_video"
    if capabilities.get("modes") and mode not in capabilities["modes"]:
        return False
    for kind, roles in (("images", {"reference_image", "first_frame", "last_frame"}), ("videos", {"reference_video", "input_video"}), ("audios", {"reference_audio"})):
        limit = capabilities.get("max_reference_" + kind)
        if limit is not None and sum(item.get("role") in roles for item in inputs) > limit:
            return False
    total_limit = capabilities.get("max_reference_materials")
    if total_limit is not None and len(inputs) > total_limit:
        return False
    # Provider-owned portrait/reference assets cannot cross accounts/channels.
    if "asset://" in json.dumps(original, ensure_ascii=False):
        return False
    other = SimpleNamespace(**vars(task))
    other.model = candidate
    try:
        backup = build(other)
    except (BusinessException, ValueError):
        return False
    first, second = _comparison_payload(original), _comparison_payload(backup)
    from applications.hidata_backend.shared.providers import token6688_video as video
    stable_code = next((code for code in (task.model.code, candidate.code) if code in video.STABLE_MODELS), None)
    if stable_code:
        family = video.STABLE_MODELS[stable_code].get("preferred_family")
        suffix = stable_code.removeprefix("token6688-stable-")
        equivalent = {stable_code, "jinchuan-" + suffix, "doubao-" + suffix}
        if stable_code == "token6688-stable-happywan":
            family = "happywan"
            equivalent = {stable_code, "alibailian-happywan"}
            snapshot = getattr(task, "pricing_snapshot", None) or {}
            commercial = snapshot.get("commercial") or {}
            if task.model.code == "alibailian-happywan" and "retail_basis" not in commercial:
                return False
            if task.model.code == stable_code and not commercial.get("happywan_cost_config"):
                return False
        if family == "seedance2.0":
            equivalent.add("rayix-seedance-2-0")
        if not family or any(code not in equivalent for code in (task.model.code, candidate.code)):
            return False
        stable, other = (first, second) if task.model.code == stable_code else (second, first)
        # These controls are generated from the task and quote checkpoint. They
        # are transport metadata, not changed creative input or model quality.
        options = stable.get("provider_options") or {}
        if set(options) - {"mode", "quality", "videos_durations", "audios_durations", "_quoted_lane_ids"}:
            return False
        try:
            video.build_body(stable_code, stable)
        except video.Token6688Error:
            return False
        stable.pop("provider_options", None)
        if family == "happywan":
            # Both routes carry the same trusted duration metadata. Neither
            # model is allowed to introduce a creative provider option.
            other_options = other.get("provider_options") or {}
            if set(other_options) - {"mode", "videos_durations", "audios_durations"}:
                return False
            other.pop("provider_options", None)
        # Strip only the exact output-specification wrapper the existing
        # builder can reconstruct around this unchanged user prompt.
        from applications.hidata_backend.hidata_common_backend.src.service.generation_provider_payload import build_generation_prompt
        if other.get("prompt") == build_generation_prompt(stable.get("prompt", ""), task.task_type, other):
            other["prompt"] = stable.get("prompt", "")
    return first == second
