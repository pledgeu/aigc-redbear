"""Chat completions over existing publication, task, wallet and settlement contracts."""
import json
from django.db import transaction
from ..model.open_platform_model import OpenGeneration

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, ValidationError, model_validator

from ..config.django_config import django_db_connection
from ..schema.open_platform_schema import PublicId, GenerationRequest
from ..utils.redis_util import RedisError, RedisUtilError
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
            if message.get('role') not in ('system', 'developer', 'user', 'assistant', 'tool'):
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
    return (model.get('protocols') or {}).get('openai_chat', {}).get('available') is True


@django_db_connection
@transaction.atomic
def create(caller, body, identity):
    media._active_caller(caller)
    params = body.model_dump(exclude={'model', 'stream_options', 'n', 'max_points', 'user',
                                     'max_completion_tokens'}, exclude_none=True)
    params['stream'] = True
    if body.max_completion_tokens is not None:
        params['max_tokens'] = body.max_completion_tokens
    prompt = next((message['content'] for message in reversed(body.messages)
                   if message['role'] == 'user' and message.get('content')), 'Chat completion')
    try:
        request = GenerationRequest(model=body.model, prompt=prompt[:20000],
                                    parameters=params, max_points=body.max_points)
    except ValidationError:
        raise native.OpenError(422, 'invalid_request', '请检查消息内容与聊天参数') from None
    return native.create(caller, request, identity, require_chat=True)


@django_db_connection
def get(caller, task_id):
    caller = native.access.bind(caller, media._active_caller(caller))
    value = native.get(caller, task_id)
    if value['status'] != 'failed' and not value.get('reconciliation_required'):
        return value
    from .open_task_contract import NUMBER_FIELD
    link = OpenGeneration.objects.filter(application_id=caller.app_id, **{'task__' + NUMBER_FIELD: task_id}).first()
    if link and link.snapshot.get('chat_error'):
        value['chat_error'] = link.snapshot['chat_error']
    return value


def completion(task):
    """Validate the task-bound receipt before any synchronous or streaming replay."""
    try:
        result = json.loads(task['text_outputs'][0]['content'])
        if (not isinstance(result, dict) or result.get('object') != 'chat.completion'
                or result.get('id') != 'chatcmpl-' + task['task_id']
                or not isinstance(result.get('choices'), list) or len(result['choices']) != 1):
            raise ValueError('Mismatched chat receipt')
        choice = result['choices'][0]
        if (not isinstance(choice, dict) or choice.get('index', 0) != 0
                or not isinstance(choice.get('finish_reason'), str) or not choice['finish_reason']
                or not isinstance(choice.get('message'), dict) or choice['message'].get('role') != 'assistant'):
            raise ValueError('Incomplete chat receipt')
    except (KeyError, IndexError, TypeError, ValueError):
        raise native.OpenError(502, 'chat_output_unavailable', '聊天结果尚不可读取，请查询原任务') from None
    return {**result, 'model': task['model']}


def events(task_id, offset):
    return open_chat_events.read(task_id, offset)


@django_db_connection
def authorize_page(caller, task_id):
    """Recheck a completed stream between pages without loading its full text again."""
    from .open_generation_reads import scoped
    from .open_task_contract import NUMBER_LOOKUP
    caller = native.access.bind(caller, media._active_caller(caller))
    if not scoped(caller).filter(**{NUMBER_LOOKUP: task_id}).exists():
        raise native.missing()


def stream_page(caller, task_id, offset, settled):
    """Use one worker slot per page, without holding a transaction across Redis."""
    # Read the committed state before LRANGE so the last page cannot predate settlement.
    current = None if settled else get(caller, task_id)
    if current is not None and current['status'] != 'succeeded':
        return current, events(task_id, offset)

    try:
        batch = events(task_id, offset)
    except (OSError, RedisError, RedisUtilError):
        if offset:
            raise  # Never replace a partially delivered answer with the full receipt.
        batch = []
    # During a slow read, access may have changed even on a cache hit or expiry.
    # Recheck before exposing either the cached page or the durable result.
    authorize_page(caller, task_id)
    return current, batch
