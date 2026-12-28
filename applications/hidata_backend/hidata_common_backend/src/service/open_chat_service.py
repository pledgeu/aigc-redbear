"""Chat completions over existing publication, task, wallet and settlement contracts."""
import json
import hashlib
from django.db import transaction
from ..model.open_platform_model import OpenGeneration

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, model_validator

from ..config.django_config import django_db_connection
from ..schema.open_platform_schema import PublicId, GenerationRequest
from . import open_platform_service as native, open_compat_service as media
from . import open_chat_events


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra='allow')
    model: PublicId
    messages: list[dict] = Field(min_length=1, max_length=128)
    stream: StrictBool = False
    stream_options: dict | None = None
    n: StrictInt = Field(default=1, ge=1, le=1)
    max_points: StrictInt | None = Field(default=None, ge=0, le=2**63-1)
    max_tokens: StrictInt | None = Field(default=None, ge=1, le=8192)
    max_completion_tokens: StrictInt | None = Field(default=None, ge=1, le=8192)
    user: str | None = Field(default=None, max_length=256)

    @model_validator(mode='after')
    def validate_messages(self):
        if len(json.dumps(self.model_dump(), ensure_ascii=False, allow_nan=False).encode()) > 65536:
            raise ValueError('Chat request exceeds 64 KiB')
        if self.max_tokens is not None and self.max_completion_tokens is not None:
            raise ValueError('Use one token limit')
        if self.stream_options and (not self.stream or set(self.stream_options) - {'include_usage'}
                                    or type(self.stream_options.get('include_usage', False)) is not bool):
            raise ValueError('Invalid stream options')
        for message in self.messages:
            if message.get('role') not in {'system', 'developer', 'user', 'assistant', 'tool'}:
                raise ValueError('Invalid message role')
            if set(message) - {'role', 'content', 'name', 'tool_calls', 'tool_call_id', 'reasoning_content'}:
                raise ValueError('Unsupported message field')
            content = message.get('content')
            if isinstance(content, list):
                if not 1 <= len(content) <= 32 or any(not isinstance(part, dict) or set(part) != {'type', 'text'}
                        or part['type'] != 'text' or not isinstance(part['text'], str) for part in content):
                    raise ValueError('This chat endpoint accepts text content parts')
                content = message['content'] = ''.join(part['text'] for part in content)
            if content is not None and not isinstance(content, str):
                raise ValueError('This chat endpoint currently accepts text message content')
            if content is None and not (message.get('role') == 'assistant' and message.get('tool_calls')):
                raise ValueError('Message content is required')
            if message.get('role') == 'tool' and not isinstance(message.get('tool_call_id'), str):
                raise ValueError('Tool result must identify its call')
        return self


def supported(model):
    return (model.get('supplier') or {}).get('category') == 'chat'


@django_db_connection
@transaction.atomic
def create(caller, body, identity):
    media._active_caller(caller)
    prior = OpenGeneration.objects.filter(application_id=caller.app_id,
        idempotency_digest=hashlib.sha256(identity.encode()).hexdigest()).exists()
    if not prior and not supported(native.model(caller.user_id, body.model)):
        raise native.OpenError(422, 'chat_model_required', '请选择已发布的聊天模型', details={'param': 'model'})
    params = body.model_dump(exclude={'model', 'stream_options', 'n', 'max_points', 'user',
                                     'max_completion_tokens'}, exclude_none=True)
    params['stream'] = True
    if body.max_completion_tokens is not None:
        params['max_tokens'] = body.max_completion_tokens
    prompt = next((message['content'] for message in reversed(body.messages)
                   if message['role'] == 'user' and message.get('content')), 'Chat completion')
    return native.create(caller, GenerationRequest(model=body.model, prompt=prompt[:20000],
                         parameters=params, max_points=body.max_points), identity)


@django_db_connection
def get(caller, task_id):
    media._active_caller(caller)
    value = native.get(caller, task_id)
    from .open_chat_task_contract import NUMBER_FIELD
    link = OpenGeneration.objects.filter(application_id=caller.app_id, **{'task__' + NUMBER_FIELD: task_id}).first()
    if link and link.snapshot.get('chat_error'):
        value['chat_error'] = link.snapshot['chat_error']
    return value


def completion(task):
    try:
        result = json.loads(task['text_outputs'][0]['content'])
        if not isinstance(result.get('choices'), list) or result.get('object') != 'chat.completion':
            raise ValueError()
    except (KeyError, IndexError, TypeError, ValueError):
        raise native.OpenError(502, 'chat_output_unavailable', '聊天结果尚不可读取，请查询原任务') from None
    return {**result, 'model': task['model']}


def events(task_id, offset):
    return open_chat_events.read(task_id, offset)
