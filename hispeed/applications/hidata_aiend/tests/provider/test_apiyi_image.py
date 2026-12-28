import base64
from contextlib import contextmanager
from io import BytesIO
from types import SimpleNamespace

import pytest
import requests
import httpx
from PIL import Image

from applications.hidata_aiend.src.provider.apiyi.apiyi_image import ApiyiImage
from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.factory.model_registry import model_registry
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_backend.hidata_common_backend.src.config.model_capabilities import get_model_capabilities, filter_model_parameters


def context(code):
    resolved = model_registry.resolve('image', 'apiyi/' + code)
    return ProviderContext(provider_code='apiyi', model_code=code, model_id=resolved.model_default)


def test_trusted_reference_uses_proxy_without_credentials(monkeypatch):
    monkeypatch.setenv('APIYI_REFERENCE_HOSTS', 'storage.example')
    raw = BytesIO()
    Image.new('RGB', (16, 16)).save(raw, format='PNG')
    calls = []

    class Response:
        status_code = 200
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def iter_content(self, size): return iter([raw.getvalue()])

    def get(url, **kwargs):
        calls.append(kwargs)
        return Response()

    monkeypatch.setattr(requests, 'get', get)
    name, data, mime = ApiyiImage.reference('https://storage.example/ref.png', 0)
    assert data == raw.getvalue()
    assert mime == 'image/png'
    assert calls == [{'stream': True, 'timeout': (5, 10), 'allow_redirects': False}]


@pytest.mark.parametrize('url', ['https://storage.example.evil/ref.png', 'http://storage.example/ref.png', 'https://storage.example:8443/ref.png'])
def test_untrusted_reference_keeps_public_address_validation(monkeypatch, url):
    from applications.hidata_aiend.src.provider.apiyi import apiyi_image as module
    from applications.hidata_backend.shared.media.errors import MediaProcessingError
    monkeypatch.setenv('APIYI_REFERENCE_HOSTS', 'storage.example')
    def reject(*args, **kwargs):
        raise MediaProcessingError('公网地址校验失败', 400)
    monkeypatch.setattr(module, 'download_public_media', reject)
    with pytest.raises(BusinessException, match='公网地址校验失败'):
        ApiyiImage.reference(url, 0)


@pytest.mark.parametrize('status, chunks', [(302, []), (200, [b'x' * 11])])
def test_trusted_reference_rejects_redirect_and_oversize(monkeypatch, status, chunks):
    monkeypatch.setenv('APIYI_REFERENCE_HOSTS', 'storage.example')
    monkeypatch.setattr(ApiyiImage, 'MAX_REFERENCE_BYTES', 10)
    class Response:
        status_code = status
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def iter_content(self, size): return iter(chunks)
    monkeypatch.setattr(requests, 'get', lambda *args, **kwargs: Response())
    with pytest.raises(BusinessException):
        ApiyiImage.reference('https://storage.example/ref.png', 0)


@pytest.mark.parametrize('code', sorted(ApiyiImage.GPT_CODES | ApiyiImage.NANO_CODES))
def test_all_routes_and_reference_payload(monkeypatch, code):
    adapter = ApiyiImage()
    monkeypatch.setattr(adapter, 'reference', lambda url, index: ('ref.png', b'png', 'image/png'))
    editing = code.endswith('image-edit')
    request = ImageGenerateRequest(model=code, prompt='test', images=['https://example.com/ref.png'] if editing else [], size='2k', ratio='16:9')
    path, kwargs = adapter.build_request(request, context(code))
    if code in adapter.GPT_CODES:
        params = kwargs['data' if editing else 'json']
        assert params['quality'] == 'medium'
        assert params['model'] == context(code).model_id
        assert path == '/v1/images/' + ('edits' if editing else 'generations')
        assert ('files' in kwargs) == editing
    else:
        assert path.endswith(':generateContent')
        assert kwargs['json']['generationConfig']['imageConfig'] == {'imageSize': '2K', 'aspectRatio': '16:9'}
        assert len(kwargs['json']['contents'][0]['parts']) == (2 if editing else 1)


@pytest.mark.parametrize('quality', ['low', 'medium'])
@pytest.mark.parametrize('code', sorted(ApiyiImage.GPT_CODES))
def test_quality_preserved_through_filter_and_adapter(code, quality):
    assert quality in get_model_capabilities(code, 'apiyi')['qualities']
    filtered = filter_model_parameters(code, {'quality': quality}, 'apiyi')
    request = ImageGenerateRequest(model=code, prompt='test', images=['https://example.com/ref.png'] if code.endswith('image-edit') else [], **filtered)
    adapter = ApiyiImage()
    adapter.reference = lambda url, index: ('ref.png', b'png', 'image/png')
    _, kwargs = adapter.build_request(request, context(code))
    assert kwargs.get('json', kwargs.get('data'))['quality'] == quality


def test_wavespeed_25_capabilities_unchanged():
    assert get_model_capabilities('gpt-image-2-5-text-to-image', 'wavespeed')['qualities'] == ['medium']


