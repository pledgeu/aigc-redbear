"""Persisted supplier configuration and its durable async task execution seam."""
import os
from uuid import UUID

from cryptography.fernet import Fernet
from pydantic import ValidationError

from ..config.aiend_client import AiendClientError, aiend_client
from ..model.open_media_connection_model import OpenMediaConnection
from ..schema.open_platform_schema import PARAMETERS_BY_TASK, resolve_parameters
from ..utils.exception import BusinessException
from .provider_job_lifecycle import advance_provider_job
from .open_publication_contract import RESERVED_PARAMETERS, validate_input_schema
from applications.hidata_backend.shared.providers.open_media_protocol import MediaConnectionSnapshot, PROVIDER, TERMINAL_FAILURE_CODE


def snapshot(connection):
    return {field: (getattr(connection, field) or None) if field in {"secret_ref", "encrypted_key"} else getattr(connection, field)
            for field in MediaConnectionSnapshot.model_fields
            if field != "catalog" or connection.protocol == "token6688_runtime_v1"}


def view(connection):
    fields = ("id", "label", "protocol", "task_type", "base_url", "upstream_model", "prompt_field",
              "image_field", "parameter_map", "lane_id", "enabled", "created_at")
    return {**{field: getattr(connection, field) for field in fields},
            "credential_type": "secret_ref" if connection.secret_ref else "encrypted_key"}


def get(connection_id):
    try:
        row = OpenMediaConnection.objects.filter(pk=UUID(str(connection_id))).first()
    except (ValueError, TypeError):
        row = None
    if row is None:
        raise BusinessException("音视频连接不存在", 404)
    return row


def create(*, label, api_key=None, **config):
    label = label.strip()
    if not label or bool(api_key) == bool(config.get("secret_ref")):
        raise BusinessException("请指定连接名称及一种凭据", 422)
    if api_key:
        if not api_key.isascii() or not api_key.isprintable() or not api_key.strip():
            raise BusinessException("音视频密钥格式无效", 422)
        try:
            cipher = Fernet(os.environ.get("HIDATA_OPEN_MEDIA_MASTER_KEY", "").encode("ascii"))
        except (ValueError, UnicodeError):
            raise BusinessException("未配置音视频连接加密主密钥", 503) from None
        config["encrypted_key"] = cipher.encrypt(api_key.strip().encode()).decode()
    try:
        parsed = MediaConnectionSnapshot(**config)
        if parsed.parameter_map.keys() & RESERVED_PARAMETERS:
            raise ValueError()
        if parsed.protocol == "token6688_v1" and parsed.parameter_map.keys() - PARAMETERS_BY_TASK[parsed.task_type].keys():
            raise ValueError()
    except (ValueError, ValidationError):
        raise BusinessException("音视频协议、任务类型、地址或字段映射配置无效", 422) from None
    fields = parsed.model_dump(exclude={"encrypted_key", "secret_ref"})
    return OpenMediaConnection.objects.create(label=label, **fields, secret_ref=parsed.secret_ref or "",
        encrypted_key=parsed.encrypted_key.get_secret_value() if parsed.encrypted_key else "")


def probe(connection):
    if not connection.enabled:
        raise BusinessException("音视频连接已停用", 409)
    try:
        return aiend_client.open_media("probe", {"connection": snapshot(connection)})
    except AiendClientError:
        raise BusinessException("音视频连接检查未通过，请检查地址、凭据、模型和任务类型", 422) from None


def validate_publication(connection, task_type, parameters, defaults, input_schema=None):
    if not connection.enabled or task_type != connection.task_type:
        raise BusinessException("发布任务类型与音视频连接不符或连接已停用", 422)
    try:
        MediaConnectionSnapshot(**snapshot(connection))
        schema = validate_input_schema(input_schema or {}, parameters, defaults, task_type,
                                       parameter_map=connection.parameter_map)
        properties = schema.get("properties", parameters)
        if properties.keys() - connection.parameter_map.keys():
            raise ValueError()
        values = {**{name: spec["default"] for name, spec in properties.items() if isinstance(spec, dict) and "default" in spec}, **defaults}
        # A required parameter is expressed as a default so an unconfigured voice
        # is never discovered after the customer's points have already been frozen.
        if "speaker" in parameters and not str(values.get("speaker") or "").strip():
            raise ValueError()
    except (ValueError, ValidationError):
        raise BusinessException("公开参数须有对应的供应商字段映射，音色须设默认值", 422) from None


