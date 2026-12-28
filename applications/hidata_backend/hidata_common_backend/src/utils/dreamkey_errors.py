"""Allow only product-owned messages across the public task and Canvas boundaries."""
from applications.hidata_backend.shared.providers import dreamkey, hispeed


IMAGE_RATIO_NOTICE = "参考图宽高比需在 0.4 至 2.5 之间，请补边或更换图片。"


def invalid_reference_ratio(metadata: dict | None) -> bool:
    """Use known original dimensions only. Legacy uploads can have no metadata."""
    if not isinstance(metadata, dict):
        return False
    width, height = metadata.get("width"), metadata.get("height")
    if not all(type(side) is int and side > 0 for side in (width, height)):
        return False
    return 5 * width < 2 * height or 2 * width > 5 * height


def dreamkey_problem(
    model_code: str | None, message: str | None, error_code: str | None = None,
) -> tuple[str, str] | None:
    """Map durable worker messages without exposing diagnostics or guessing at a 400."""
    if model_code == hispeed.CODE:
        if error_code in {"PROVIDER_BALANCE_INSUFFICIENT", "VIDEO_ROUTE_UNAVAILABLE"}:
            return "VIDEO_ROUTE_UNAVAILABLE", "当前视频线路暂不可用，请切换模型或稍后再试。"
        if error_code in {"GENERATION_REQUEST_REJECTED", "INVALID_PARAMETER"}:
            return "GENERATION_REQUEST_REJECTED", "本次请求未获受理，请检查参考素材、提示词和生成参数。"
        return None
    if model_code != dreamkey.CODE or not message:
        return None
    if error_code == "PROVIDER_BALANCE_INSUFFICIENT" or "错误码：PROVIDER_BALANCE_INSUFFICIENT" in message:
        return "VIDEO_ROUTE_UNAVAILABLE", "当前视频线路暂不可用，请切换模型或稍后再试。"
    if "错误码：DREAMKEY_IMAGE_REJECTED）" in message:
        return "REFERENCE_IMAGE_REJECTED", "参考图未通过内容审核，请更换参考图后重新生成。"
    if "错误码：DREAMKEY_IMAGE_RATIO）" in message:
        return "REFERENCE_IMAGE_RATIO", IMAGE_RATIO_NOTICE
    if message.startswith(("DreamKey 请求失败（HTTP 400）", "DreamKey 请求失败（HTTP 422）")):
        return "GENERATION_REQUEST_REJECTED", "本次请求未获受理，请检查参考素材、提示词和生成参数。"
    return None
