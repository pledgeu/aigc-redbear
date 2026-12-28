"""OpenAI image wire format over the existing HiSpeed task and billing ledger."""
from datetime import datetime
import hashlib
import json
import math
import re

from django.db import transaction
from jsonschema import Draft202012Validator
from ..config.django_config import django_db_connection
from ..model.open_platform_model import OpenGeneration
from ..schema.open_platform_schema import GenerationRequest
from . import open_platform_service as native
from . import open_compat_service as media


def supports_generation(model):
    rules = model.get('file_inputs') or {}
    return (model['modality'] == 'image' and model['task_type'] == 'text_to_image'
            and not rules.get('min_files') and not rules.get('required_groups')
            and not any(role.get('required') for role in rules.get('roles', [])))


def model_summary(model):
    return {'id': model['id'], 'object': 'model', 'owned_by': 'hispeed',
            'created': int(model['published_at'].timestamp()) if model.get('published_at') else 0}


def discovery(items):
    return [model_summary(item) for item in items if supports_generation(item) or supports_edit(item)]


def unsupported(field):
    raise native.OpenError(
        422, 'unsupported_image_parameter',
        f'当前模型不支持请求的 {field} 设置，请检查模型参数或省略该字段',
        details={'param': field},
    )


def size_parameters(body, properties, defaults):
    size = body.size
    sizes = properties.get('size', {}).get('enum', [])
    if 'size' in properties and (not sizes or size in sizes):
        return {'size': size}
    if size == 'auto':
        return {}

    # Some publications expose size as an aspect ratio (Seedream), others
    # expose aspect_ratio and a selectable resolution tier (GPT Image).
    ratio_size = any(re.fullmatch(r'[1-9]\d*:[1-9]\d*', str(item)) for item in sizes)
    if not ratio_size and not ('aspect_ratio' in properties and 'resolution' in properties):
        if 'size' in body.model_fields_set and size != defaults.get('size'):
            unsupported('size')
        return {}

    match = re.fullmatch(r'(\d{3,4})x(\d{3,4})', size)
    if not match:
        unsupported('size')
    width, height = map(int, match.groups())
    if min(width, height) == 0:
        unsupported('size')
    divisor = math.gcd(width, height)
    ratio = f'{width // divisor}:{height // divisor}'
    ratio_field = 'size' if ratio_size else 'aspect_ratio'
    if ratio not in properties[ratio_field].get('enum', []):
        if 'size' not in body.model_fields_set:
            return {}
        unsupported('size')
    tiers = properties.get('resolution', {}).get('enum', [])
    tier = {1024: '1k', 2048: '2k', 4096: '4k'}.get(min(width, height))
    if ratio_size and len(tiers) <= 1:
        # Standard OpenAI canvas sizes select the shape on fixed-resolution models.
        if size in {'1024x1024', '1536x1024', '1024x1536'} or (tiers and str(tiers[0]).lower() == tier):
            return {ratio_field: ratio}
        unsupported('size')
    for resolution in tiers:
        if str(resolution).lower() == tier:
            return {ratio_field: ratio, 'resolution': resolution}
    if 'size' not in body.model_fields_set:
        return {}
    unsupported('size')


def image_options(body, properties, defaults):
    fields = {'quality', 'background', 'moderation', 'style', 'output_format', 'output_compression'}
    options = body.model_dump(include=fields, exclude_unset=True, exclude_none=True)
    # Preserve the existing automatic mode when a publication advertises it
    # and has a different native default (e.g. GPT Image defaults to high).
    for field in ('quality', 'background', 'moderation'):
        if getattr(body, field) == 'auto':
            spec = properties.get(field, {})
            advertised = ('auto' in spec.get('enum', [])
                          or (field in properties and field in defaults and Draft202012Validator(spec).is_valid('auto')))
            if advertised and defaults.get(field) != 'auto':
                options[field] = 'auto'
            else:
                options.pop(field, None)

    if 'output_compression' in options:
        formats = properties.get('output_format', {}).get('enum', [])
        if 'output_format' not in options:
            # The Images API defaults to PNG. Select it explicitly if the
            # native model would otherwise return JPEG and can produce PNG.
            if defaults.get('output_format') == 'png':
                options.pop('output_compression')
            elif 'output_compression' not in properties and 'png' in formats:
                options['output_format'] = 'png'
        if options.get('output_format') == 'png':
            options.pop('output_compression', None)

    if ('output_format' in options and 'output_format' not in properties
            and options['output_format'] == defaults.get('output_format')):
        del options['output_format']
    for field, value in options.items():
        if field not in properties or not Draft202012Validator(properties[field]).is_valid(value):
            unsupported(field)
    return options


