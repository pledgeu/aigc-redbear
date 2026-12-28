import pytest
from applications.hidata_aiend.src.factory.video_factory import VideoFactory
from applications.hidata_aiend.src.provider.jinchuan.jinchuan_video import JinchuanVideo
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest

@pytest.mark.parametrize('code,count', [('jinchuan-seedance-2-5',10),('jinchuan-seedance-2-0',3)])
def test_reference_video_urls_reach_provider(code,count):
    request=VideoGenerateRequest(model=code,prompt='Tea',videos=['https://example.com/ref.mp4']*count)
    payload=JinchuanVideo.build_params(request,VideoFactory().get_model(code)[1])
    assert payload['video_urls']==request.videos
    assert payload['video_mode']=='reference'

def test_kling_omni_current_contract():
    code='jinchuan-kling-4'
    request=VideoGenerateRequest(model=code,prompt='Tea',resolution='4k',duration=30)
    payload=JinchuanVideo.build_params(request,VideoFactory().get_model(code)[1])
    assert payload['resolution']=='4k'
    assert payload['with_audio'] is False
