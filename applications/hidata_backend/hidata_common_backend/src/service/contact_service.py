import base64
import binascii

from ..model.system_model import SystemConfig
from ..utils.exception import BusinessException

WECHAT_GROUP_KEY = "contact.wechat_group_qr"
MAX_QR_BYTES = 512 * 1024


def validate_group_qr(value):
    if not value:
        return
    header, _, encoded = value.partition(",")
    signatures = {
        "data:image/png;base64": b"\x89PNG\r\n\x1a\n",
        "data:image/jpeg;base64": b"\xff\xd8\xff",
    }
    if header in signatures and len(encoded) <= 4 * ((MAX_QR_BYTES + 2) // 3):
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            raw = b""
        if len(raw) <= MAX_QR_BYTES and raw.startswith(signatures[header]):
            return
    raise BusinessException("请上传不超过 512 KB 的 PNG 或 JPEG 群二维码", 422)


def public_group_qr():
    return (
        SystemConfig.objects.filter(config_key=WECHAT_GROUP_KEY, status=1)
        .values_list("config_value", flat=True)
        .first()
        or ""
    )
