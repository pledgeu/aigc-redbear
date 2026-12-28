from types import SimpleNamespace
from unittest.mock import Mock, patch
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_common_backend.src.controller.frontend_workspace_controller import frontend_workspace_router, FrontendWorkspaceService
from applications.hidata_backend.hidata_common_backend.src.controller.assets_controller import assets_router, AssetService
from applications.hidata_backend.hidata_common_backend.src.schema.assets_schema import AssetLibraryBatchRequest
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import get_current_user_id
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

@pytest.fixture
def app():
    value = FastAPI(); value.include_router(frontend_workspace_router); value.include_router(assets_router)
    return value

def test_reads_require_login(app):
    with TestClient(app) as client:
        assert client.get('/api/assets/library').status_code == 401
        assert client.get('/api/generation/usage').status_code == 401

def test_usage_forwards_authenticated_owner_and_filters(app):
    app.dependency_overrides[get_current_user_id] = lambda: 42
    with patch.object(FrontendWorkspaceService, 'usage', return_value={'records':[], 'total':0}) as call, TestClient(app) as client:
        response = client.get('/api/generation/usage?page=2&page_size=10&kind=video&model=test&days=7')
        assert response.status_code == 200 and response.json()['data']['records'] == []
        call.assert_called_once_with(42,page=2,page_size=10,kind='video',model='test',days=7)
        assert client.get('/api/generation/usage?page=0').status_code == 422

def test_pricing_returns_the_canonical_policy(app):
    app.dependency_overrides[get_current_user_id] = lambda: 42
    with patch.object(FrontendWorkspaceService, 'pricing_policy', return_value={'points_per_cny':100}) as call, TestClient(app) as client:
        assert client.get('/api/generation/pricing-policy').json()['data'] == {'points_per_cny':100}
        call.assert_called_once_with(42)

def test_library_static_route_and_explicit_file_ids(app):
    app.dependency_overrides[get_current_user_id] = lambda: 42
    with patch.object(AssetService,'list_library_files',return_value={'records':[{'id':9,'file_id':9}],'total':1}) as call, patch.object(AssetService,'update_library_files',return_value={'updated':1}) as update, TestClient(app) as client:
        response=client.get('/api/assets/library?favorite=true')
        assert response.status_code == 200 and response.json()['data']['records'][0]['file_id'] == 9
        assert call.call_args.kwargs['favorite'] is True
        assert client.patch('/api/assets/batch',json={'ids':[9],'action':'archive'}).status_code == 422
        assert client.patch('/api/assets/batch',json={'file_ids':[9,10],'action':'rename','name':'x'}).status_code == 422
        assert client.patch('/api/assets/batch',json={'file_ids':[9,9],'action':'favorite'}).status_code == 200
        assert update.call_args.args[1].file_ids == [9]

def test_batch_rejects_partial_ownership_before_any_write():
    from applications.hidata_backend.hidata_common_backend.src.service import assets_service
    record=SimpleNamespace(metadata={},save=Mock())
    manager=Mock(); manager.select_for_update.return_value.filter.return_value.order_by.return_value=[record]
    request=AssetLibraryBatchRequest(file_ids=[9,10],action='archive')
    with patch.object(AssetService,'_validate_active_user'), patch.object(assets_service.File,'objects',manager):
        with pytest.raises(BusinessException): AssetService.update_library_files.__wrapped__(42,request)
    record.save.assert_not_called()
