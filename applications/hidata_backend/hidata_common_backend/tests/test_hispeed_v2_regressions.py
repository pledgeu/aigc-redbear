"""V2 report: complete output delivery, media contracts and explicit rotation."""
from copy import deepcopy
import json
from unittest.mock import Mock

from django.core import signing
from django.utils import timezone
from jsonschema import Draft202012Validator
import pytest

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment, make_app, auth
from applications.hidata_backend.hidata_common_backend.tests.test_hispeed_bug_regressions import imports, bundle, native, owned_file, historical_text_task
from applications.hidata_backend.hidata_common_backend.tests.test_open_compat import compat, BASE
from applications.hidata_backend.hidata_common_backend.tests.test_open_webhooks import configured, verify
from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiProvider, AiModel
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask, GenerateTaskOutput
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenModelPublication, OpenModelPublicationVersion
from applications.hidata_backend.hidata_common_backend.src.model.open_media_connection_model import OpenMediaConnection
from applications.hidata_backend.hidata_common_backend.src.service import open_webhook_service as hooks, open_webhook_transport as transport
from applications.hidata_backend.hidata_common_backend.src.service import open_platform_service as platform, open_upload_service as uploads
from applications.hidata_backend.hidata_common_backend.src.service import open_supplier_rotation as rotation
from applications.hidata_backend.hidata_common_backend.src.service import open_publication_version_service as versions
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.hidata_manage_backend.src.controller import open_platform_controller as admin


@pytest.mark.parametrize("content", ["你好，文本结果",'{"data":[{"embedding":[0.1,0.2]}]}',
    '{"results":[{"index":1,"score":0.9}]}','{"transcript":"识别文本"}','{"voice_id":"omfvc_fixture"}'])
def test_v2_01_webhook_preserves_all_text_result_families_signatures_and_snapshot(configured,monkeypatch,content):
    env,_,key,secret=configured
    row=native(env,"text_to_text","text")
    task=historical_text_task(env,row,key)
    task.status,task.finished_at,task.cost_point='success',timezone.now(),7
    task.save(update_fields=['status','finished_at','cost_point'])
    output=GenerateTaskOutput.objects.create(task=task,user=env.user,output_type='text',content=content,sort_order=1)
    GenerateTaskOutput.objects.create(task=task,user=User.objects.create(account='foreign'),output_type='text',content='foreign secret')
    queued=[];hooks.sweep(lambda *args:queued.append(args))
    event=hooks.OpenWebhookDelivery.objects.get()
    payload=json.loads(event.payload)
    assert payload['data']['text_outputs']==[{'content':content}]
    assert payload['data']['outputs']==[] and payload['data']['charged_points']==7
    assert 'foreign secret' not in event.payload and 'private prompt' not in event.payload
    assert platform.get(platform.authenticate(key['secret']),task.task_id)['text_outputs']==payload['data']['text_outputs']
    GenerateTaskOutput.objects.filter(pk=output.pk).update(content='changed after snapshot')
    original=event.payload
    sent=[];monkeypatch.setattr(transport,'post',lambda *args:sent.append(args) or 204)
    hooks.deliver(*queued[0]);event.refresh_from_db()
    assert event.payload==original and verify(secret,sent[0][2],sent[0][1])


@pytest.mark.parametrize("state",['pending','failed','cancelled'])
def test_v2_01_uncommitted_or_failed_task_does_not_expose_text(environment,state):
    env=environment
    task=GenerateTask.objects.create(task_id='V2-TEXT',user=env.user,task_type='text_to_text',status=state)
    GenerateTaskOutput.objects.create(task=task,user=env.user,output_type='text',content='must not be delivered')
    assert platform._text_outputs(task,env.user.pk)==[]


def image_audio_model(env, *, audio=True):
    provider=AiProvider.objects.create(code='volcengine',name='Fixture')
    model=AiModel.objects.create(code='doubao-seedance-2-0',provider=provider,name='Seedance',model_type='video',
        input_types=['text','image',*(['audio'] if audio else [])],output_types=['video'])
    return OpenModelPublication.objects.create(public_id='v2-image-audio',model=model,task_type='image_to_video',
        enabled=True,display_name='Seedance',parameters={},defaults={})


