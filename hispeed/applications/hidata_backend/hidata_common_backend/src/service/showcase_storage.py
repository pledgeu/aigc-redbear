"""Private immutable gallery storage. Never download arbitrary client URLs."""

import re
from datetime import timedelta
from urllib.parse import urlsplit
from uuid import uuid4

import alibabacloud_oss_v2 as oss

from applications.hidata_backend.hidata_common_backend.src.config.oss_client import (
    logical_url_key,
    oss_client,
)
from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.utils.oss_util import OssUtil


def extract_client_file_id(value):
    match = re.fullmatch(
        r"/api/(?:upload/content|files)/(\d+)(?:/content)?(?:\?thumbnail=true)?",
        str(value or ""),
    )
    return int(match[1]) if match else None


class ShowcaseStorage(OssUtil):
    TENANT_OBJECT_KEY_PATTERN = OssUtil.OBJECT_KEY_PATTERN
    SHOWCASE_OBJECT_KEY_PATTERN = re.compile(
        r"hidata_ai/showcase/snapshots/[1-9]\d*/(?:images|videos|audios|documents|others)/[a-f0-9]{32}\.[a-z0-9]+"
    )

    @staticmethod
    def extract_managed_object_key(value):
        value = str(value or "")
        parsed = urlsplit(value)
        if parsed.scheme:
            domain = urlsplit(OssUtil._get_domain())
            if parsed.scheme != "https" or parsed.netloc != domain.netloc:
                return None
            value = logical_url_key(parsed.path)
        if ShowcaseStorage.TENANT_OBJECT_KEY_PATTERN.fullmatch(
            value
        ) or ShowcaseStorage.SHOWCASE_OBJECT_KEY_PATTERN.fullmatch(value):
            return value
        return None

    @staticmethod
    def prepare_showcase_upload(snapshot_id, file_type, suffix):
        if type(snapshot_id) is not int or snapshot_id <= 0:
            raise ValueError("Invalid snapshot")
        name = f"{uuid4().hex}{OssUtil._normalize_suffix(suffix)}"
        return {
            "file_name": name,
            "key": f"hidata_ai/showcase/snapshots/{snapshot_id}/{OssUtil._get_directory(file_type)}/{name}",
        }

    @staticmethod
    def copy_object(source_key, destination_key, content_type=None):
        if not all(
            ShowcaseStorage.extract_managed_object_key(key) == key
            for key in (source_key, destination_key)
        ):
            raise ValueError("Unmanaged copy path")
        return oss_client.copy_object(
            oss.models.CopyObjectRequest(
                bucket=settings.ALIYUN_OSS_BUCKET,
                key=destination_key,
                source_bucket=settings.ALIYUN_OSS_BUCKET,
                source_key=source_key,
                acl="private",
                content_type=content_type,
                forbid_overwrite=True,
            )
        )

    @staticmethod
    def build_access_url(storage_path, *, public_endpoint=False, expires=None):
        key = ShowcaseStorage.extract_managed_object_key(storage_path)
        if not key:
            raise ValueError("Unmanaged gallery path")
        signer = oss_client
        if public_endpoint:
            from ..config.oss_client import model_input_signer
            signer = model_input_signer()
        result = signer.presign(
            oss.models.GetObjectRequest(bucket=settings.ALIYUN_OSS_BUCKET, key=key),
            expires=expires or timedelta(minutes=10),
        )
        if not result.url:
            raise RuntimeError("Missing signed resource URL")
        return result.url

    @staticmethod
    def delete_object(key):
        if ShowcaseStorage.extract_managed_object_key(key) != key:
            raise ValueError("Unmanaged cleanup path")
        return oss_client.delete_object(
            oss.models.DeleteObjectRequest(bucket=settings.ALIYUN_OSS_BUCKET, key=key)
        )
