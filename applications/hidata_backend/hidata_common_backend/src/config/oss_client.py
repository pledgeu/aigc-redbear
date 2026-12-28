from functools import cached_property, lru_cache
import re

import alibabacloud_oss_v2 as oss
from alibabacloud_oss_v2.signer import SignerV4

from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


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
    if not all(str(value or "").strip() for value in (
        settings.ALIYUN_OSS_ACCESS_KEY_ID,
        settings.ALIYUN_OSS_ACCESS_KEY_SECRET,
        settings.ALIYUN_OSS_REGION,
        settings.ALIYUN_OSS_BUCKET,
    )):
        raise BusinessException("文件存储服务暂未配置", status_code=503)
    credentials_provider = oss.credentials.StaticCredentialsProvider(
        access_key_id=settings.ALIYUN_OSS_ACCESS_KEY_ID,
        access_key_secret=settings.ALIYUN_OSS_ACCESS_KEY_SECRET,
    )

    config = oss.config.load_default()

    config.credentials_provider = credentials_provider

    config.region = settings.ALIYUN_OSS_REGION

    endpoint = (settings.ALIYUN_OSS_PUBLIC_ENDPOINT or "").strip()
    server_endpoint = (settings.ALIYUN_OSS_ENDPOINT or "").strip()
    # Cross-region workers may use the same custom hostname as browsers.
    # Regional and VPC endpoints still use the SDK's bucket-prefixed host.
    shared_cname = endpoint and endpoint.lower().rstrip("/") == server_endpoint.lower().rstrip("/")
    if public_endpoint or shared_cname:
        if endpoint:
            # A CNAME is the complete browser origin. A path, credentials, or
            # user-supplied query would alter the canonical signed request.
            if not re.fullmatch(
                r"https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}/?",
                endpoint, re.ASCII | re.IGNORECASE,
            ) or "-internal.aliyuncs.com" in endpoint.lower():
                raise BusinessException("文件存储公网域名配置无效", status_code=503)
            config.endpoint = endpoint.rstrip("/").lower()
            config.use_cname = True
    else:
        config.endpoint = server_endpoint

    return oss.Client(config, **({"signer": UploadLengthSigner()} if direct_upload else {}))


class _LazyOssClient:
    """Login and workspace access do not require object storage."""

    @cached_property
    def _client(self):
        return create_oss_client()

    def __getattr__(self, name):
        return getattr(self._client, name)

    def presign(self, request, **options):
        # A signed URL leaves this process. Never sign it for the VPC host.
        return model_input_signer().presign(request, **options)


oss_client = _LazyOssClient()


@lru_cache(maxsize=1)
def model_input_signer():
    # The worker may use a VPC endpoint for storage. A supplier needs a signature
    # for OSS's public regional hostname, including that hostname in the signature.
    return create_oss_client(public_endpoint=True)


@lru_cache(maxsize=1)
def direct_upload_signer():
    return create_oss_client(public_endpoint=True, direct_upload=True)