def test_v2_02_image_plus_audio_contract_submits_and_audio_alone_cannot_satisfy_image(environment):
    env=environment;row=image_audio_model(env);path,key=make_app(env,'image/audio')
    rules=env.external.get('/api/open/v1/models/'+row.public_id,headers=auth(key)).json()['file_inputs']
    assert next(role for role in rules['roles'] if role['role']=='reference_audio')['max_count']==3
    assert any('first_frame' in group or 'reference_image' in group for group in rules['required_groups'])
    image=owned_file(env,path,'image');audio=owned_file(env,path,'audio')
    body={'model':row.public_id,'prompt':'animate','input_files':[{'file_id':audio.pk,'role':'reference_audio'}]}
    response=env.external.post('/api/open/v1/generations',json=body,headers=auth(key))
    assert response.status_code==422 and not GenerateTask.objects.exists(),response.text
    body['input_files'].append({'file_id':image.pk,'role':'reference_image'})
    accepted=env.external.post('/api/open/v1/generations',json=body,headers=auth(key))
    assert accepted.status_code==202,accepted.text
    assert {file['role'] for file in accepted.json()['input_files']}=={'reference_image','reference_audio'}


def test_v2_02_model_without_audio_input_type_does_not_advertise_audio(environment):
    env=environment;row=image_audio_model(env,audio=False);_,key=make_app(env,'image only')
    rules=env.external.get('/api/open/v1/models/'+row.public_id,headers=auth(key)).json()['file_inputs']
    assert not any(role['role']=='reference_audio' for role in rules['roles'])


def upload_url(env,path,key,kind):
    file=owned_file(env,path,kind)
    caller=platform.authenticate(key['secret'])
    file.metadata={'source':'open_platform','direct_upload':{'application':str(caller.app_id),
        'key_id':str(caller.key_id),'expires_at':(timezone.now().timestamp()+900),'verified':True}}
    file.save(update_fields=['metadata'])
    claims={'file':file.pk,'application':str(caller.app_id),'user':caller.user_id,'key':str(caller.key_id)}
    token=signing.dumps(claims,key=uploads._key(),salt=uploads.SALT)
    return file,f'http://testserver/api/open/v1/files/{file.pk}/content?token={token}'


@pytest.mark.parametrize('task,kind,field,role',[
    ('video_to_video','video','video','input_video'),
    ('video_to_video','video','videos','reference_video'),
    ('text_to_audio','audio','audio','reference_audio'),
    ('text_to_audio','audio','reference_audio','reference_audio'),
])
def test_v2_03_flat_urls_match_discovery_and_use_owned_uploaded_file(compat,task,kind,field,role):
    env,client,key=compat;row=native(env,task,kind)
    caller=platform.authenticate(key['secret']);path='/api/developers/applications/'+str(caller.app_id)
    file,url=upload_url(env,path,key,kind)
    models=client.get(BASE+'/models',headers=auth(key)).json()['data']
    schema=next(model for model in models if model['model_id'].endswith(row.public_id))['api_schema']['api_schemas'][0]['request_schema']
    body={'prompt':'hello',field:[url] if field.endswith('s') else url}
    assert field in schema['properties'] and Draft202012Validator(schema).is_valid(body)
    response=client.post(BASE+'/hispeed/'+row.public_id,json=body,headers=auth(key))
    assert response.status_code==200,response.text
    result=env.external.get('/api/open/v1/generations/'+response.json()['data']['id'],headers=auth(key)).json()
    assert result['input_files']==[{'file_id':file.pk,'role':role}]


def test_v2_03_schema_requires_a_video_alternative_and_documents_native_files(compat):
    env,client,key=compat;row=native(env,'video_to_video','video')
    model=next(model for model in client.get(BASE+'/models',headers=auth(key)).json()['data'] if model['model_id'].endswith(row.public_id))
    schema=model['api_schema']['api_schemas'][0]['request_schema'];validator=Draft202012Validator(schema)
    assert 'input_files' in schema['properties']
    assert not validator.is_valid({'prompt':'hello','audio':'https://upload.test/audio'})
    assert validator.is_valid({'prompt':'hello','video':'https://upload.test/video'})
    assert validator.is_valid({'prompt':'hello','input_files':[{'file_id':1,'role':'input_video'}]})
    assert not validator.is_valid({'prompt':'hello','input_files':[{'file_id':1,'role':'reference_audio'}]})


