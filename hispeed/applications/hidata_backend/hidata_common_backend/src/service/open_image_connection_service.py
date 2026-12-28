import os
from uuid import UUID

from pydantic import ValidationError

from applications.hidata_backend.hidata_common_backend.src.config.aiend_client import AiendClientError, aiend_client
from applications.hidata_backend.hidata_common_backend.src.model.open_image_connection_model import OpenImageConnection
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.hidata_common_backend.src.utils.open_image_context import published_image_request as published_image_request
from applications.hidata_backend.shared.providers.open_image_protocol import (
    PROTOCOL, ImageConnectionSnapshot, credential_cipher, image_parameters,
)

def create_connection(*, label, base_url, upstream_model, secret_ref=None, api_key=None):
    label = label.strip()
    if not label or len(label) > 120 or bool(api_key) == bool(secret_ref):
        raise BusinessException("请填写连接名称，并指定一种凭据", 422)
    encrypted = None
    if api_key:
        if hasattr(api_key, "get_secret_value"):
            api_key = api_key.get_secret_value()
        if not api_key.strip() or len(api_key) > 4096 or not api_key.isascii() or not api_key.isprintable():
            raise BusinessException("上游密钥格式无效", 422)
        try:
            cipher = credential_cipher(os.environ.get("HIDATA_OPEN_IMAGE_MASTER_KEY", ""))
        except ValueError as exc:
            raise BusinessException(str(exc), 503) from None
        encrypted = cipher.encrypt(api_key.strip().encode()).decode()
    try:
        conf = ImageConnectionSnapshot(base_url=base_url, upstream_model=upstream_model,
                                       secret_ref=secret_ref or None, encrypted_key=encrypted)
    except ValidationError:
        raise BusinessException("连接地址、上游模型编号或凭据引用不正确", 422) from None
    return OpenImageConnection.objects.create(label=label, base_url=conf.base_url,
        upstream_model=conf.upstream_model, protocol=PROTOCOL,
        secret_ref=conf.secret_ref or "", encrypted_key=encrypted or "")


def list_connections():
    return OpenImageConnection.objects.order_by("-created_at")


def get_connection(connection_id):
    try:
        uid = UUID(str(connection_id))
    except (TypeError, ValueError):
        raise BusinessException("连接不存在", 404) from None
    connection = OpenImageConnection.objects.filter(pk=uid).first()
    if connection is None:
        raise BusinessException("连接不存在", 404)
    return connection


def disable_connection(connection_id):
    connection = get_connection(connection_id)
    OpenImageConnection.objects.filter(pk=connection.id).update(enabled=False)
    connection.enabled = False
    return connection


def connection_view(connection):
    return {"id": str(connection.id), "label": connection.label, "protocol": connection.protocol,
            "base_url": connection.base_url, "upstream_model": connection.upstream_model,
            "credential_type": "secret_ref" if connection.secret_ref else "encrypted_key",
            "enabled": connection.enabled, "created_at": connection.created_at}


def connection_snapshot(connection):
    """Internal AIEND transport only; never return this dictionary via a client API."""
    return {"base_url": connection.base_url, "upstream_model": connection.upstream_model,
            "secret_ref": connection.secret_ref or None, "encrypted_key": connection.encrypted_key or None}


def probe_connection(connection):
    if not connection.enabled:
        raise BusinessException("连接已停用", 409)
    try:
        return aiend_client.open_image("probe", {"connection": connection_snapshot(connection)})
    except AiendClientError:
        raise BusinessException("连接测试未通过，请核对模型、地址和凭据", 422) from None


def generate_open_image(task, connection_id):
    """Use the immutable connection bound to the task even after administrative disable."""
    try:
        conn = get_connection(connection_id)
        if task.task_type != "text_to_image" or task.input_files:
            raise ValueError("此连接仅支持文生图")
        params = image_parameters(task.params or {})
    except (ValueError, BusinessException):
        raise AiendClientError("图片连接或请求参数无效", "OPEN_IMAGE_CONFIGURATION", 422,
                               submission_rejected=True) from None
    return aiend_client.open_image("generate", {"connection": connection_snapshot(conn),
                                  "prompt": task.prompt, **params})
