"""Published parameter schemas and deterministic tariffs share the runtime contract."""
from copy import deepcopy
import json
import re

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import SchemaError, ValidationError
from pydantic import TypeAdapter

from ..schema.open_platform_schema import resolve_parameters, validate_publication_parameters
from ..schema.pricing_schema import PricingRuleSchema
from .generation_policy import GENERATION_PROTECTED_PARAM_KEYS


MAX_JSON_BYTES = 65536
RESERVED_PARAMETERS = {"canvas_context",
                       "provider_options", "model", "model_code", "provider_code", "task_type",
                       "input_files", "api_key", "authorization", "route", "endpoint", "base_url",
                       "url", "headers", "method", "path", "secret", "secret_ref", "encrypted_key"}
RESERVED_PARAMETERS.update({"prompt", "text", "enable_sync_mode", "enable_base64_output", "max_points",
                            "image", "images", "image_url", "image_urls", "first_frame", "last_frame", "last_image",
                            "first_frame_image", "last_frame_image"})
RESERVED_PARAMETERS.update(GENERATION_PROTECTED_PARAM_KEYS)
RESERVED_PARAMETERS.update({"capabilities", "parameters", "ratios", "resolutions", "sizes", "durations",
                            "qualities", "formats", "output_formats", "sample_rates", "bit_rates", "speakers",
                            "max_reference_images", "speaker_type"})


def _bounded_json(value):
    encoded = json.dumps(value, allow_nan=False, ensure_ascii=False)
    if len(encoded.encode()) > MAX_JSON_BYTES:
        raise ValueError("Schema 或参数超过 64 KiB")


def validate_input_schema(input_schema, parameters, defaults, task_type, parameter_map=None):
    _bounded_json(defaults)
    if not input_schema:
        validate_publication_parameters(parameters, defaults, task_type)
        return {}
    if not isinstance(input_schema, dict) or input_schema.get("type") != "object":
        raise ValueError("input_schema 须为参数对象的 JSON Schema")
    _bounded_json(input_schema)
    properties = input_schema.get("properties")
    if not isinstance(properties, dict) or len(properties) > 100:
        raise ValueError("参数 Schema 必须声明 properties，最多 100 项")
    if RESERVED_PARAMETERS.intersection(properties) or any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", name) for name in properties):
        raise ValueError("参数包含保留字段或无效字段名")
    if parameters and parameters != properties:
        raise ValueError("使用 input_schema 时 parameters 须为空或与 properties 一致")
    if parameter_map is not None and properties.keys() - parameter_map.keys():
        raise ValueError("公开参数缺少供应商字段映射")
    forbidden = {"$id", "$dynamicRef", "$recursiveRef", "pattern", "patternProperties"}
    nodes = 0
    def inspect(value, depth=0):
        nonlocal nodes
        nodes += 1
        if nodes > 3000 or depth > 16:
            raise ValueError("Schema 结构过深或过大")
        if isinstance(value, dict):
            if forbidden.intersection(value):
                raise ValueError("Schema 不支持动态引用或正则匹配")
            if "$ref" in value:
                # References are expanded once at publication time. Reject recursive
                # definitions, including cycles, so customer input cannot recurse forever.
                raise ValueError("请展开 Schema 引用后发布")
            for nested in value.values():
                inspect(nested, depth + 1)
        elif isinstance(value, list):
            for nested in value:
                inspect(nested, depth + 1)
    inspect(input_schema)
    normalized = deepcopy(input_schema)
    normalized.setdefault("additionalProperties", False)
    try:
        Draft202012Validator.check_schema(normalized)
    except SchemaError as error:
        raise ValueError("input_schema 定义无效") from error
    def validate_default(name, value):
        if name not in properties:
            raise ValueError("默认参数没有对应 Schema")
        try:
            Draft202012Validator(properties[name], format_checker=FormatChecker()).validate(value)
        except ValidationError as error:
            raise ValueError("默认参数不符合 Schema") from error
    for name, spec in properties.items():
        if isinstance(spec, dict) and "default" in spec:
            validate_default(name, spec["default"])
    for name, value in defaults.items():
        validate_default(name, value)
    initial = {name: spec["default"] for name, spec in properties.items() if isinstance(spec, dict) and "default" in spec}
    initial.update(defaults)
    # Branches can require fields absent from the root required list. A partial
    # default object is not a full request: the caller may supply those fields.
    # Validate combinations only when this is the complete closed object.
    if set(properties) <= initial.keys() and normalized.get("additionalProperties") is False:
        try:
            Draft202012Validator(normalized, format_checker=FormatChecker()).validate(initial)
        except ValidationError as error:
            raise ValueError("默认参数组合不符合 Schema") from error
    return normalized


