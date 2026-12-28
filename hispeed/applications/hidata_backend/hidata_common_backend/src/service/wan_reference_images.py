"""Provider-only Wan image sizing; original assets and reference order stay intact."""
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

WAN_REFERENCE_MODELS = frozenset({"wan3-0-video", "jinchuan-wan-3-0"})
WAN_IMAGE_MIN_PROCESS = "image/resize,m_mfit,w_240,h_240,limit_0"
WAN_IMAGE_MAX_PROCESS = "image/resize,m_lfit,w_8000,h_8000,limit_1"


def wan_reference_image_process(snapshot):
    """Wan's documented image bounds are 240–8000px per side and ratio <= 8.

    Only transform known dimensions. For an undersized image, preserving the
    <= 8 ratio bounds the enlarged long edge to <= 1920px. Missing legacy
    metadata must not cause already large, valid references to be downscaled.
    """
    if snapshot.get("role") not in {"reference_image", "first_frame", "last_frame"}:
        return None
    try:
        width, height = int(snapshot.get("width")), int(snapshot.get("height"))
    except (TypeError, ValueError, OverflowError):
        return None
    if min(width, height) <= 0:
        return None
    if max(width, height) > 8 * min(width, height):
        raise BusinessException("Wan 3.0参考图的长短边比例不能超过8:1，请调整参考图后重试", 400)
    if min(width, height) < 240:
        return WAN_IMAGE_MIN_PROCESS
    if max(width, height) > 8000:
        return WAN_IMAGE_MAX_PROCESS
    return None


def normalize_wan_reference_images(snapshots, resolve_url):
    normalized = []
    for raw in snapshots:
        item = dict(raw) if isinstance(raw, dict) else raw
        process = wan_reference_image_process(item) if isinstance(item, dict) else None
        if process:
            item["public_url"] = resolve_url(item, process)
        normalized.append(item)
    return normalized


def managed_wan_reference_url(snapshot, process):
    """Use the existing production signer or the unsigned development URL contract."""
    from urllib.parse import urlencode, urlsplit
    from applications.hidata_backend.hidata_common_backend.src.utils.oss_util import oss_util

    url = str(snapshot.get("public_url") or "")
    signer = getattr(oss_util, "build_access_url", None)
    if callable(signer):
        key = (oss_util.extract_managed_object_key(snapshot.get("storage_path"))
               or oss_util.extract_managed_object_key(url))
        if key:
            return signer(key, url, process=process)
    parsed = urlsplit(url)
    if parsed.query or parsed.fragment or not oss_util.extract_managed_object_key(url):
        raise BusinessException("Wan 3.0参考图每边需为240–8000像素；该地址无法安全处理，请重新上传符合尺寸的图片", 400)
    return f"{url}?{urlencode({'x-oss-process': process})}"