@pytest.mark.parametrize('code', ['gpt-image-2-text-to-image', 'nano-banana-2-1-text-to-image'])
def test_generate_normalizes_output_and_auth(monkeypatch, code):
    monkeypatch.setenv('APIYI_API_KEY', 'test-api-token')
    raw = BytesIO()
    Image.new('RGB', (16, 16), 'red').save(raw, format='PNG')
    encoded = base64.b64encode(raw.getvalue()).decode()
    payload = {'data': [{'b64_json': encoded}]} if code.startswith('gpt') else {'candidates': [{'content': {'parts': [{'inlineData': {'mimeType': 'image/png', 'data': encoded}}]}}]}
    calls = []
    @contextmanager
    def stream(method, url, **kwargs):
        assert method == 'POST'
        calls.append((url, kwargs))
        yield httpx.Response(200, json=payload)
    monkeypatch.setattr(httpx, 'stream', stream)
    result = ApiyiImage().submit_job(ImageGenerateRequest(model=code, prompt='test'), context(code))
    assert result.state == 'completed'
    assert result.result['provider_name'] == 'apiyi'
    assert len(calls) == 1
    assert calls[0][1]['headers'] == {'Authorization': 'Bearer test-api-token'}
    assert calls[0][1]['follow_redirects'] is False
    assert calls[0][1]['timeout'].write == 120
    assert result.result['provider_metadata']['timings']['response_body_ms'] >= 0


@pytest.mark.parametrize('failure', [httpx.ReadTimeout, httpx.WriteTimeout, httpx.RemoteProtocolError])
def test_timeout_never_retries(monkeypatch, failure):
    monkeypatch.setenv('APIYI_API_KEY', 'test-api-token')
    calls = []
    def post(*args, **kwargs):
        calls.append(args)
        raise failure('test transport error')
    monkeypatch.setattr(httpx, 'stream', post)
    code = 'gpt-image-2-text-to-image'
    with pytest.raises(BusinessException) as error:
        ApiyiImage().generate(ImageGenerateRequest(model=code, prompt='test'), context(code))
    assert not error.value.submission_rejected
    assert len(calls) == 1


@pytest.mark.parametrize('failure', [httpx.ConnectTimeout, httpx.ConnectError])
def test_connection_failure_is_definitely_not_submitted(monkeypatch, failure):
    monkeypatch.setenv('APIYI_API_KEY', 'test-token')
    calls = []
    def stream(*args, **kwargs):
        calls.append(args)
        raise failure('test connection error')
    monkeypatch.setattr(httpx, 'stream', stream)
    code = 'gpt-image-2-5-image-edit'
    monkeypatch.setattr(ApiyiImage, 'reference', lambda *args: ('ref.png', b'png', 'image/png'))
    with pytest.raises(BusinessException) as error:
        ApiyiImage().generate(ImageGenerateRequest(model=code, prompt='test', images=['https://example.com/ref.png']), context(code))
    assert error.value.submission_rejected
    assert len(calls) == 1


def test_reference_download_failure_does_not_become_unknown_submission(monkeypatch):
    monkeypatch.setenv('APIYI_API_KEY', 'test-token')
    def fail(*args):
        raise BusinessException('参考图片下载超时', 503)
    monkeypatch.setattr(ApiyiImage, 'reference', fail)
    code = 'gpt-image-2-5-image-edit'
    with pytest.raises(BusinessException) as error:
        ApiyiImage().generate(ImageGenerateRequest(model=code, prompt='test', images=['https://example.com/ref.png']), context(code))
    assert error.value.submission_rejected


def test_missing_key_is_actionable(monkeypatch):
    monkeypatch.setenv('APIYI_API_KEY', '')
    with pytest.raises(BusinessException, match='APIYI_API_KEY'):
        ApiyiImage.connection_config()


@pytest.mark.parametrize('code', sorted(ApiyiImage.GPT_CODES | ApiyiImage.NANO_CODES))
def test_database_selected_apiyi_reaches_factory_without_environment_routing(code):
    from applications.hidata_backend.hidata_common_backend.src.service.generation_provider_payload import build_generation_provider_payload
    from applications.hidata_aiend.src.factory.image_factory import image_factory
    task = SimpleNamespace(
        task_type='image_to_image' if code.endswith('image-edit') else 'text_to_image',
        model=SimpleNamespace(code=code, provider=SimpleNamespace(code='apiyi')),
        input_files=[], prompt='test', negative_prompt=None,
        params={'quality': 'low'} if code.startswith('gpt') else {},
    )
    payload = build_generation_provider_payload(task)
    assert payload['model'] == 'apiyi/' + code
    handler, route = image_factory.get_model(payload['model'])
    assert isinstance(handler, ApiyiImage)
    assert route.provider_code == 'apiyi'
    if code.startswith('gpt'):
        assert payload['quality'] == 'low'


