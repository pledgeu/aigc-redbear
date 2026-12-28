import json
from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment, make_app, auth
from applications.hidata_backend.hidata_common_backend.tests.test_open_media_connections import chain, tick
from applications.hidata_backend.hidata_common_backend.src.service import generation_service as generation
from applications.hidata_backend.hidata_common_backend.src.service.open_publication_contract import (
    validate_input_schema, resolve_publication_parameters, provider_pricing_config,
)
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenModelPublication
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction


def test_nested_schema_required_arrays_and_conditional_validation():
    schema = {'type': 'object', 'properties': {
        'references': {'type': 'array', 'maxItems': 2, 'items': {'type': 'object', 'required': ['weight'],
            'properties': {'weight': {'type': 'number', 'minimum': 0, 'maximum': 1}}, 'additionalProperties': False}},
        'quality': {'type': 'string', 'enum': ['fast', 'high'], 'default': 'fast'}},
        'required': ['references']}
    published = validate_input_schema(schema, {}, {}, 'text_to_video', parameter_map={'references': 'references', 'quality': 'quality'})
    row = SimpleNamespace(input_schema=published, defaults={})
    assert resolve_publication_parameters(row, {'references': [{'weight': .5}]})['quality'] == 'fast'
    for invalid in ({}, {'references': [{'weight': 2}]}, {'references': [], 'endpoint': 'internal'},
                    {'references': [{'weight': .5, 'extra': True}]}):
        with pytest.raises(ValueError, match='input_schema'):
            resolve_publication_parameters(row, invalid)
    with pytest.raises(ValueError):
        validate_input_schema({'type': 'object', 'properties': {'endpoint': {'type': 'string'}}}, {}, {}, 'text_to_audio')
    with pytest.raises(ValueError):
        validate_input_schema({'type': 'object', 'properties': {'x': {'$ref': 'https://internal.example/schema'}}}, {}, {}, 'text_to_audio')


def test_branch_required_fields_are_supplied_by_customer_and_schema_defaults_are_validated():
    conditional = {'type': 'object', 'properties': {
        'mode': {'type': 'string', 'enum': ['fast', 'high']}, 'seed': {'type': 'integer'}},
        'oneOf': [{'required': ['seed']}]}
    published = validate_input_schema(conditional, {}, {}, 'text_to_video')
    row = SimpleNamespace(input_schema=published, defaults={})
    assert resolve_publication_parameters(row, {'mode': 'fast', 'seed': 9})['seed'] == 9
    with pytest.raises(ValueError):
        resolve_publication_parameters(row, {'mode': 'fast'})
    invalid_default = {'type': 'object', 'properties': {
        'seed': {'type': 'integer'}, 'quality': {'type': 'string', 'enum': ['fast'], 'default': 123}},
        'required': ['seed']}
    with pytest.raises(ValueError, match='默认参数'):
        validate_input_schema(invalid_default, {}, {}, 'text_to_video')


def test_unsupported_tariffs_and_unpriced_resolution_are_rejected():
    with pytest.raises(ValueError):
        provider_pricing_config({'strategy': 'token', 'input_per_million': '1', 'output_per_million': '1'}, 'text_to_audio', {}, {})
    with pytest.raises(ValueError, match='分辨率'):
        provider_pricing_config({'strategy': 'video_duration', 'default_resolution': '720p',
            'price_per_second': {'720p': '.02'}}, 'text_to_video',
            {'resolution': {'type': 'string', 'enum': ['720p', '1080p']}, 'duration': {'type': 'integer', 'enum': [5]}}, {})


def test_dynamic_video_tariff_uses_real_quote_and_pinned_revision(chain):
    env, manager, _, _, _ = chain
    env.wallet.balance=100;env.wallet.save(update_fields=["balance"])
    saved = manager.post('/api/admin/open-platform/media-connections', json={
        'label': 'video', 'task_type': 'text_to_video', 'base_url': 'https://supplier.example.test/api/v3',
        'upstream_model': 'vendor/text_to_video', 'parameter_map': {'duration': 'duration', 'resolution': 'resolution'},
        'api_key': 'supplier-secret-only'})
    assert saved.status_code == 201, saved.text
    published = manager.post('/api/admin/open-platform/models', json={
        'media_connection_id': saved.json()['data']['id'], 'public_id': 'tariff-video', 'display_name': 'Video',
        'task_type': 'text_to_video', 'parameters': {'duration': {'type': 'integer', 'enum': [5, 10]},
            'resolution': {'type': 'string', 'enum': ['720p', '1080p']}},
        'defaults': {'duration': 5, 'resolution': '720p'}, 'provider_pricing_rule': {
            'strategy': 'video_duration', 'default_resolution': '720p', 'price_per_second': {'720p': '.02', '1080p': '.04'}}})
    assert published.status_code == 201, published.text
    _, key = make_app(env, 'tariff-customer')
    headers = auth(key)
    body = {'model': 'tariff-video', 'prompt': 'a moving cloud'}
    assert env.external.post('/api/open/v1/quotes', json=body, headers=headers).json()['quoted_points'] == 15
    body['parameters'] = {'resolution': '1080p', 'duration': 10}
    assert env.external.post('/api/open/v1/quotes', json=body, headers=headers).json()['quoted_points'] == 60
    # An unrelated edit of the mutable backing row cannot change a published tariff.
    publication = OpenModelPublication.objects.get(public_id='tariff-video')
    publication.model.pricing_config = {'version': 1, 'enabled': True, 'currency': 'CNY',
        'quote_rule': {'strategy': 'fixed', 'price': '10'}, 'settlement_rule': {'strategy': 'fixed', 'price': '10'}}
    publication.model.save(update_fields=['pricing_config'])
    accepted = env.external.post('/api/open/v1/generations', json={**body, 'max_points': 60},
        headers={**headers, 'Idempotency-Key': 'tariff-frozen-revision'})
    assert accepted.status_code == 202, accepted.text
    assert accepted.json()['quoted_points'] == 60
    task = GenerateTask.objects.get(task_id=accepted.json()['task_id'])
    assert task.quoted_point == 60


