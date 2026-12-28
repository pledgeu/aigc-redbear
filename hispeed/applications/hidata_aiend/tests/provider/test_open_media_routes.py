"""The explicit router set keeps every internal media action behind service auth."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from applications.hidata_aiend.src.controller import open_media_controller as media, open_runtime_controller as runtime
from applications.hidata_aiend.src.controller.open_media_routes import router
from applications.hidata_aiend.src.utils.exception import BusinessException, business_exception_handler


def test_runtime_actions_registered_once_and_protected():
    app = FastAPI()
    app.include_router(router)
    app.add_exception_handler(BusinessException, business_exception_handler)
    expected = {"probe", "job", "chat/stream", "upload", "catalog", "estimate"}
    paths = [r.path for child in (media.router, runtime.router) for r in child.routes]
    assert sorted(paths) == sorted("/internal/open-media/" + name for name in expected)
    assert not app.openapi()["paths"]
    with TestClient(app) as client:
        for path in paths:
            assert client.post(path, json={}).status_code == 403
