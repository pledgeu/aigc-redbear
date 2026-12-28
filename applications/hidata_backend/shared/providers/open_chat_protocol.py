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
