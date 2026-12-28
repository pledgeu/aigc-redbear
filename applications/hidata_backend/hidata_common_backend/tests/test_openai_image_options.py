"""OpenAI client payloads mapped against published model capabilities."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_common_backend.src.controller.open_platform_controller import PlatformRoute
from applications.hidata_backend.hidata_common_backend.src.controller.openai_image_controller import routes
from applications.hidata_backend.hidata_common_backend.src.schema.open_platform_schema import OpenAIImageRequest
from applications.hidata_backend.hidata_common_backend.src.service import openai_image_service as images


def publication(properties, **defaults):
    return {'modality': 'image', 'task_type': 'text_to_image',
            'input_schema': {'properties': properties}, 'defaults': defaults}


SEEDREAM = publication({
    'count': {'type': 'integer'},
    'size': {'enum': ['1:1', '3:2', '2:3']},
    'resolution': {'enum': ['2k']},
    'output_format': {'enum': ['jpeg', 'png']},
}, output_format='jpeg', resolution='2k', size='1:1')

GPT_IMAGE = publication({
    'count': {'type': 'integer'},
    'aspect_ratio': {'enum': ['1:1', '3:2']},
    'resolution': {'enum': ['1K', '2K', '4K']},
    'quality': {'enum': ['auto', 'low', 'high']},
    'output_format': {'enum': ['jpeg', 'png']},
}, output_format='jpeg', quality='high', resolution='4K')


def mapped(catalog, **options):
    body = OpenAIImageRequest(model='custom-image', prompt='A cup', **options)
    return images.generation_input(body, catalog).model_dump()['parameters']


@pytest.mark.parametrize('options', [{}, dict.fromkeys((
    'quality', 'style', 'background', 'moderation', 'output_format', 'output_compression', 'response_format',
))])
def test_strict_publication_receives_no_optional_fields(options):
    assert mapped(publication({}), **options) == {}
    assert mapped(publication({'quality': {'type': 'integer'}, 'moderation': {'type': 'string'}}), **options) == {}
    assert mapped(SEEDREAM, **options) == {'size': '1:1', 'count': 1}


@pytest.mark.parametrize('catalog,expected', [
    (SEEDREAM, {'size': '1:1', 'count': 1}),
    (GPT_IMAGE, {'resolution': '1K', 'aspect_ratio': '1:1', 'count': 1, 'quality': 'auto'}),
])
@pytest.mark.parametrize('options', [
    {'output_compression': 0},
    {'output_format': 'png', 'output_compression': 100, 'response_format': 'url'},
])
def test_png_does_not_forward_compression_even_with_native_jpeg_default(catalog, expected, options):
    assert mapped(catalog, **options) == {**expected, 'output_format': 'png'}


def test_png_only_publication_without_format_selector():
    catalog = publication({}, output_format='png')
    assert mapped(catalog, output_compression=80) == {}
    assert mapped(catalog, output_format='png', output_compression=80) == {}


def test_advertised_native_jpeg_compression_preserves_omitted_format_and_supported_range():
    catalog = publication({'output_format': {'enum': ['png', 'jpeg']},
                           'output_compression': {'type': 'integer', 'maximum': 90}}, output_format='jpeg')
    assert mapped(catalog, output_compression=0) == {'output_compression': 0}
    with pytest.raises(images.native.OpenError) as error:
        mapped(catalog, output_format='jpeg', output_compression=100)
    assert error.value.details == {'param': 'output_compression'}


def test_explicit_options_are_scoped_to_each_publication():
    options = {'style': 'vivid', 'quality': 'high', 'moderation': 'low', 'background': 'opaque',
               'output_compression': 0, 'output_format': 'webp'}
    properties = {key: {'enum': [value]} for key, value in options.items()}
    assert mapped(publication(properties), response_format='b64_json', **options) == options
    assert mapped(publication(properties)) == {}


@pytest.mark.parametrize('size,ratio', [('1536x1024', '3:2'), ('2048x2048', '1:1'), ('2:3', '2:3')])
def test_fixed_resolution_model_accepts_canvas_shape_and_existing_native_ratio(size, ratio):
    assert mapped(SEEDREAM, size=size) == {'size': ratio, 'count': 1}


def test_auto_uses_the_published_size_default_on_ratio_models():
    assert mapped(SEEDREAM, size='auto') == {'count': 1}
    assert mapped(publication({'size': {'enum': ['1792x1024']}})) == {}


@pytest.mark.parametrize('options,param', [
    ({'output_format': 'jpeg', 'output_compression': 100}, 'output_compression'),
    ({'output_format': 'webp'}, 'output_format'),
    ({'output_compression': 101}, 'output_compression'),
    ({'quality': 'high'}, 'quality'),
    ({'style': 'vivid'}, 'style'),
    ({'moderation': 'low'}, 'moderation'),
    ({'background': 'transparent'}, 'background'),
    ({'size': '4096x4096'}, 'size'),
    ({'response_format': 'invalid'}, 'response_format'),
])
def test_http_rejection_identifies_option_without_echoing_prompt(monkeypatch, options, param):
    def create(caller, body, key):
        images.generation_input(body, SEEDREAM)
        pytest.fail('Expected a parameter rejection before task submission')

    monkeypatch.setattr(images, 'create', create)
    app = FastAPI()
    app.include_router(routes(lambda: None, PlatformRoute))
    response = TestClient(app).post('/images/generations', json={
        'prompt': 'private example prompt', 'model': 'doubao-seedream-5-5', **options,
    })
    assert response.status_code == 422
    assert response.json()['error']['param'] == param
    assert param in response.json()['error']['message']
    assert 'private example prompt' not in response.text


def test_discovery_only_advertises_images_without_required_materials():
    base = {**SEEDREAM, 'id': 'image', 'file_inputs': {}}
    required = {**base, 'id': 'required-reference', 'file_inputs': {
        'min_files': 1, 'roles': [{'role': 'reference_image', 'required': True}],
    }}
    optional = {**base, 'id': 'optional-reference', 'file_inputs': {
        'min_files': 0, 'roles': [{'role': 'reference_image', 'required': False}],
    }}
    assert [model['id'] for model in images.discovery([base, required, optional])] == ['image', 'optional-reference']


def test_openai_wait_budget_is_consumed_by_task_creation(monkeypatch):
    from types import SimpleNamespace
    from applications.hidata_backend.hidata_common_backend.src.controller import openai_image_controller as controller
    clock = [100.]
    monkeypatch.setattr(controller, 'time', SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setenv('HISPEED_OPENAI_SYNC_WAIT_SECONDS', '20')
    def create(*args):
        clock[0] += 21
        return {'task_id': 'paid-one', 'status_url': '/api/open/v1/generations/paid-one', 'status': 'queued'}
    monkeypatch.setattr(images, 'create', create)
    app = FastAPI()
    app.include_router(routes(lambda: None, PlatformRoute))
    response = TestClient(app).post('/images/generations', json={'model': 'image', 'prompt': 'A cup'})
    assert response.status_code == 504
    assert response.json()['error']['details']['task_id'] == 'paid-one'
    assert response.headers['x-should-retry'] == 'false'
