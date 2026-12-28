"""Stable backup route prices and paid request boundaries."""
from decimal import Decimal
import httpx
import pytest
from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_common_backend.src.config.xiaojuzi_models import STABLE_MODEL_CODE, STABLE_MODEL_ID, STABLE_PRICES, STABLE_SALE, stable_pricing, stable_capabilities
from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import GENERATION_PRICING_POLICY
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.service import module_pricing_service as tariffs
from applications.hidata_backend.hidata_common_backend.src.config.model_capabilities import get_model_capabilities
from applications.hidata_aiend.src.factory.video_factory import VideoFactory
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException

@pytest.mark.parametrize('resolution,rate',STABLE_PRICES.items())
@pytest.mark.parametrize('duration',[4,5,30])
def test_quote_and_settlement_are_cost_times_two(monkeypatch,resolution,rate,duration):
    monkeypatch.setattr(PricingService,'_load_global_policy',lambda:GlobalPricingPolicySchema.model_validate(GENERATION_PRICING_POLICY))
    monkeypatch.setattr(tariffs,'read_tariff',lambda *a:None)
    config,commercial=tariffs.commercial_context(module='canvas',model_code=STABLE_MODEL_CODE,media_type='video',pricing_config=stable_pricing())
    assert commercial['sale']==STABLE_SALE
    q=PricingService.calculate_quote(config,{'resolution':resolution,'duration':duration},[{'role':'reference_image'}]*30,'Test',commercial=commercial)
    assert q.provider_cost_cny==Decimal(rate)*duration
    assert q.sale_amount_cny==q.provider_cost_cny*2
    assert q.point==int(Decimal(rate)*duration*200)
    monkeypatch.setattr(tariffs,'read_tariff',lambda *a:pytest.fail('Accepted tasks must use their saved quote'))
    settled=PricingService.calculate_settlement(q.pricing_snapshot,{'requested_video_duration':duration,'output_count':1})
    assert settled.point==q.point and settled.sale_amount_cny==q.sale_amount_cny

@pytest.mark.parametrize('resolution',list(STABLE_PRICES))
@pytest.mark.parametrize('ratio',['16:9','9:16','1:1','4:3','3:4','21:9'])
def test_all_published_resolutions_ratios_and_reference_limits(resolution,ratio):
    a,c=VideoFactory().get_model('xiaojuzi/'+STABLE_MODEL_CODE)
    p=a.build_params(VideoGenerateRequest(model=STABLE_MODEL_CODE,prompt='Test',resolution=resolution,ratio=ratio,duration=30,images=[{'url':'https://example.com/ref.jpg'}]*30,audios=['https://example.com/ref.mp3']*10),c)
    assert p['model']==STABLE_MODEL_ID and p['resolution']==('4K' if resolution=='4k' else resolution)
    assert p['ratio']==ratio and len(p['images'])==30 and len(p['audios'])==10
    assert not {'size','aspect_ratio','fps','response_format','videos'}.intersection(p)

@pytest.mark.parametrize('kwargs',[{'resolution':'8k'},{'ratio':'adaptive'},{'duration':3},{'duration':31},{'videos':['https://example.com/v.mp4']},{'generate_audio':True},{'fps':24},{'images':[{'url':'https://example.com/i.jpg','role':'first_frame'}]},{'images':[{'url':'https://example.com/i.jpg'}]*31},{'audios':['https://example.com/a.mp3']*11},{'provider_options':{'model':'other'}}])
def test_unsupported_fails_before_paid_post(monkeypatch,kwargs):
    monkeypatch.setattr(httpx,'request',lambda *a,**kw:pytest.fail('No paid request allowed'))
    a,c=VideoFactory().get_model('xiaojuzi/'+STABLE_MODEL_CODE)
    with pytest.raises(BusinessException):a.submit_job(VideoGenerateRequest(model=STABLE_MODEL_CODE,prompt='Test',**kwargs),c)

def test_real_protocol_checkpoint_and_default_parameters(monkeypatch):
    a,c=VideoFactory().get_model('xiaojuzi/'+STABLE_MODEL_CODE)
    calls=[]
    def transport(method,url,**kw):
        calls.append((method,url,kw))
        return httpx.Response(200,json={'task_id':'paid-stable-1','status':'queued'} if method=='POST' else {'task_id':'paid-stable-1','status':'completed','metadata':{'url':'https://example.com/video.mp4'}})
    monkeypatch.setenv('XIAOJUZI_API_KEY','test-key');monkeypatch.setattr(httpx,'request',transport)
    job=a.submit_job(VideoGenerateRequest(model=STABLE_MODEL_CODE,prompt='Test'),c)
    assert job.provider_task_id=='paid-stable-1'
    p=calls[0][2]['json'];assert (p['resolution'],p['ratio'],p['duration'])==('720p','1:1',5)
    assert calls[0][2]['headers']['X-Xiaojuzi-Media-Contract']=='1'
    done=a.poll_job(job.provider_task_id,job.provider_state,c)
    assert done.result['usage']['requested_video_duration']==5
    assert get_model_capabilities(STABLE_MODEL_CODE)==stable_capabilities()
