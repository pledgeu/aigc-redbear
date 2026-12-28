"""Build bounded Tencent image history exclusively from owned durable tasks/files."""

import hashlib
import json
from copy import copy
from datetime import timedelta

from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
    GenerateTask,
    GenerateTaskOutput,
)
from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import (
    ShowcaseStorage,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)

MODEL = "hy-image-3-5-preview"
FINGERPRINT = "_tencent_history_fingerprint"


def _fail(message):
    raise BusinessException(message, status_code=422)


def _owned_file(user_id, file_id):
    if type(file_id) is not int or file_id <= 0:
        _fail("历史图片缺少有效持久文件")
    record = File.objects.filter(
        id=file_id, user_id=user_id, status=1, file_type="image", storage_type="oss"
    ).first()
    if record is None or not ShowcaseStorage.extract_managed_object_key(
        record.storage_path
    ):
        _fail("历史图片已删除、无权访问或尚未持久化")
    return record


def resolve_history(user_id, model, params, current_inputs):
    options = params.get("provider_options") or {}
    if not isinstance(options, dict):
        _fail("provider_options必须是对象")
    if model.code in {"hy-image-3-0", MODEL} and any(
        key in options or key in params for key in ("history", "session")
    ):
        _fail("禁止提交原始history/session；请使用当前用户的parent_task_id")
    parent_id = params.get("parent_task_id")
    if parent_id is None:
        return [], []
    if (
        model.code != MODEL
        or getattr(model.provider, "code", None) != "tencent_tokenhub"
    ):
        _fail("parent_task_id仅支持腾讯Hy-Image-3.5")
    if not isinstance(parent_id, str) or not parent_id.strip() or len(parent_id) > 64:
        _fail("parent_task_id必须是有效业务任务编号")
    seen, turns = set(), []
    cutoff = timezone.now() - timedelta(hours=12)
    while parent_id:
        if parent_id in seen or len(turns) >= 4:
            _fail("腾讯图片最多支持5轮且历史不可循环")
        seen.add(parent_id)
        parent = (
            GenerateTask.objects.select_related("model__provider")
            .filter(task_id=parent_id, user_id=user_id, status="success")
            .first()
        )
        if (
            parent is None
            or parent.model is None
            or parent.model.code != MODEL
            or getattr(parent.model.provider, "code", None) != "tencent_tokenhub"
        ):
            _fail("父任务不存在、不属于当前用户或不是同模型成功任务")
        if parent.created_at < cutoff:
            _fail("腾讯图片多轮历史有效期为12小时")
        inputs = [
            _owned_file(user_id, item.get("id"))
            for item in (parent.input_files or [])
            if not item.get("tencent_history")
        ]
        outputs = list(
            GenerateTaskOutput.objects.filter(
                task_id=parent.id,
                user_id=user_id,
                output_type="image",
                file_id__isnull=False,
            )
            .order_by("sort_order", "id")
            .values_list("file_id", flat=True)
        )
        if not outputs:
            _fail("父任务尚无本方持久图片，不能使用供应商临时结果")
        outputs = [_owned_file(user_id, file_id) for file_id in outputs]
        turns.append(
            {
                "task_id": parent.task_id,
                "prompt": parent.prompt or "",
                "inputs": inputs,
                "outputs": outputs,
            }
        )
        parent_id = (parent.params or {}).get("parent_task_id")
        if parent_id is not None and (not isinstance(parent_id, str) or not parent_id):
            _fail("父任务历史关系无效")
    turns.reverse()
    files = [record for turn in turns for record in [*turn["inputs"], *turn["outputs"]]]
    if len(files) + len(current_inputs) > 20:
        _fail("当前参考图与多轮历史合计不能超过20张")
    return turns, files


def history_fingerprint(turns):
    frozen = [
        {
            "task_id": turn["task_id"],
            "prompt": turn["prompt"],
            "inputs": [(f.id, f.storage_path) for f in turn["inputs"]],
            "outputs": [(f.id, f.storage_path) for f in turn["outputs"]],
        }
        for turn in turns
    ]
    return hashlib.sha256(
        json.dumps(frozen, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def prepare_history_quote(user_id, model, params, input_files):
    params.pop(FINGERPRINT, None)
    turns, files = resolve_history(user_id, model, params, input_files)
    if not turns:
        return
    params[FINGERPRINT] = history_fingerprint(turns)
    input_files.extend(
        {
            "id": record.id,
            "role": "reference_image",
            "file_type": "image",
            "tencent_history": True,
        }
        for record in files
    )


def build_history_payload(task, build_payload):
    params = getattr(task, "params", None) or {}
    options = params.get("provider_options") or {}
    if "parent_task_id" not in params and not any(
        key in params or key in options for key in ("history", "session")
    ):
        return build_payload(task)
    original_inputs = [
        item for item in (task.input_files or []) if not item.get("tencent_history")
    ]
    turns, files = resolve_history(
        task.user_id, task.model, task.params or {}, original_inputs
    )
    if not turns:
        return build_payload(task)
    if (task.params or {}).get(FINGERPRINT) != history_fingerprint(turns):
        _fail("历史素材已变化，请重新报价并创建任务")
    frozen_ids = [
        item.get("id") for item in task.input_files if item.get("tencent_history")
    ]
    if frozen_ids != [record.id for record in files]:
        _fail("历史图片与报价不一致")
    fresh = copy(task)
    fresh.input_files = original_inputs
    payload = build_payload(fresh)
    history = []
    for turn in turns:
        user_content = [{"type": "text", "text": turn["prompt"]}]
        user_content.extend(
            {
                "type": "image_url",
                "image_url": {
                    "url": ShowcaseStorage.build_access_url(record.storage_path)
                },
            }
            for record in turn["inputs"]
        )
        history.append({"role": "user", "content": user_content})
        history.append(
            {
                "role": "assistant",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": ShowcaseStorage.build_access_url(record.storage_path)
                        },
                    }
                    for record in turn["outputs"]
                ],
            }
        )
    payload["provider_options"] = {
        **(payload.get("provider_options") or {}),
        "history": history,
    }
    return payload
