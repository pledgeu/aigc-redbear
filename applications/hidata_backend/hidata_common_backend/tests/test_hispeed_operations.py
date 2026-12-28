"""Real quota/visibility transactions and immutable retail pricing controls."""
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError
from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment, make_app, auth
from applications.hidata_backend.hidata_common_backend.tests.test_hispeed_supplier_billing import CONFIG, ORIGINAL
from applications.hidata_backend.hidata_common_backend.src.service import open_platform_operations as ops
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenModelPublicationVersion
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException, business_exception_handler
from applications.hidata_backend.hidata_manage_backend.src.controller import open_platform_controller as admin

@pytest.fixture
def management(environment, monkeypatch):
    app=FastAPI(); app.include_router(admin.router); app.add_exception_handler(BusinessException,business_exception_handler)
    app.dependency_overrides[admin.ADMIN_REQUIRED.dependency]=lambda:SimpleNamespace(user_id=7)
    monkeypatch.setattr(admin,'audit',lambda *a:None)
    with TestClient(app) as client: yield client


def config(env, concurrency=1):
    return ops.Policy(revision=0, default_tier='bronze', tiers=[ops.Tier(id='bronze',name='青铜', application_concurrency=concurrency,account_concurrency=concurrency,submissions_per_minute=60),ops.Tier(id='silver',name='白银',application_concurrency=3,account_concurrency=3,submissions_per_minute=100)])


def test_tier_updates_enforce_real_paid_submissions_and_replay(environment, management):
    env=environment
    data=config(env).model_dump()
    response=management.put('/api/admin/open-platform/operations',json=data)
    assert response.status_code==200,response.text
    assert env.client.get('/api/developers/entitlement').json()['name']=='青铜'
    _,one=make_app(env,'one'); _,two=make_app(env,'two')
    def submit(key,token):return env.external.post('/api/open/v1/generations',headers={**auth(key),'Idempotency-Key':token},json={'model':'image-v1','prompt':'cup'})
    first=submit(one,'first-task'); assert first.status_code==202,first.text
    assert submit(two,'second-task').status_code==429
    assert PointTransaction.objects.count()==1
    assert submit(one,'first-task').json()['task_id']==first.json()['task_id']
    changed=management.put(f'/api/admin/open-platform/users/{env.user.id}/tier',json={'tier':'silver'})
    assert changed.status_code==200,changed.text
    assert submit(two,'second-task').status_code==202
    assert PointTransaction.objects.count()==2
    assert management.put('/api/admin/open-platform/operations',json=data).status_code==409
    delete=deepcopy(data);delete['revision']=1;delete['tiers']=delete['tiers'][:1]
    assert management.put('/api/admin/open-platform/operations',json=delete).status_code==409


def test_hiding_only_removes_discovery_downlisting_rejects_new_quotes(environment,management):
    env=environment
    _,key=make_app(env,'one')
    result=management.patch('/api/admin/open-platform/models/image-v1/visibility',json={'hidden':True})
    assert result.status_code==200,result.text
    assert env.client.get('/api/developers/models').json()['items']==[]
    assert env.external.get('/api/open/v1/models/image-v1',headers=auth(key)).status_code==200
    env.publication.enabled=False;env.publication.save()
    assert env.external.get('/api/open/v1/models/image-v1',headers=auth(key)).status_code==404
    assert not PointTransaction.objects.exists()


@pytest.mark.parametrize('field,value',[('account_concurrency',0),('application_concurrency',True),('submissions_per_minute',1.5)])
def test_invalid_quotas_cannot_be_saved(field,value):
    data={'id':'bronze','name':'青铜','application_concurrency':1,'account_concurrency':2,'submissions_per_minute':60};data[field]=value
    with pytest.raises(ValidationError):ops.Tier(**data)


def test_price_multiplier_snapshot_retains_exact_original_cost_and_old_receipt(monkeypatch):
    monkeypatch.setattr(PricingService,'_load_global_policy',lambda:GlobalPricingPolicySchema(point_value_cny='0.01',minimum_charge_points=10,target_margin_rate='0.6',usd_cny_rate='7'))
    original=PricingService.calculate_quote(CONFIG,{},[],'cup',commercial=ORIGINAL)
    priced=deepcopy(ORIGINAL);priced['sale']['multiplier']='2.5'
    quote=PricingService.calculate_quote(CONFIG,{},[],'cup',commercial=priced)
    assert original.point==3 and quote.point==8
    priced['sale']['multiplier']='99'
    settled=PricingService.calculate_settlement(quote.pricing_snapshot,{'provider_cost_cny':'0.01234'})
    assert settled.point==4 and settled.provider_cost_cny==Decimal('0.01234') and settled.sale_amount_cny==Decimal('0.030850')
    old=PricingService.calculate_settlement(original.pricing_snapshot,{'provider_cost_cny':'0.01234'})
    assert old.point==2 and old.sale_amount_cny==Decimal('0.01234')


def test_retail_price_creates_new_version_without_mutating_old_snapshot(environment,management,monkeypatch):
    env=environment
    from uuid import uuid4
    env.publication.open_media_connection_id=uuid4();env.publication.save()
    from applications.hidata_backend.hidata_common_backend.src.service import open_runtime_service
    monkeypatch.setattr(open_runtime_service,'runtime_connection',lambda _:object())
    response=management.put('/api/admin/open-platform/models/image-v1/retail-price',json={'expected_version':1,'multiplier':'2.5'})
    assert response.status_code==200,response.text
    assert response.json()['data']['active_version']==2
    rows=list(OpenModelPublicationVersion.objects.order_by('version'))
    assert rows[0].snapshot.get('retail_multiplier','1')=='1'
    assert rows[1].snapshot['retail_multiplier']=='2.5'
    assert management.put('/api/admin/open-platform/models/image-v1/retail-price',json={'expected_version':1,'multiplier':'3'}).status_code==409
    assert OpenModelPublicationVersion.objects.count()==2
    assert not PointTransaction.objects.exists()


@pytest.mark.parametrize('method,path,body', [('GET','/operations',None),('PUT','/operations',{}),('PUT','/users/1/tier',{'tier':'silver'}),('PATCH','/models/image-v1/visibility',{'hidden':True}),('PUT','/models/image-v1/retail-price',{'expected_version':1,'multiplier':'2'})])
def test_operations_require_administrator(environment,method,path,body):
    app=FastAPI();app.include_router(admin.router)
    with TestClient(app) as client:assert client.request(method,'/api/admin/open-platform'+path,json=body).status_code==401


def test_admin_catalog_search_and_pagination_cover_all_models(environment,management):
    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenModelPublication
    for i in range(3):
        OpenModelPublication.objects.create(public_id=f"extra-{i}", model=environment.model, display_name=f"Extra {i}")
    first=management.get('/api/admin/open-platform/models?limit=2&offset=0').json()['data']
    second=management.get('/api/admin/open-platform/models?limit=2&offset=2').json()['data']
    assert first['total']==second['total']==4
    assert len({r['public_id'] for r in first['items']+second['items']})==4
    result=management.get('/api/admin/open-platform/models?q=image-v1').json()['data']
    assert result['total']==1 and result['items'][0]['public_id']=='image-v1'
