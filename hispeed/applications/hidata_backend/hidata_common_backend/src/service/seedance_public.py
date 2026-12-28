"""Stable customer identity, independent of private supplier routing."""
from applications.hidata_backend.shared.providers import dreamkey

MODEL = dreamkey.MODEL_ID
NAME = 'Seedance 2.5'


def model_id(value):
    return MODEL if value == dreamkey.CODE else value


def stored_id(value):
    return dreamkey.CODE if value == MODEL else value


def aliases(value):
    return (dreamkey.CODE, MODEL) if value in {dreamkey.CODE, MODEL} else (value,)


def receipt_fields(metadata):
    """Only expose typed result fields. Task and client IDs come from HiSpeed."""
    if not isinstance(metadata, dict):
        return {}
    result = {key: metadata[key] for key in ("priority", "execution_expires_after", "frames", "duration",
                                             "seed", "framespersecond") if type(metadata.get(key)) is int}
    for key in ("generate_audio", "draft"):
        if type(metadata.get(key)) is bool:
            result[key] = metadata[key]
    if dreamkey.receipt_ratio(metadata.get("ratio")):
        result["ratio"] = metadata["ratio"]
    for key in ("service_tier", "resolution", "output_format"):
        if metadata.get(key) in dreamkey.PARAMETERS[key]["enum"]:
            result[key] = metadata[key]
    tools = metadata.get("tools")
    if isinstance(tools, list):
        result["tools"] = [{"type": "web_search"} for item in tools
                           if isinstance(item, dict) and item.get("type") == "web_search"]
    return result


def receipt_usage(usage):
    if not isinstance(usage, dict):
        return {}
    result = {key: usage[key] for key in ("total_tokens", "completion_tokens") if type(usage.get(key)) is int}
    tools = usage.get("tool_usage")
    if isinstance(tools, dict) and type(tools.get("web_search")) is int:
        result["tool_usage"] = {"web_search": tools["web_search"]}
    return result