def generation_input(body, model, input_files=None):
    if model['modality'] != 'image' or model['task_type'] not in ({'text_to_image', 'image_to_image'} if input_files else {'text_to_image'}):
        raise native.OpenError(422, 'image_model_required', '此入口仅支持文生图；视频、音频及参考图请使用 HiSpeed 原生接口')
    properties = (model.get('input_schema') or {}).get('properties', model.get('parameters', {}))
    defaults = model.get('defaults', {})
    parameters = size_parameters(body, properties, defaults)
    count_field = next((field for field in ('count', 'n') if field in properties), None)
    if count_field:
        if not Draft202012Validator(properties[count_field]).is_valid(body.n):
            unsupported('n')
        parameters[count_field] = body.n
    elif body.n != 1:
        unsupported('n')
    parameters.update(image_options(body, properties, defaults))
    if input_files and 'mode' in properties:
        modes = properties['mode'].get('enum', [])
        mode = next((value for value in ('image-edit', 'image-to-image') if value in modes), None)
        if mode is None:
            unsupported('image')
        parameters['mode'] = mode
    return GenerationRequest(model=body.model, prompt=body.prompt, parameters=parameters,
                             input_files=input_files or [], max_points=body.max_points)


def _task_number(link):
    # Production exposes task_no over bigint PKs; development uses task_id.
    return getattr(link.task,'task_no',None) or link.task.task_id


