"""Compile supplier capability cards into a bounded HiSpeed publication contract.

No endpoint, credential, price or executable mapping comes from customer input.
The original supplier parameter names remain behind the publication boundary.
"""
from copy import deepcopy
import json
import re

PROTOCOL = "token6688_runtime_v1"
TASKS = {"image": "text_to_image", "video": "text_to_video", "audio": "text_to_audio",
         "chat": "text_to_text", "embedding": "text_to_text", "rerank": "text_to_text"}
RESERVED = {"prompt", "text", "negative_prompt", "model", "images", "videos", "audios", "audio", "reference_audio",
            "url", "endpoint", "headers", "method", "path", "parameters", "provider_options",
            "input_files", "api_key", "authorization", "max_points", "enable_sync_mode", "enable_base64_output",
            "first_frame", "last_frame", "image", "image_url", "image_urls"}


def parameter_schema(spec, _depth=0):
    if not isinstance(spec, dict) or _depth > 12:
        raise ValueError("Invalid supplier parameter structure")
    kind = spec.get("type", "string")
    choices = spec.get("enum")
    def enum_type(values):
        if not isinstance(values, list) or not values:
            raise ValueError("Invalid supplier enum")
        if all(type(x) is bool for x in values): return "boolean"
        if all(type(x) is int for x in values): return "integer"
        if all(type(x) in {int, float} for x in values): return "number"
        if all(isinstance(x, str) for x in values): return "string"
        raise ValueError("Mixed supplier enum types")
    if kind == "multi_enum":
        item = {"type": enum_type(choices), "enum": deepcopy(choices)} if choices else {"type": "string"}
        rule = {"type": "array", "items": item, "maxItems": min(spec.get("max_items", 50), 50)}
    else:
        types = {"int": "integer", "integer": "integer", "bool": "boolean", "boolean": "boolean",
            "number": "number", "float": "number", "double": "number", "string": "string", "str": "string",
            "text": "string", "textarea": "string", "enum": "string", "array": "array", "object": "object"}
        if kind not in types:
            raise ValueError("Unsupported supplier parameter type")
        datatype = types[kind]
        if choices:
            inferred = enum_type(choices)
            # Enum UI fields may contain typed numeric/boolean choices. Explicit
            # numeric/string fields keep their type; inconsistent cards are blocked.
            if kind == "enum": datatype = inferred
            elif inferred != datatype and not (datatype == "number" and inferred == "integer"):
                raise ValueError("Supplier enum does not match declared type")
        rule = {"type": datatype}
        if choices: rule["enum"] = deepcopy(choices)
        if datatype in {"integer", "number"}:
            for source, target in (("min", "minimum"), ("max", "maximum"), ("minimum", "minimum"), ("maximum", "maximum"), ("multipleOf", "multipleOf")):
                if type(spec.get(source)) in {int, float}: rule[target] = spec[source]
        elif datatype == "string":
            rule["maxLength"] = min(spec.get("max_length", spec.get("maxLength", 20000)), 20000)
            if "minLength" in spec: rule["minLength"] = spec["minLength"]
        elif datatype == "array":
            if not isinstance(spec.get("items"), dict): raise ValueError("Array items schema is required")
            rule["items"] = parameter_schema(spec["items"], _depth+1)
            rule["maxItems"] = min(spec.get("max_items", spec.get("maxItems", 50)), 50)
            if "minItems" in spec: rule["minItems"] = spec["minItems"]
        elif datatype == "object":
            fields = spec.get("properties", {})
            if not isinstance(fields, dict) or len(fields) > 100: raise ValueError("Invalid object properties")
            rule.update(properties={name: parameter_schema(value, _depth+1) for name, value in fields.items()},
                additionalProperties=spec.get("additionalProperties", False), maxProperties=min(spec.get("maxProperties", 100), 100))
            if "required" in spec: rule["required"] = deepcopy(spec["required"])
    label = spec.get("label") or ""
    rule["title"] = label.get("zh", label.get("en", "")) if isinstance(label, dict) else label
    if spec.get("description"): rule["description"] = spec["description"][:2000]
    default = spec.get("default")
    if default is None:
        default = next((x["value"] for x in spec.get("options", []) if x.get("is_default")), None)
    if default is not None: rule["default"] = deepcopy(default)
    return rule


