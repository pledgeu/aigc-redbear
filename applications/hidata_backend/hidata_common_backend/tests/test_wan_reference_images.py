from copy import deepcopy
from types import SimpleNamespace as NS
from urllib.parse import parse_qs, urlsplit

import pytest

from applications.hidata_backend.hidata_common_backend.src.service import generation_provider_payload as payloads


def task(code):
    return NS(model=NS(code=code, provider=NS(code='alibailian' if code == 'wan3-0-video' else 'jinchuan')),
              task_type='video_to_video', params={'duration':5, 'resolution':'720p'},
              prompt='Use all references', negative_prompt=None, input_files=[
                  {'id':1, 'public_url':'https://media.example.invalid/hidata_ai/users/7/images/'+'a'*32+'.png',
                   'storage_path':'hidata_ai/users/7/images/'+'a'*32+'.png', 'role':'reference_image',
                   'file_type':'image','width':156,'height':226},
                  {'id':2, 'public_url':'https://media.example.invalid/hidata_ai/users/7/images/'+'b'*32+'.png',
                   'storage_path':'hidata_ai/users/7/images/'+'b'*32+'.png', 'role':'reference_image',
                   'file_type':'image','width':518,'height':546},
                  {'id':3, 'public_url':'https://media.example.invalid/ref.mp4','role':'reference_video',
                   'file_type':'video','width':156,'height':226},
              ])


@pytest.mark.parametrize('model',['wan3-0-video','jinchuan-wan-3-0'])
def test_small_wan_images_are_normalized_for_direct_and_fallback_routes(monkeypatch,model):
    from applications.hidata_backend.hidata_common_backend.src.utils.oss_util import oss_util
    monkeypatch.setattr(type(oss_util),'_get_domain',staticmethod(lambda:'https://media.example.invalid'))
    original=task(model)
    snapshot=deepcopy(original.input_files)
    payload=payloads.build_generation_provider_payload(original)
    assert parse_qs(urlsplit(payload['images'][0]['url']).query)['x-oss-process']==['image/resize,m_mfit,w_240,h_240,limit_0']
    assert payload['images'][1]['url']==snapshot[1]['public_url']
    assert payload['videos']==[snapshot[2]['public_url']]
    assert len(payload['images'])==2
    assert original.input_files==snapshot


def test_other_video_models_keep_reference_urls(monkeypatch):
    original=task('jinchuan-minimax-h3')
    snapshot=deepcopy(original.input_files)
    payload=payloads.build_generation_provider_payload(original)
    assert [image['url'] for image in payload['images']]==[item['public_url'] for item in snapshot[:2]]


@pytest.mark.parametrize('url',[
    'https://external.example.invalid/image.png',
    'https://media.example.invalid/hidata_ai/users/7/images/'+'a'*32+'.png?Signature=private',
])
def test_small_wan_images_do_not_rewrite_external_or_presigned_urls(monkeypatch,url):
    from applications.hidata_backend.hidata_common_backend.src.utils.oss_util import oss_util
    from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
    monkeypatch.setattr(type(oss_util),'_get_domain',staticmethod(lambda:'https://media.example.invalid'))
    original=task('wan3-0-video');original.input_files[0]['public_url']=url
    with pytest.raises(BusinessException,match='240'):
        payloads.build_generation_provider_payload(original)


@pytest.mark.parametrize('width,height,expected',[
    (239,300,'image/resize,m_mfit,w_240,h_240,limit_0'),
    (240,300,None),
    (8001,4000,'image/resize,m_lfit,w_8000,h_8000,limit_1'),
    (None,None,None),
])
def test_wan_resize_boundaries(width,height,expected):
    from applications.hidata_backend.hidata_common_backend.src.service.wan_reference_images import wan_reference_image_process
    assert wan_reference_image_process({'role':'reference_image','width':width,'height':height})==expected


def test_wan_does_not_stretch_or_crop_extreme_ratio():
    from applications.hidata_backend.hidata_common_backend.src.service.wan_reference_images import wan_reference_image_process
    from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
    with pytest.raises(BusinessException,match='8:1'):
        wan_reference_image_process({'role':'reference_image','width':100,'height':1000})