def test_v2_03_foreign_app_or_arbitrary_remote_url_never_becomes_input(compat):
    env,client,key=compat;row=native(env,'video_to_video','video')
    other_path,other_key=make_app(env,'foreign')
    _,url=upload_url(env,other_path,other_key,'video')
    for value in (url,'https://remote.example.test/video.mp4'):
        response=client.post(BASE+'/hispeed/'+row.public_id,json={'prompt':'hello','video':value},headers=auth(key))
        assert response.status_code in {404,422} and not GenerateTask.objects.exists()


def ready_rotation(imports, **options):
    env,state,run=imports;run();row=OpenModelPublication.objects.get(public_id='same-model')
    plan=rotation.preview(source_connection_id=row.open_media_connection_id,
        base_url=options.get('base_url','https://supplier.example.test'),api_key='new-fixture-key')
    assert plan['ready'],plan
    return env,state,run,row,plan


@pytest.mark.parametrize('base_url',['https://supplier.example.test','https://replacement.example.test'])
def test_v2_04_rotation_keeps_public_id_model_price_history_and_replays_once(imports,base_url):
    env,state,run,row,plan=ready_rotation(imports,base_url=base_url)
    before=deepcopy(versions.active_snapshot(row));old_id=row.open_media_connection_id
    connection_before=OpenMediaConnection.objects.values().get(pk=old_id)
    assert 'new-fixture-key' not in json.dumps(plan) and 'encrypted_key' not in json.dumps(plan)
    assert OpenMediaConnection.objects.count()==OpenModelPublicationVersion.objects.count()==1
    _,key=make_app(env,'rotation task')
    accepted=env.external.post('/api/open/v1/generations',json={'model':'same-model','prompt':'before'},headers=auth(key))
    assert accepted.status_code==202,accepted.text
    old_task=GenerateTask.objects.get(task_id=accepted.json()['task_id']);old_task_snapshot=deepcopy(old_task.result_summary)
    env.wallet.refresh_from_db();balance=(env.wallet.balance,env.wallet.frozen_balance)
    first=rotation.apply(preview_token=plan['preview_token'],api_key='new-fixture-key',confirmed=True)
    assert first['rotated'][0]['public_id']=='same-model' and first['replayed'] is False
    row.refresh_from_db();assert row.model_id==before['model_id'] and row.open_media_connection_id!=old_id
    assert versions.active_snapshot(row)['pricing_config']==before['pricing_config']
    assert OpenMediaConnection.objects.values().get(pk=old_id)==connection_before
    old_task.refresh_from_db();assert old_task.result_summary==old_task_snapshot
    env.wallet.refresh_from_db();assert (env.wallet.balance,env.wallet.frozen_balance)==balance
    replay=rotation.apply(preview_token=plan['preview_token'],api_key='new-fixture-key',confirmed=True)
    assert replay['replayed'] and OpenModelPublicationVersion.objects.count()==2
    accepted=env.external.post('/api/open/v1/generations',json={'model':'same-model','prompt':'after'},headers=auth(key))
    assert accepted.status_code==202,accepted.text
    task=GenerateTask.objects.get(task_id=accepted.json()['task_id'])
    assert task.result_summary['_provider_job']['route']['open_media_connection_id']==str(row.open_media_connection_id)
    assert run(api_key='new-fixture-key',base_url=base_url)['unchanged']==['same-model']


def test_v2_04_ordinary_import_still_cannot_rotate_another_key(imports):
    _,_,run,row,_=ready_rotation(imports)
    result=run(api_key='new-fixture-key');row.refresh_from_db()
    assert result['blocked'][0]['code']=='source_conflict' and row.active_version==1


