"""Private contract between the management backend and the image execution service."""
import ipaddress
import re
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

PROTOCOL = "openai_images_v1"
SECRET_REF = r"^HIDATA_OPEN_IMAGE_KEY_[A-Z0-9_]{1,96}$"
IMAGE_SIZES = {"1024x1024", "1536x1024", "1024x1536", "auto"}
IMAGE_QUALITIES = {"low", "medium", "high", "auto", "standard", "hd"}


def valid_base_url(value: str) -> str:
    try:
        u = urlsplit(value)
        host = u.hostname or ""
        if (u.scheme != "https" or not host or u.port not in {None, 443} or u.username is not None
                or u.password is not None or u.query or u.fragment or len(value) > 1024
                or not re.fullmatch(r"[a-zA-Z0-9./:_\[\]-]+", value)
                or any(seg in {".", ".."} for seg in u.path.split("/"))):
            raise ValueError
        try:
            addr = ipaddress.ip_address(host)
        except ValueError:
            if "." not in host or host.endswith((".localhost", ".local", ".internal")):
                raise ValueError
        else:
            if not addr.is_global or addr.is_multicast:
                raise ValueError
    except (TypeError, ValueError):
        raise ValueError("需要公网 HTTPS API 根地址，不含凭据、查询参数或片段") from None
    return value.rstrip("/")


def credential_cipher(master: str) -> Fernet:
    try:
        return Fernet(master.encode("ascii"))
    except (ValueError, TypeError, UnicodeError):
        raise ValueError("未正确配置图片连接加密主密钥") from None


class ImageConnectionSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_url: str = Field(min_length=1, max_length=1024)
    upstream_model: str = Field(pattern=r"^[a-zA-Z0-9_.:/-]{1,180}$")
    secret_ref: str | None = Field(default=None, pattern=SECRET_REF)
    encrypted_key: SecretStr | None = Field(default=None, max_length=8192)

    _valid_url = field_validator("base_url")(valid_base_url)

    @model_validator(mode="after")
    def exclusive_credential(self):
        if bool(self.secret_ref) == bool(self.encrypted_key):
            raise ValueError("连接需要且仅能配置一种凭据")
        return self


def image_parameters(params: dict) -> dict:
    size = params.get("size") or "1024x1024"
    quality = params.get("quality")
    if not isinstance(size, str) or size not in IMAGE_SIZES:
        raise ValueError("图片尺寸不受支持")
    if quality is not None and (not isinstance(quality, str) or quality not in IMAGE_QUALITIES):
        raise ValueError("图片质量不受支持")
    return {"size": size, **({"quality": quality} if quality else {})}