@pytest.mark.parametrize('editing', [False, True])
def test_image26_gif_uses_one_model_sheet_and_encodes_row_order(monkeypatch, editing):
    from applications.hidata_backend.hidata_common_backend.src.service.generation_output_policy import safe_output_suffix
    from applications.hidata_backend.hidata_common_backend.src.service.generation_policy import GENERATION_MIME_TYPES

    code = 'gpt-image-2-6-image-edit' if editing else 'gpt-image-2-6-text-to-image'
    task = SimpleNamespace(task_type='image_to_image' if editing else 'text_to_image',
        model=SimpleNamespace(code=code, provider=SimpleNamespace(code='apiyi')),
        input_files=[{'role': 'reference_image', 'public_url': 'https://example.com/ref.png'}] if editing else [],
        prompt='wave hello', negative_prompt=None, params={'output_format': 'gif'})
    from applications.hidata_backend.hidata_common_backend.src.service.generation_provider_payload import build_generation_provider_payload
    request = ImageGenerateRequest(**build_generation_provider_payload(task))
    assert request.output_format == 'gif'
    sheet = Image.new('RGB', (132, 68))
    colors = [(i * 16, 150, 80) for i in range(16)]
    for i, color in enumerate(colors):
        x, y = (i % 4) * 33, (i // 4) * 17
        sheet.paste(color, (x, y, x + 33, y + 17))
    raw = BytesIO()
    sheet.save(raw, 'PNG')
    adapter = ApiyiImage()
    monkeypatch.setattr(adapter, 'reference', lambda url, idx: ('ref.png', b'reference', 'image/png'))
    monkeypatch.setenv('APIYI_API_KEY', 'test')
    calls = []

    @contextmanager
    def stream(method, url, **kwargs):
        calls.append(url)
        params = kwargs['data' if editing else 'json']
        assert url.endswith('/edits' if editing else '/generations')
        assert params['model'] == 'gpt-image-2.6-flare'
        assert params['output_format'] == 'png' and task.prompt in params['prompt']
        assert ('files' in kwargs) == editing
        yield httpx.Response(200, json={'data': [{'b64_json': base64.b64encode(raw.getvalue()).decode()}]})

    monkeypatch.setattr(httpx, 'stream', stream)
    result = adapter.submit_job(request, context(code)).result
    assert len(calls) == 1
    with Image.open(BytesIO(base64.b64decode(result['images'][0]['b64_json']))) as gif:
        assert gif.format == 'GIF' and gif.n_frames == 16 and gif.info['loop'] == 0
        assert gif.size == (33, 17)
        for i, color in enumerate(colors):
            gif.seek(i)
            assert gif.convert('RGB').getpixel((0, 0)) == color
            assert gif.info['duration'] == 120
    assert [item['sticker_role'] for item in result['images']] == ['animation', 'cover']
    with Image.open(BytesIO(base64.b64decode(result['images'][1]['b64_json']))) as cover:
        assert cover.format == 'PNG' and cover.size == (33, 17)
        assert cover.getpixel((0, 0)) == colors[0]
    suffix = safe_output_suffix('image', fallback_suffix=task.params['output_format'])
    assert suffix == '.gif' and GENERATION_MIME_TYPES[suffix] == 'image/gif'


def test_other_models_cannot_request_gif():
    with pytest.raises(ValueError, match='Image2.6'):
        ImageGenerateRequest(model='apiyi/gpt-image-2-5-text-to-image', prompt='test', output_format='gif')


def test_identical_sheet_frames_are_rejected():
    from applications.hidata_aiend.src.provider.apiyi.sprite_sheet import encode_sticker
    raw = BytesIO()
    Image.new('RGB', (64, 64), 'white').save(raw, format='PNG')
    with pytest.raises(ValueError, match='identical'):
        encode_sticker(raw.getvalue())


def test_mpo_product_reference_uploads_oriented_primary_frame_as_jpeg(monkeypatch):
    primary = Image.new('RGB', (40, 24), 'red')
    exif = primary.getexif()
    exif[274] = 6
    raw = BytesIO()
    primary.save(raw, format='MPO', save_all=True,
                 append_images=[Image.new('RGB', primary.size, 'blue')], exif=exif)
    monkeypatch.setattr(ApiyiImage, 'download_reference', lambda url: raw.getvalue())
    adapter = ApiyiImage()
    code = 'gpt-image-2-image-edit'
    request = ImageGenerateRequest(model='apiyi/' + code, prompt='product photo',
                                   images=['https://example.com/product.jpg'])
    path, kwargs = adapter.build_request(request, context(code))
    assert path == '/v1/images/edits'
    _, (filename, content, mime) = kwargs['files'][0]
    assert filename == 'reference-0.jpeg' and mime == 'image/jpeg'
    with Image.open(BytesIO(content)) as result:
        assert result.format == 'JPEG' and getattr(result, 'n_frames', 1) == 1
        assert result.size == (24, 40)
        assert result.getpixel((10, 10))[0] > 240
        assert not result.getexif().get(274)
