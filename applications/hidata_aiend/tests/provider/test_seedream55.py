from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from applications.hidata_aiend.src.factory.image_factory import image_factory
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_image.hsfz_image import HsfzImage
from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.utils.exception import BusinessException

CODE = 'doubao-seedream-5-5'
CONTEXT = ProviderContext(provider_code='huoshanfangzhou', model_code=CODE, model_id='doubao-seedream-5-5-261028')


@pytest.mark.parametrize('count', [0, 1, 2, 10])
@pytest.mark.parametrize('size', ['1k', '1.5k', '2k'])
def test_request_and_sdk_response_contract(count, size):
    request = ImageGenerateRequest(model=CODE, prompt='产品摄影', size=size, ratio='3:2',
                                   images=[f'https://example.com/{i}.png' for i in range(count)],
                                   provider_options={'background': 'transparent'})
    provider = object.__new__(HsfzImage)
    provider.client = SimpleNamespace(images=SimpleNamespace(generate=Mock(return_value=SimpleNamespace(
        data=[{'url': 'https://example.com/output.png', 'size': '1536x1024'}],
        model=CONTEXT.model_id, usage={'generated_images': 1}, request_id='req-55', created=1,
    ))))
    result = provider.generate(request, CONTEXT)
    payload = provider.client.images.generate.call_args.kwargs
    assert payload['model'] == CONTEXT.model_id
    assert payload['size'] == size.upper()
    assert payload['extra_body'] == {'background': 'transparent'}
    assert 'sequential_image_generation' not in payload and payload['stream'] is False
    assert '3:2' in payload['prompt']
    if count:
        assert payload['image'] == (request.images[0] if count == 1 else request.images)
    else:
        assert 'image' not in payload
    assert result.provider_request_id == 'req-55'
    assert result.images[0]['url'].endswith('output.png')


@pytest.mark.parametrize('update', [
    {'max_images': 2}, {'images': ['https://example.com/x.png'] * 11},
    {'size': '4k'}, {'size': '512x512'}, {'quality': 'high'}, {'seed': 1},
    {'guidance_scale': 3}, {'output_format': 'webp'},
    {'provider_options': {'background': 'invalid'}},
    {'provider_options': {'background': []}},
    {'provider_options': {'background': 'transparent'}, 'output_format': 'jpeg'},
    {'provider_options': {'optimize_prompt_options': {'mode': 'fast'}}},
    {'provider_options': {'tools': [{'type': 'web_search'}]}},
    {'provider_options': {'layer_decomposition': True}},
])
def test_unsupported_parameters_rejected_before_provider_call(update):
    request = ImageGenerateRequest(model=CODE, prompt='test', **update)
    with pytest.raises(BusinessException):
        HsfzImage._build_request_params(request, CONTEXT)


def test_factory_uses_default_and_existing_key(monkeypatch):
    monkeypatch.delenv('HUOSHANFANGZHOU_DOUBAO_SEEDREAM_5_5_MODEL', raising=False)
    _, context = image_factory.get_model(CODE)
    assert context.model_id == CONTEXT.model_id
    monkeypatch.setenv('HUOSHANFANGZHOU_DOUBAO_SEEDREAM_5_5_MODEL', 'ep-custom')
    _, context = image_factory.get_model('huoshanfangzhou/' + CODE)
    assert context.model_id == 'ep-custom'