@django_db_connection
@transaction.atomic
def create(caller,body,idempotency_key, *, input_files=None, request_fingerprint=None):
    media._active_caller(caller)
    # response_format and client user tagging do not change the paid operation.
    excluded = {'response_format', 'user', 'partial_images'}
    if body.style is None:
        # Keep the exact fingerprint used by existing paid tasks.
        excluded.add('style')
    fingerprint=request_fingerprint or hashlib.sha256(json.dumps(body.model_copy(update={'stream': False}).model_dump(exclude=excluded),
        sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
    prior=OpenGeneration.objects.select_for_update().filter(application_id=caller.app_id,
        idempotency_digest=hashlib.sha256(idempotency_key.encode()).hexdigest()).first()
    if prior:
        if prior.snapshot.get('openai_images_request_hash')!=fingerprint:
            raise native.OpenError(409,'idempotency_conflict','同一幂等键已用于其他生成请求')
        return native.get(caller,_task_number(prior))
    parsed=generation_input(body,native.model(caller.user_id,body.model),input_files)
    task=native.create(caller,parsed,idempotency_key)
    link=OpenGeneration.objects.select_for_update().get(application_id=caller.app_id,
        idempotency_digest=hashlib.sha256(idempotency_key.encode()).hexdigest())
    previous=link.snapshot.get('openai_images_request_hash')
    if previous is not None and previous!=fingerprint:
        raise native.OpenError(409,'idempotency_conflict','同一幂等键已用于其他生成请求')
    link.snapshot={**link.snapshot,'openai_images_request_hash':fingerprint}
    link.save(update_fields=['snapshot'])
    return task


@django_db_connection
def get(caller,task_id):
    media._active_caller(caller)
    return native.get(caller,task_id)


def context(task):
    return {'task_id':task['task_id'],'status_url':task['status_url']}


def pending(task):
    return native.OpenError(504,'generation_pending','图片仍在生成，请查询原任务；重试须保留相同 Idempotency-Key',details=context(task))


async def result(caller,task,response_format,server):
    outputs=task['outputs']
    if not outputs or any(output['type']!='image' for output in outputs):
        raise native.OpenError(502,'image_output_unavailable','原任务没有可用的图片输出，请按任务 ID 查询',details=context(task))
    data=[]
    if response_format=='b64_json':
        converted=await media.prediction(caller,task,{'enable_base64_output':True},server)
        values=converted['outputs']
        if any(value.startswith(('https://','http://')) for value in values):
            raise native.OpenError(413,'image_inline_unavailable','图片无法以内联 Base64 返回，请保留幂等键改用 response_format=url 或查询原任务',details=context(task))
        data=[{'b64_json':value} for value in values]
    else:
        for output in outputs:
            token=media.media_ticket(caller,task['task_id'],output['file_id'])
            data.append({'url':f"{server}/api/open/v1/images/results/{task['task_id']}/{output['file_id']}?token={token}"})
    created=task['created_at']
    if isinstance(created,str):created=datetime.fromisoformat(created.replace('Z','+00:00'))
    return {'created':int(created.timestamp()),'data':data,**context(task),
        'quoted_points':task['quoted_points'],'charged_points':task['charged_points'],'billing':task.get('billing')}


def edit_role(model, mask=False):
    roles = (model.get('file_inputs') or {}).get('roles', [])
    names = {'mask', 'supplier_mask'} if mask else {'reference_image', 'supplier_images', 'supplier_image'}
    return next((role for role in roles if role.get('type') == 'image' and role['role'] in names), None)


def supports_edit(model):
    return model['modality'] == 'image' and edit_role(model) is not None


@django_db_connection
def create_edit(caller, body, inputs, mask, idempotency_key):
    from . import openai_image_inputs as assets
    from .open_platform_files import upload, require_app_files
    from .open_local_storage import remove_file
    from ..model.files_model import File
    from starlette.datastructures import UploadFile
    sources = [(item, False) for item in inputs] + ([(mask, True)] if mask is not None else [])
    signatures = []
    for item, is_mask in sources:
        if isinstance(item, UploadFile):
            digest, size = hashlib.sha256(), 0
            while chunk := item.file.read(65536):
                size += len(chunk)
                if size > assets.MAX_IMAGE_BYTES:
                    assets.invalid('mask' if is_mask else 'images', '单张图片不得超过 20 MiB')
                digest.update(chunk)
            item.file.seek(0)
            signature = digest.hexdigest()
        else:
            signature = hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()
        signatures.append({'source': signature, 'mask': is_mask})
    fingerprint = hashlib.sha256(json.dumps({'operation': 'edit', 'images': signatures,
        'options': body.model_copy(update={'stream': False}).model_dump(exclude={'response_format','user','partial_images'})},
        sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()
    created = []
    def cleanup_unused():
        # A failed response after commit can still refer to a paid task.
        # Check the committed link before deleting any newly imported object.
        try:
            link = OpenGeneration.objects.filter(application_id=caller.app_id,
                idempotency_digest=hashlib.sha256(idempotency_key.encode()).hexdigest()).first()
            used = {item['file_id'] for item in (link.snapshot.get('input_files', []) if link and link.task_id else [])}
            for record in created:
                if record.pk not in used:
                    remove_file(record)
                    File.objects.filter(pk=record.pk, user_id=caller.user_id).delete()
        except Exception:
            import logging
            logging.getLogger('hidata.common.openai_images').warning('edit_input_cleanup_pending')
    try:
        media._active_caller(caller)
        prior = OpenGeneration.objects.filter(application_id=caller.app_id,
            idempotency_digest=hashlib.sha256(idempotency_key.encode()).hexdigest()).first()
        if prior:
            if prior.snapshot.get('openai_images_request_hash') != fingerprint:
                raise native.OpenError(409, 'idempotency_conflict', '同一幂等键已用于不同的图片编辑')
            return native.get(caller, _task_number(prior))
        model = native.model(caller.user_id, body.model)
        role, mask_role = edit_role(model), edit_role(model, mask=True)
        if role is None or len(inputs) > role['max_count']:
            unsupported('image')
        if mask is not None and mask_role is None:
            unsupported('mask')
        generation_input(body, model, [{'file_id': 1, 'role': role['role']}])
        file_inputs, total, first_size = [], 0, None
        for item, is_mask in sources:
            field, spec = ('mask', mask_role) if is_mask else ('images', role)
            asset = assets.materialize(item, field)
            total += len(asset.get('raw', b''))
            if total > assets.MAX_REQUEST_BYTES or len(asset.get('raw', b'')) > spec.get('max_bytes', assets.MAX_IMAGE_BYTES):
                assets.invalid(field, '图片超过模型允许的大小')
            if not is_mask and first_size is None:
                first_size = asset.get('size')
            if is_mask and 'raw' in asset:
                if asset['format'] != 'png' or not asset['transparent'] or (first_size and asset['size'] != first_size):
                    assets.invalid('mask', '蒙版须为与第一张图片同尺寸且包含透明像素的 PNG')
            file_id = asset.get('file_id')
            if file_id is not None:
                require_app_files(caller.user_id, caller.app_id, [file_id])
            else:
                # The existing uploader closes idle DB connections during IO.
                # Keep it outside the task's financial transaction.
                result = upload(caller, assets.upload(asset))
                file_id = result['file_id']
                created.append(File.objects.get(pk=file_id, user_id=caller.user_id))
            file_inputs.append({'file_id': file_id, 'role': spec['role']})
        try:
            task = create(caller, body, idempotency_key, input_files=file_inputs, request_fingerprint=fingerprint)
        except native.OpenError as error:
            # Concurrent imports have distinct file IDs but identical byte digests.
            prior = OpenGeneration.objects.filter(application_id=caller.app_id,
                idempotency_digest=hashlib.sha256(idempotency_key.encode()).hexdigest()).first()
            if error.code != 'idempotency_conflict' or not prior or prior.snapshot.get('openai_images_request_hash') != fingerprint:
                raise
            task = native.get(caller, _task_number(prior))
        cleanup_unused()
        return task
    except BaseException:
        cleanup_unused()
        raise
