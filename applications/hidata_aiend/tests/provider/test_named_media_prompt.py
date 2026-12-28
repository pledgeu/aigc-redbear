"""Renamed Canvas labels survive the real provider parameter builders."""
from types import SimpleNamespace as NS

import pytest
from applications.hidata_aiend.src.provider.jinchuan.jinchuan_video import JinchuanVideo
from applications.hidata_aiend.src.provider.xiaojuzi.xiaojuzi_video import XiaojuziFullVideo, XiaojuziStableVideo
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest


@pytest.mark.parametrize('adapter,video', [(XiaojuziFullVideo, True), (XiaojuziStableVideo, False), (JinchuanVideo, True)])
def test_provider_request_uses_authored_names_without_changing_reference_order(adapter, video):
    code = 'jinchuan-seedance-2-5' if adapter is JinchuanVideo else adapter.MODEL_CODE
    context = NS(model_code=code, model_id=getattr(adapter, 'MODEL_ID', ''))
    prompt = '人物@红色冬衣女主，动作参考@女主走入雪景。保持人物外观。'
    images = ['https://media.example.test/opaque-1.png', 'https://media.example.test/opaque-2.png']
    videos = ['https://media.example.test/opaque-video.mp4'] if video else []
    request = VideoGenerateRequest(model=code, prompt=prompt, resolution='720p', ratio='9:16', duration=5,
                                   images=[{'url': url} for url in images], videos=videos)
    params = adapter.build_params(request, context)
    assert params['prompt'] == prompt
    assert params['reference_image_urls' if adapter is JinchuanVideo else 'images'] == images
    assert params.get('video_urls' if adapter is JinchuanVideo else 'videos', []) == videos
    assert '@{' not in params['prompt'] and 'source-image' not in params['prompt']
