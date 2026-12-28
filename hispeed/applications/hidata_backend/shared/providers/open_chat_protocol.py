"""OpenAI chat parameters carried only by published runtime chat connections."""
from copy import deepcopy

CHAT_FIELDS = {
    'messages': {'type': 'array', 'minItems': 1, 'maxItems': 128, 'items': {'type': 'object'}},
    'tools': {'type': 'array', 'maxItems': 64, 'items': {'type': 'object'}},
    'tool_choice': {'oneOf': [{'type': 'string'}, {'type': 'object'}]},
    'parallel_tool_calls': {'type': 'boolean'},
    'top_p': {'type': 'number', 'minimum': 0, 'maximum': 1},
    'stop': {'oneOf': [{'type': 'string', 'maxLength': 2000},
                     {'type': 'array', 'maxItems': 4, 'items': {'type': 'string', 'maxLength': 2000}}]},
    'response_format': {'type': 'object'},
    'frequency_penalty': {'type': 'number', 'minimum': -2, 'maximum': 2},
    'presence_penalty': {'type': 'number', 'minimum': -2, 'maximum': 2},
    'seed': {'type': 'integer'},
    'stream': {'type': 'boolean'},
}


def enabled(connection):
    return bool(connection and connection.protocol == 'token6688_runtime_v1'
                and connection.catalog.get('category') == 'chat')


def schema(original):
    value = deepcopy(original)
    value.setdefault('properties', {}).update(deepcopy(CHAT_FIELDS))
    return value


def public_usage(usage):
    """Only documented, nonnegative token counters belong in customer responses."""
    def counters(data, names):
        return {key: data[key] for key in names if type(data.get(key)) is int and data[key] >= 0}

    result = counters(usage, ('prompt_tokens', 'completion_tokens', 'total_tokens'))
    for key, names in (
        ('prompt_tokens_details', ('cached_tokens', 'audio_tokens')),
        ('completion_tokens_details', ('reasoning_tokens', 'audio_tokens', 'accepted_prediction_tokens',
                                        'rejected_prediction_tokens')),
    ):
        if isinstance(usage.get(key), dict):
            result[key] = counters(usage[key], names)
    return result


def public_choices(choices):
    """Restrict provider extensions at the field boundary, including nested tool calls."""
    if not isinstance(choices, list) or len(choices) > 1:
        raise ValueError('Only one completion choice is supported')
    result = []
    for choice in choices:
        if not isinstance(choice, dict) or choice.get('index', 0) != 0:
            raise ValueError('Invalid completion index')
        raw = choice.get('delta') or {}
        reason = choice.get('finish_reason')
        if not isinstance(raw, dict) or (reason is not None and not isinstance(reason, str)):
            raise ValueError('Invalid completion delta')
        delta = {key: raw[key] for key in ('role', 'content', 'reasoning_content', 'refusal') if key in raw}
        if any(value is not None and not isinstance(value, str) for value in delta.values()):
            raise ValueError('Invalid completion text')
        if raw.get('tool_calls'):
            delta['tool_calls'] = []
            for part in raw['tool_calls']:
                if not isinstance(part, dict) or type(part.get('index')) is not int or not 0 <= part['index'] < 64:
                    raise ValueError('Invalid tool call index')
                item = {key: part[key] for key in ('index', 'id', 'type') if key in part}
                fn = part.get('function') or {}
                if not isinstance(fn, dict):
                    raise ValueError('Invalid tool call')
                item['function'] = {key: fn[key] for key in ('name', 'arguments') if key in fn}
                values = [item.get('id'), item.get('type'), *item['function'].values()]
                if any(value is not None and not isinstance(value, str) for value in values):
                    raise ValueError('Invalid tool call fragment')
                delta['tool_calls'].append(item)
        result.append({'index': 0, 'delta': delta, 'finish_reason': reason})
    return result