def test_character_price_counts_prompt_and_uses_existing_pricing_engine(chain):
    env, manager, _, _, _ = chain
    saved = manager.post('/api/admin/open-platform/media-connections', json={
        'label': 'audio', 'task_type': 'text_to_audio', 'base_url': 'https://supplier.example.test/api/v3',
        'upstream_model': 'vendor/text_to_audio', 'parameter_map': {}, 'api_key': 'supplier-secret-only'})
    published = manager.post('/api/admin/open-platform/models', json={
        'media_connection_id': saved.json()['data']['id'], 'public_id': 'tariff-audio', 'display_name': 'Audio',
        'task_type': 'text_to_audio', 'provider_pricing_rule': {'strategy': 'character', 'unit_characters': 10, 'price_per_unit': '.10'}})
    assert published.status_code == 201, published.text
    _, key = make_app(env, 'audio-customer')
    for text, points in [('a'*10, 15), ('a'*20, 30)]:
        quoted = env.external.post('/api/open/v1/quotes', json={'model': 'tariff-audio', 'prompt': text}, headers=auth(key))
        assert quoted.status_code == 200 and quoted.json()['quoted_points'] == points, quoted.text


def test_rich_schema_survives_admin_publish_customer_api_and_worker_payload(chain, monkeypatch):
    env, manager, records, state, _ = chain
    state['kind'] = 'video'
    schema = {'type': 'object', 'properties': {
        'references': {'type': 'array', 'minItems': 1, 'maxItems': 2, 'items': {
            'type': 'object', 'properties': {'weight': {'type': 'number', 'minimum': 0, 'maximum': 1}},
            'required': ['weight'], 'additionalProperties': False}},
        'quality': {'type': ['string', 'null'], 'enum': ['fast', 'high', None], 'default': 'fast'}},
        'required': ['references'], 'additionalProperties': False}
    saved = manager.post('/api/admin/open-platform/media-connections', json={
        'label': 'structured-video', 'task_type': 'text_to_video',
        'base_url': 'https://supplier.example.test/api/v3', 'upstream_model': 'vendor/text_to_video',
        'parameter_map': {'references': 'weighted_references', 'quality': 'quality'}, 'api_key': 'supplier-secret-only'})
    assert saved.status_code == 201, saved.text
    # The provider requires a caller-supplied array. It must be publishable
    # without inventing a default merely to satisfy discovery-time checks.
    from applications.hidata_backend.hidata_common_backend.src.service import open_media_connection_service as media
    monkeypatch.setattr(media, 'probe', lambda _: {'input_contract': {
        'type': 'object', 'properties': {'prompt': {'type': 'string'},
            'weighted_references': schema['properties']['references'], 'quality': schema['properties']['quality']},
        'required': ['prompt', 'weighted_references']}})
    result = manager.post('/api/admin/open-platform/models', json={
        'media_connection_id': saved.json()['data']['id'], 'public_id': 'rich-video', 'display_name': 'Structured video',
        'task_type': 'text_to_video', 'provider_cost_cny': '.03', 'input_schema': schema})
    assert result.status_code == 201, result.text
    _, key = make_app(env, 'rich-schema-customer')
    headers = auth(key)
    published = next(item for item in env.external.get('/api/open/v1/models', headers=headers).json()['items'] if item['id'] == 'rich-video')
    assert published['input_schema'] == schema and published['model_version'] == 1
    request = {'model': 'rich-video', 'prompt': 'a cloud'}
    for parameters in ({}, {'references': [{'weight': 3}]}, {'references': [{'weight': .5}], 'unexpected': True}):
        rejected = env.external.post('/api/open/v1/generations', json={**request, 'parameters': parameters},
            headers={**headers, 'Idempotency-Key': 'invalid-rich-input'})
        assert rejected.status_code == 422, rejected.text
    assert not PointTransaction.objects.exists() and not GenerateTask.objects.exists()
    payload = {'references': [{'weight': .75}], 'quality': None}
    accepted = env.external.post('/api/open/v1/generations', json={**request, 'parameters': payload},
        headers={**headers, 'Idempotency-Key': 'valid-rich-input'})
    assert accepted.status_code == 202, accepted.text
    task = GenerateTask.objects.get(task_id=accepted.json()['task_id'])
    generation.GenerateService.execute_task(task.pk)
    sent = json.loads(next(row[2] for row in records if row[0] == 'POST'))
    assert sent == {'prompt': 'a cloud', 'weighted_references': [{'weight': .75}], 'quality': None}
    tick(task)
    assert task.status == 'success' and PointTransaction.objects.count() == 1


def test_publication_context_preserves_only_validated_nulls_and_resets_afterwards():
    from applications.hidata_backend.hidata_common_backend.src.utils.open_image_context import (
        published_parameter_request, published_parameter_fields,
    )
    sanitize = generation.GenerateService._sanitize_runtime_params
    assert sanitize({'quality': None}) == {}
    with published_parameter_request('trusted-model', ['quality']):
        assert published_parameter_fields('other-model') == frozenset()
        assert sanitize({'quality': None, 'prompt': 'inject'},
            preserve_null_fields=published_parameter_fields('trusted-model')) == {'quality': None}
    assert published_parameter_fields('trusted-model') == frozenset()