def validate_upstream_contract(connection, parameters, defaults, result, input_schema=None):
    if input_schema:
        parameters = input_schema["properties"]
    contract = result.get("input_contract")
    if not isinstance(contract, dict):
        return  # Some compatible services expose only an ID/type catalogue.
    properties = contract.get("properties", {})
    mapped: dict[str, str | list[str] | None] = {connection.prompt_field: "string"}
    try:
        values = ({**{name: spec["default"] for name, spec in parameters.items() if isinstance(spec, dict) and "default" in spec}, **defaults}
                  if input_schema else resolve_parameters(parameters, defaults, {}))
    except ValueError:
        raise BusinessException("公开参数默认值无效", 422) from None
    for name, rule in parameters.items():
        if not isinstance(rule, dict):
            raise BusinessException("映射到供应商的参数须声明类型", 422)
        mapped[connection.parameter_map[name]] = rule.get("type")
    if connection.task_type == "image_to_video":
        mapped[connection.image_field] = "string"
    for field, kind in mapped.items():
        spec = properties.get(field)
        declared = spec.get("type") if isinstance(spec, dict) else False
        kinds = tuple(kind) if isinstance(kind, list) else (kind,)
        declared_types = declared if isinstance(declared, list) else [declared]
        compatible = declared is None or all(
            candidate in declared_types or candidate == "integer" and "number" in declared_types
            for candidate in kinds
        )
        if not isinstance(spec, dict) or not compatible:
            raise BusinessException("字段映射或参数类型与上游模型定义不符", 422)
    for name, rule in parameters.items():
        spec = properties[connection.parameter_map[name]]
        if isinstance(spec.get("enum"), list) and (not rule.get("enum") or any(value not in spec["enum"] for value in rule["enum"])):
            raise BusinessException("公开参数枚举须收窄到上游允许的选项", 422)
        for bound in ("minimum", "maximum"):
            if bound not in spec:
                continue
            boundary = spec[bound]
            if type(boundary) not in {int, float}:
                raise BusinessException("上游参数边界定义无效", 422)
            choices = rule.get("enum")
            candidates = choices if choices else [rule.get(bound)]
            if any(type(value) not in {int, float} or (value < boundary if bound == "minimum" else value > boundary) for value in candidates):
                raise BusinessException("公开数值范围须收窄到上游允许的范围", 422)
    for field in contract.get("required", []):
        source = next((name for name, target in connection.parameter_map.items() if target == field), None)
        required_sources = set((input_schema or {}).get("required", []))
        if field not in {connection.prompt_field, connection.image_field if connection.task_type == "image_to_video" else ""} and source not in values and source not in required_sources:
            raise BusinessException("上游必填参数须设默认值或在公开 Schema 中声明 required", 422)
    for name, value in values.items():
        spec = properties.get(connection.parameter_map[name], {})
        if isinstance(spec.get("enum"), list) and value not in spec["enum"]:
            raise BusinessException("默认参数不在上游允许的枚举中", 422)


def advance(task, connection_id, *, saved, persist):
    connection = get(connection_id)  # Immutable config remains readable after disable.
    if connection.task_type != task.task_type:
        raise AiendClientError("音视频执行任务与连接不符", "OPEN_MEDIA_CONFIGURATION", 422, submission_rejected=True)
    if connection.protocol == "token6688_runtime_v1":
        from .open_runtime_service import advance as runtime_advance
        return runtime_advance(task, connection, saved=saved, persist=persist)

    def call(job):
        payload = {}
        if job["action"] == "submit":
            payload[connection.prompt_field] = task.prompt
            payload.update({target: task.params[key] for key, target in connection.parameter_map.items() if key in task.params})
            if task.task_type == "image_to_video":
                from .showcase_storage import ShowcaseStorage
                frames = [item for item in task.input_files if item.get("role") == "first_frame"]
                if len(frames) != 1:
                    raise AiendClientError("首帧素材缺失", "OPEN_MEDIA_INPUT", 422, submission_rejected=True)
                key = frames[0].get("private_open_object_key") or ""
                if not key.startswith(f"hidata_ai/users/{task.user_id}/"):
                    raise AiendClientError("首帧素材无权访问", "OPEN_MEDIA_INPUT", 422, submission_rejected=True)
                payload[connection.image_field] = ShowcaseStorage.build_access_url(key, public_endpoint=True)
        return aiend_client.open_media("job", {"connection": snapshot(connection), "action": job["action"],
            "provider_task_id": job["provider_task_id"], "client_request_id": task.task_id, "payload": payload})

    return advance_provider_job(family="audio" if task.task_type == "text_to_audio" else "video",
        model=PROVIDER + "/" + task.model.code, payload={}, saved=saved, call=call, persist=persist,
        terminal_failure_code=TERMINAL_FAILURE_CODE)