def compile_card(card, price=None):
    category = card.get("type", card.get("category"))
    name = card.get("id", card.get("name"))
    if category not in TASKS or not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,150}", name):
        raise ValueError("Invalid supplier capability card")
    original = card.get("param_schema") or {x["name"]: x for x in card.get("params", [])}
    properties, defaults, mapping, required, bindings, required_groups = {}, {}, {}, [], [], []
    prompt_field = "input" if category == "audio" and name not in {"music", "voice-design", "voice-clone", "whisper-1"} else "prompt"
    for field, definition in original.items():
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", field) or not isinstance(definition, dict):
            raise ValueError("Invalid supplier parameter")
        if field in {"prompt", "text", "input"}:
            prompt_field = field
            continue
        if definition.get("type") == "upload" or definition.get("value_format") == "media_url":
            kind = "audio" if any(x in field for x in ("audio", "sample")) else "video" if "video" in field or field == "url" and category == "video" else "image"
            role = "supplier_" + field
            label = definition.get("label") or field
            binding = {"role": role, "field": field, "type": kind,
                "label": label.get("zh", field) if isinstance(label, dict) else label,
                "required": bool(definition.get("required") and not definition.get("available_when")),
                "max_count": min(definition.get("max_items", 1), 50),
                "max_bytes": min(definition.get("max_bytes", 200 * 1024 * 1024), 200 * 1024 * 1024),
                "array": definition.get("type") == "upload" and field in {"images", "videos", "audios", "attachments"}}
            if field == "attachments":
                group = []
                for media_type, title in (("image", "图片"), ("video", "视频"), ("audio", "音频")):
                    group.append(role + "_" + media_type)
                    bindings.append({**binding, "role": group[-1], "type": media_type,
                                     "label": binding["label"] + " · " + title, "required": False})
                if binding["required"]: required_groups.append(group)
            else:
                bindings.append(binding)
            continue
        public = "supplier_" + field if field in RESERVED else field
        rule = parameter_schema(definition)
        properties[public], mapping[public] = rule, field
        if "default" in rule:
            defaults[public] = deepcopy(rule["default"])
        if definition.get("required") and not definition.get("available_when"):
            required.append(public)
    if category == "chat":
        properties.update(max_tokens={"type": "integer", "minimum": 1, "maximum": 8192, "default": 512},
            temperature={"type": "number", "minimum": 0, "maximum": 2})
        mapping.update(max_tokens="max_tokens", temperature="temperature")
        defaults["max_tokens"] = 512
    if category == "embedding":
        properties["dimensions"] = {"type": "integer", "minimum": 32, "maximum": 4096}
        mapping["dimensions"] = "dimensions"
    if category == "rerank":
        properties.update(documents={"type": "array", "minItems": 1, "maxItems": 64,
            "items": {"type": "string", "minLength": 1, "maxLength": 4096}},
            top_n={"type": "integer", "minimum": 1, "maximum": 64}, return_documents={"type": "boolean"})
        mapping.update(documents="documents", top_n="top_n", return_documents="return_documents"); required.append("documents")
    if name == "voice-clone":
        properties.update(consent_agreed={"type": "boolean", "enum": [True]},
                          consent_statement_version={"type": "string", "minLength": 1, "maxLength": 100})
        mapping.update(consent_agreed="consent_agreed", consent_statement_version="consent_statement_version")
        required.extend(["consent_agreed", "consent_statement_version"])
    kind = "text" if category in {"chat", "embedding", "rerank"} or name in {"whisper-1", "voice-clone"} else category
    task = TASKS[category] if kind != "text" else "text_to_text"
    mode = properties.get("mode", {})
    text_mode = "text-to-video" if category == "video" else "text-to-image"
    if text_mode in mode.get("enum", []) and not any(x["required"] for x in bindings) and not required_groups:
        mode["default"] = defaults["mode"] = text_mode
    pricing = deepcopy(price or {})
    for channel in pricing.get("channel_groups", []):
        # Health samples do not change a model's API or price contract.
        for metric in ("avg_response_seconds", "stats_source", "success_rate_24h", "lane_no"):
            channel.pop(metric, None)
        # For token models this is a rolling representative request cost, not a
        # tariff. The supplier's per-million token prices are authoritative.
        if any(key.startswith("user_price_per_million_") for key in channel):
            channel.pop("user_price_rmb", None)
    if pricing.get("channel_groups"):
        pricing["channel_groups"].sort(key=lambda channel: json.dumps(channel, sort_keys=True))
    return {"name": name, "category": category, "kind": kind, "task_type": task,
        "contract_source": card.get("contract_source", "supplier_capability_card"),
        "prompt_field": prompt_field, "parameter_map": mapping, "defaults": defaults,
        "input_schema": {"type": "object", "properties": properties, "required": required, "additionalProperties": False},
        "file_inputs": {"min_files": len(required_groups) + sum(1 for x in bindings if x["required"]),
            "max_files": min(50, sum({x["field"]: x["max_count"] for x in bindings}.values())), "roles": bindings,
            "required_groups": required_groups},
        "display_name": card.get("display_name_zh") or card.get("display_name") or name,
        "description": (card.get("description_zh") or card.get("description") or "")[:2000],
        "pricing": pricing,
        "max_prompt_chars": min(card.get("max_prompt_chars", 20000), 1600 if category == "rerank" else 20000)}


def runtime_payload(catalog, model_id, prompt, parameters, inputs, client_id=""):
    params = {target: deepcopy(parameters[source]) for source, target in catalog["parameter_map"].items() if source in parameters}
    params[catalog["prompt_field"]] = prompt
    roles = catalog["file_inputs"]["roles"]
    visited = set()
    for spec in roles:
        if spec["field"] in visited: continue
        visited.add(spec["field"])
        accepted_roles = {x["role"] for x in roles if x["field"] == spec["field"]}
        files = [x for x in inputs if x.get("role") in accepted_roles]
        if files:
            params[spec["field"]] = [x["public_url"] for x in files] if spec["array"] else files[0]["public_url"]
    video_seconds = sum(float(x.get("duration") or 0) for x in inputs if x.get("file_type") == "video")
    if video_seconds:
        params["video_total_duration_sec"] = video_seconds
    category = catalog["category"]
    body = {"model_id": model_id, "modality": category, "params": params}
    if category == "image":
        body["operation"] = "edit" if params.get("images") else "generate"
        if params.get("images"):
            # Runtime's edit envelope requires source URLs in attachments even
            # when the model capability card names its parameter "images".
            body["attachments"] = deepcopy(params["images"])
    elif category == "audio":
        body["operation"] = "generate" if model_id == "music" else "transcribe" if model_id == "whisper-1" else "speech"
        if model_id == "voice-design": body["operation"] = "voice_design"
    elif category == "chat":
        from .open_chat_protocol import CHAT_FIELDS
        params.update({name: deepcopy(value) for name, value in parameters.items() if name in CHAT_FIELDS})
        params.setdefault("messages", [{"role": "user", "content": prompt}])
        body["async"] = True
    if client_id: body["client_request_id"] = client_id
    return body