def resolve_publication_parameters(publication, supplied):
    schema = getattr(publication, "input_schema", None) or {}
    if not schema:
        return resolve_parameters(publication.parameters, publication.defaults, supplied)
    if not isinstance(supplied, dict):
        raise ValueError("parameters 须为对象")
    properties = schema.get("properties", {})
    values = {name: deepcopy(spec["default"]) for name, spec in properties.items()
              if isinstance(spec, dict) and "default" in spec}
    values.update(deepcopy(publication.defaults))
    values.update(supplied)
    _bounded_json(values)
    try:
        Draft202012Validator(schema, format_checker=FormatChecker()).validate(values)
    except Exception as error:
        # Never echo a submitted value, URL or credential through schema errors.
        raise ValueError("参数不符合已发布的 input_schema") from error
    return values


def provider_pricing_config(rule, task_type, parameters, defaults, input_schema=None):
    _bounded_json(rule)
    parsed = TypeAdapter(PricingRuleSchema).validate_python(rule)
    normalized = parsed.model_dump(mode="json")
    strategy = normalized["strategy"]
    allowed = {"fixed"}
    if task_type in {"text_to_image", "image_to_image"}:
        allowed.add("image")
    if task_type.endswith("_to_video"):
        allowed.update({"video_duration", "video_per_call"})
    if task_type == "text_to_audio":
        allowed.add("character")
    if strategy not in allowed:
        raise ValueError("此任务不支持该定价策略")
    properties = (input_schema or {}).get("properties", parameters)
    field_names = {normalized[name] for name in ("row_parameter", "column_parameter", "resolution_parameter")
                   if normalized.get(name)}
    field_names.update(normalized.get("request_parameter_multipliers", {}))
    field_names.update(normalized.get("request_parameter_surcharges", {}))
    if strategy == "video_duration":
        field_names.add(normalized["request_duration_field"])
    if field_names - properties.keys():
        raise ValueError("定价所需参数须在公开 Schema 中声明")
    if any(not isinstance(properties[name], dict) for name in field_names):
        raise ValueError("定价参数须声明具体类型和取值范围")
    if strategy == "image":
        rows = (properties[normalized["row_parameter"]].get("enum") if normalized.get("row_parameter") else [normalized["default_row"]])
        columns = (properties[normalized["column_parameter"]].get("enum") if normalized.get("column_parameter") else [normalized["default_column"]])
        matrix = normalized["price_matrix"]
        if not rows or not columns or any(str(row) not in matrix or any(str(column) not in matrix[str(row)] for column in columns) for row in rows):
            raise ValueError("每个公开图片规格组合都须有价格")
    for name in field_names:
        spec = properties[name]
        if name == normalized.get("request_duration_field"):
            if spec.get("type") not in {"integer", "number"}:
                raise ValueError("按秒定价须声明数值时长")
            if spec.get("enum") and any(type(value) not in {int, float} or value <= 0 for value in spec["enum"]):
                raise ValueError("按秒定价的时长枚举须为正数")
            if not spec.get("enum") and (spec.get("minimum", 0) <= 0 or "maximum" not in spec):
                raise ValueError("按秒定价须声明正数时长范围或枚举")
        tariffs = normalized.get("price_per_second") or normalized.get("price_per_call")
        if name == normalized.get("resolution_parameter") and tariffs:
            if not spec.get("enum") or any(str(choice) not in tariffs for choice in spec["enum"]):
                raise ValueError("每个公开分辨率都须有价格")
    # Reuse the existing quote/settlement implementation and its saved context.
    return {"version": 1, "enabled": True, "currency": "CNY",
            "quote_rule": deepcopy(normalized), "settlement_rule": deepcopy(normalized)}
