"""One media binding contract for compatibility discovery and request parsing.

Values remain HiSpeed-owned upload URLs; this module never fetches remote media.
Canonical fields and accepted aliases are unambiguous across published roles.
"""
from copy import deepcopy

from .seedance_public import MODEL as SEEDANCE_MODEL

SEEDANCE_REFERENCES = {"reference_images", "reference_videos", "reference_audios"}


def media_bindings(model):
    roles = model.get("file_inputs", {}).get("roles", [])
    names = {row["role"] for row in roles}
    bindings = []
    for row in roles:
        role, kind, maximum = row["role"], row["type"], row["max_count"]
        if role == "reference_image":
            canonical, aliases = "images", ["images", "image_urls", "image", "image_url"]
            if model.get("id") == SEEDANCE_MODEL:
                aliases.append("reference_images")
        elif role == "first_frame":
            canonical = "first_frame" if "reference_image" in names else "image"
            aliases = ["first_frame", "first_frame_image"] + ([] if "reference_image" in names else ["image", "image_url"])
        elif role == "last_frame":
            canonical, aliases = "last_image", ["last_image", "last_frame", "last_frame_image"]
        elif role == "reference_audio":
            canonical, aliases = "audios" if maximum > 1 else "audio", ["audio", "audios", "audio_url", "audio_urls", "reference_audio", "reference_audios"]
        elif role == "input_video":
            canonical, aliases = "video", ["video", "video_url", "input_video", "input_videos"]
        elif role == "reference_video":
            canonical = "videos"
            aliases = ["videos", "video_urls", "reference_video", "reference_videos"] + ([] if "input_video" in names else ["video", "video_url"])
        elif role.startswith("supplier_") and kind in {"image", "audio", "video"}:
            # A custom supplier role always has an exact named field. Offer the
            # familiar media alias only when no other role of this type exists.
            canonical = kind + ("s" if maximum > 1 else "") if sum(item["type"] == kind for item in roles) == 1 else role
            aliases = list(dict.fromkeys([canonical, role]))
        else:
            continue
        bindings.append({"role": role, "canonical": canonical, "aliases": aliases, "max_count": maximum,
                         "multiple": maximum > 1 or canonical in {"images", "audios", "videos"}})
    return bindings


def media_schema(model, schema):
    rules = model.get("file_inputs", {})
    roles = rules.get("roles", [])
    if not roles:
        return
    bindings = media_bindings(model)
    by_role = {binding["role"]: binding for binding in bindings}
    for binding in bindings:
        uri = {"type": "string", "format": "uri", "description": "HiSpeed 上传返回的 download_url"}
        for field in binding["aliases"]:
            multiple = (field == binding["canonical"] and binding["multiple"]) or field.endswith(("urls", "videos", "audios", "images"))
            schema["properties"][field] = ({"type": "array", "items": deepcopy(uri), "minItems": 1,
                "maxItems": binding["max_count"]} if multiple else deepcopy(uri))
            schema["properties"][field]["x-hispeed-file-role"] = binding["role"]
            if model.get("id") == SEEDANCE_MODEL and field in SEEDANCE_REFERENCES:
                schema["properties"][field]["minItems"] = 0
    schema["properties"]["input_files"] = {"type": "array", "maxItems": rules.get("max_files", 50),
        "description": "也可直接使用当前应用的 HiSpeed 文件 ID 与公开素材角色",
        "items": {"type": "object", "properties": {"file_id": {"type": "integer", "minimum": 1},
            "role": {"type": "string", "enum": [role["role"] for role in roles]}},
            "required": ["file_id", "role"], "additionalProperties": False}}
    required = [[role["role"]] for role in roles if role.get("required")]
    required.extend(rules.get("required_groups", []))
    for group in required:
        fields = {field for role in group for field in by_role.get(role, {}).get("aliases", [])}
        alternatives = [{"required": [field]} for field in sorted(fields)]
        alternatives.append({"required": ["input_files"], "properties": {"input_files": {
            "contains": {"type": "object", "properties": {"role": {"enum": group}}, "required": ["role"]}, "minContains": 1}}})
        schema.setdefault("allOf", []).append({"anyOf": alternatives})
