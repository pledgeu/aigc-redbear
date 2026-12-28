from copy import copy
from functools import lru_cache
import re
from urllib.parse import unquote, urlsplit

import alibabacloud_oss_v2 as oss
from alibabacloud_oss_v2.signer import SignerV4

from applications.hidata_backend.hidata_common_backend.src.config.env import get_env
from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)

_LOGICAL_KEY = re.compile(r"hidata_ai(?:/[A-Za-z0-9_-][A-Za-z0-9._-]*)+")


def _object_prefix() -> str:
    prefix = get_env("HISPEED_OSS_PREFIX") or ""
    if prefix and not re.fullmatch(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*", prefix):
        raise RuntimeError("HISPEED_OSS_PREFIX must be a relative path with no trailing slash")
    return prefix


def logical_url_key(path: str) -> str:
    """Convert an OSS URL path to a database key, excluding other namespaces."""
    prefix = _object_prefix()
    if not prefix:
        return unquote(path).lstrip("/")
    root = f"/{prefix}/"
    return unquote(path[len(root):]) if path.startswith(root) else ""


def matches_object_path(path: str, key: str) -> bool:
    # Legacy instances allow arbitrary public URLs on the configured host.
    return not _object_prefix() or (
        isinstance(key, str) and _LOGICAL_KEY.fullmatch(key) is not None and logical_url_key(path) == key
    )


class _PrefixedClient:
    """Translate only at the SDK boundary, before signing or sending any request.

    Keep the list of supported operations explicit. Forwarding arbitrary SDK
    methods could allow new code to accidentally access the shared bucket root.
    """

    def __init__(self, client, prefix: str):
        self._client = client
        self._prefix = prefix

    def _physical_key(self, key: str) -> str:
        if not isinstance(key, str) or not _LOGICAL_KEY.fullmatch(key):
            raise ValueError("Expected a logical HiSpeed storage key")
        return f"{self._prefix}/{key}"

    def _request(self, request):
        if request.bucket != settings.ALIYUN_OSS_BUCKET:
            raise ValueError("Unexpected OSS bucket")
        # Copy only the SDK request. The payload can be an open upload stream.
        translated = copy(request)
        translated.key = self._physical_key(request.key)
        return translated

    def get_object(self, request, **kwargs):
        return self._client.get_object(self._request(request), **kwargs)

    def head_object(self, request, **kwargs):
        return self._client.head_object(self._request(request), **kwargs)

    def put_object(self, request, **kwargs):
        return self._client.put_object(self._request(request), **kwargs)

    def delete_object(self, request, **kwargs):
        return self._client.delete_object(self._request(request), **kwargs)

    def copy_object(self, request, **kwargs):
        translated = self._request(request)
        if request.source_bucket not in (None, request.bucket):
            raise ValueError("Cross-bucket copies are not supported")
        translated.source_key = self._physical_key(request.source_key)
        return self._client.copy_object(translated, **kwargs)

    def presign(self, request, **kwargs):
        return self._client.presign(self._request(request), **kwargs)


class UploadLengthSigner(SignerV4):
    """Bind a direct PUT ticket to its reserved byte count.

    OSS SDK 1.3.2 does not forward Config.additional_headers to SigningContext.
    Supply this signer through the client's supported signer option instead of
    modifying the SDK or silently issuing an unbounded upload signature.
    """

    def sign(self, signing_ctx):
        if signing_ctx.request.method == "PUT":
            length = signing_ctx.request.headers.get("Content-Length")
            if length is None or not str(length).isdigit() or int(length) <= 0:
                raise ValueError("A direct PUT requires a positive Content-Length")
            signing_ctx.additional_headers = set(signing_ctx.additional_headers or ()) | {"content-length"}
        return super().sign(signing_ctx)

    @staticmethod
    def is_signed_header(header):
        return header.lower() == "content-length" or SignerV4.is_signed_header(header)


def create_oss_client(*, public_endpoint=False, direct_upload=False):
    credentials_provider = oss.credentials.StaticCredentialsProvider(
        access_key_id=settings.ALIYUN_OSS_ACCESS_KEY_ID,
        access_key_secret=settings.ALIYUN_OSS_ACCESS_KEY_SECRET,
    )

    config = oss.config.load_default()

    config.credentials_provider = credentials_provider

    config.region = settings.ALIYUN_OSS_REGION

    if not public_endpoint:
        config.endpoint = settings.ALIYUN_OSS_ENDPOINT

    client = oss.Client(config, **({"signer": UploadLengthSigner()} if direct_upload else {}))
    prefix = _object_prefix()
    if not prefix:
        return client
    domain = (settings.ALIYUN_OSS_DOMAIN or "").strip().rstrip("/")
    if domain and urlsplit(domain).path != f"/{prefix}":
        raise RuntimeError("ALIYUN_OSS_DOMAIN must include the configured HISPEED_OSS_PREFIX")
    return _PrefixedClient(client, prefix)


oss_client = create_oss_client()


@lru_cache(maxsize=1)
def model_input_signer():
    # The worker may use a VPC endpoint for storage. A supplier needs a signature
    # for OSS's public regional hostname, including that hostname in the signature.
    return create_oss_client(public_endpoint=True)


@lru_cache(maxsize=1)
def direct_upload_signer():
    return create_oss_client(public_endpoint=True, direct_upload=True)