@pytest.mark.parametrize('change',['price','contract','unavailable','partial'])
def test_v2_04_changed_target_cannot_receive_credentials_only_rotation(imports,change):
    _,state,run=imports;run();row=OpenModelPublication.objects.get(public_id='same-model')
    if change=='price':state['bundle']['pricing'][0]['channel_groups'][0]['user_price_rmb']='99'
    if change=='contract':state['bundle']['cards'][0]['param_schema']={'count':{'type':'int'}}
    if change=='unavailable':state['bundle']['models']=[]
    if change=='partial':state['bundle']['complete']=False
    if change=='partial':
        with pytest.raises(BusinessException) as error:rotation.preview(source_connection_id=row.open_media_connection_id,base_url='https://supplier.example.test',api_key='new-fixture-key')
        assert error.value.status_code==409
    else:
        plan=rotation.preview(source_connection_id=row.open_media_connection_id,base_url='https://supplier.example.test',api_key='new-fixture-key')
        assert not plan['ready'] and plan['preview_token'] is None
    assert OpenMediaConnection.objects.count()==OpenModelPublicationVersion.objects.count()==1


@pytest.mark.parametrize('change',['wrong_key','unconfirmed','tampered_token','expired','publication_off','connection_off','version'])
def test_v2_04_invalid_or_stale_plan_never_changes_source(imports,monkeypatch,change):
    _,_,_,row,plan=ready_rotation(imports)
    args=dict(preview_token=plan['preview_token'],api_key='new-fixture-key',confirmed=True)
    if change=='wrong_key':args['api_key']='wrong-key'
    if change=='unconfirmed':args['confirmed']=False
    if change=='tampered_token':args['preview_token']+='bad'
    if change=='expired':monkeypatch.setattr(rotation,'TTL_SECONDS',-1)
    if change=='publication_off':OpenModelPublication.objects.filter(pk=row.pk).update(enabled=False)
    if change=='connection_off':OpenMediaConnection.objects.filter(pk=row.open_media_connection_id).update(enabled=False)
    if change=='version':OpenModelPublication.objects.filter(pk=row.pk).update(active_version=2)
    old=row.open_media_connection_id
    with pytest.raises(BusinessException) as error:rotation.apply(**args)
    assert error.value.status_code in {409,422}
    row.refresh_from_db();assert row.open_media_connection_id==old and OpenMediaConnection.objects.count()==1


def test_v2_04_rotation_does_not_undo_admin_or_automatic_stops(imports):
    _,_,run=imports;run();row=OpenModelPublication.objects.get(public_id='same-model')
    row.enabled=False;row.supplier_sync_state={'auto_disabled':True,'connection_id':str(row.open_media_connection_id),'reason':'supplier_removed'}
    row.save(update_fields=['enabled','supplier_sync_state'])
    OpenMediaConnection.objects.filter(pk=row.open_media_connection_id).update(enabled=False)
    plan=rotation.preview(source_connection_id=row.open_media_connection_id,base_url='https://supplier.example.test',api_key='new-fixture-key')
    rotation.apply(preview_token=plan['preview_token'],api_key='new-fixture-key',confirmed=True)
    row.refresh_from_db();connection=OpenMediaConnection.objects.get(pk=row.open_media_connection_id)
    assert not row.enabled and not connection.enabled and row.supplier_sync_state['connection_id']==str(connection.pk)


def test_v2_04_source_listing_and_http_rotation_require_admin_and_never_return_keys(imports,monkeypatch):
    env,_,_,row,plan=ready_rotation(imports)
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from applications.hidata_backend.hidata_common_backend.src.utils.exception import business_exception_handler
    app=FastAPI();app.include_router(admin.router);app.add_exception_handler(BusinessException,business_exception_handler)
    audit=Mock();monkeypatch.setattr(admin,'audit',audit)
    body={'source_connection_id':str(row.open_media_connection_id),'base_url':'https://supplier.example.test','api_key':'new-fixture-key'}
    with TestClient(app) as client:
        assert client.get('/api/admin/open-platform/suppliers/token6688/sources').status_code==401
        assert client.post('/api/admin/open-platform/suppliers/token6688/rotation/preview',json=body).status_code==401
        assert client.post('/api/admin/open-platform/suppliers/token6688/rotation/apply',json={}).status_code==401
        from types import SimpleNamespace
        app.dependency_overrides[admin.ADMIN_REQUIRED.dependency]=lambda:SimpleNamespace(user_id=7)
        response=client.get('/api/admin/open-platform/suppliers/token6688/sources')
        assert response.status_code==200 and 'key_fingerprint' not in response.text and 'encrypted_key' not in response.text
        preview=client.post('/api/admin/open-platform/suppliers/token6688/rotation/preview',json=body)
        assert preview.status_code==200 and 'new-fixture-key' not in preview.text
        response=client.post('/api/admin/open-platform/suppliers/token6688/rotation/apply',json={'preview_token':preview.json()['data']['preview_token'],'api_key':'new-fixture-key','confirmed':True})
        assert response.status_code==200,response.text
        assert 'new-fixture-key' not in response.text+str(audit.call_args)


def test_v2_04_target_contract_is_checked_again_at_confirmation(imports):
    _,state,_,row,plan=ready_rotation(imports)
    state['bundle']['pricing'][0]['channel_groups'][0]['user_price_rmb']='99'
    with pytest.raises(BusinessException) as error:
        rotation.apply(preview_token=plan['preview_token'],api_key='new-fixture-key',confirmed=True)
    assert error.value.status_code==409
    row.refresh_from_db()
    assert row.active_version==1 and OpenMediaConnection.objects.count()==1


def test_v2_04_mid_batch_failure_rolls_back_every_route_and_can_retry(imports,monkeypatch):
    _,state,run=imports
    state['bundle']=bundle(['first-model','second-model']);run()
    row=OpenModelPublication.objects.order_by('public_id').first()
    before=list(OpenModelPublication.objects.order_by('public_id').values())
    plan=rotation.preview(source_connection_id=row.open_media_connection_id,
        base_url='https://supplier.example.test',api_key='new-fixture-key')
    original=rotation.create_connection;created=[]
    def fail_second(**kwargs):
        if created:raise BusinessException('fixture second write failure',503)
        connection=original(**kwargs);created.append(connection.pk);return connection
    monkeypatch.setattr(rotation,'create_connection',fail_second)
    with pytest.raises(BusinessException):
        rotation.apply(preview_token=plan['preview_token'],api_key='new-fixture-key',confirmed=True)
    assert list(OpenModelPublication.objects.order_by('public_id').values())==before
    assert OpenMediaConnection.objects.count()==OpenModelPublicationVersion.objects.count()==2
    monkeypatch.setattr(rotation,'create_connection',original)
    result=rotation.apply(preview_token=plan['preview_token'],api_key='new-fixture-key',confirmed=True)
    assert len(result['rotated'])==2 and not result['replayed']
    assert OpenMediaConnection.objects.count()==OpenModelPublicationVersion.objects.count()==4


def test_v2_04_explicit_subset_does_not_take_over_other_sources_or_unselected_models(imports):
    _,state,run=imports
    state['bundle']=bundle(['first-model','second-model']);run()
    row=OpenModelPublication.objects.get(public_id='first-model')
    state['bundle']=bundle(['other-model']);run(base_url='https://other.example.test',api_key='another-account')
    before=list(OpenModelPublication.objects.exclude(pk=row.pk).order_by('public_id').values())
    for names in (['other-model'],['first-model','other-model'],['first-model','first-model'],[]):
        with pytest.raises(BusinessException):
            rotation.preview(source_connection_id=row.open_media_connection_id,base_url='https://supplier.example.test',
                api_key='new-fixture-key',public_ids=names)
    state['bundle']=bundle(['first-model'])
    plan=rotation.preview(source_connection_id=row.open_media_connection_id,base_url='https://supplier.example.test',
        api_key='new-fixture-key',public_ids=['first-model'])
    result=rotation.apply(preview_token=plan['preview_token'],api_key='new-fixture-key',confirmed=True)
    assert [item['public_id'] for item in result['rotated']]==['first-model']
    assert list(OpenModelPublication.objects.exclude(pk=row.pk).order_by('public_id').values())==before
