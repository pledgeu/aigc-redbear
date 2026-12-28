"""Exercise the internal HTTP boundary and the provider wire contract without a paid call."""
import base64
import io
import json

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import ValidationError

from applications.hidata_aiend.src.controller import open_image_controller as controller
from applications.hidata_aiend.src.utils.exception import BusinessException, business_exception_handler
from applications.hidata_backend.shared.providers.open_image_protocol import ImageConnectionSnapshot


def png_result():
    out = io.BytesIO()
    Image.new("RGB", (2, 2), "blue").save(out, "PNG")
    return base64.b64encode(out.getvalue()).decode()


@pytest.fixture
def wire(monkeypatch):
    app = FastAPI()
    app.add_exception_handler(BusinessException, business_exception_handler)
    app.include_router(controller.router)
    frontend = TestClient(app)
    client_class = httpx.Client
    monkeypatch.setenv("AIEND_INTERNAL_SERVICE_SECRET", "test-internal-only")
    monkeypatch.setenv("HIDATA_OPEN_IMAGE_KEY_LEFT", "test-left-key")
    monkeypatch.setattr(controller._dns_resolver, "resolve", lambda *a, **k: ["8.8.8.8"])
    def install(handler):
        transport = httpx.MockTransport(handler)
        monkeypatch.setattr(controller.httpx, "Client", lambda **kw: client_class(transport=transport, **kw))
    conf = {"base_url":"https://models.example.com/v1", "upstream_model":"paint-a",
            "secret_ref":"HIDATA_OPEN_IMAGE_KEY_LEFT"}
    headers = {"X-Service-Secret":"test-internal-only"}
    return frontend, install, conf, headers


def test_two_connections_use_distinct_hosts_models_and_credentials(wire, monkeypatch):
    api, install, first, headers = wire
    key = Fernet.generate_key()
    monkeypatch.setenv("HIDATA_OPEN_IMAGE_MASTER_KEY", key.decode())
    second = {"base_url":"https://second.example.com/compatible/v1", "upstream_model":"painter/b",
              "encrypted_key":Fernet(key).encrypt(b"test-right-key").decode()}
    seen = []
    def upstream(request):
        seen.append((request.method, request.headers["host"], request.url.path,
                     request.extensions["sni_hostname"], request.headers["authorization"]))
        if request.method == "GET":
            return httpx.Response(200, json={"data":[{"id":"paint-a"},{"id":"painter/b"}]})
        payload = json.loads(request.content)
        assert payload == {"model": "paint-a" if request.headers["host"]=="models.example.com" else "painter/b",
                           "prompt":"test prompt","n":1,"size":"1024x1024","quality":"high"}
        return httpx.Response(200, json={"data":[{"b64_json":png_result(),"private_note":"internal"}]})
    install(upstream)
    for conf, host, token, prefix in ((first,"models.example.com","test-left-key","/v1"),
                                     (second,"second.example.com","test-right-key","/compatible/v1")):
        response = api.post("/internal/open-image/probe", json={"connection":conf}, headers=headers)
        assert response.json()["data"]=={"ok":True,"model_found":True}
        response = api.post("/internal/open-image/generate", json={"connection":conf,"prompt":"test prompt","quality":"high"}, headers=headers)
        assert response.json()["data"] == {"images":[{"b64_json":png_result(),"verified_image_format":"png"}]}
        assert seen[-2:]==[("GET",host,prefix+"/models",host,"Bearer "+token),("POST",host,prefix+"/images/generations",host,"Bearer "+token)]


def test_private_boundary_and_dns_guard(wire, monkeypatch):
    api, install, conf, headers = wire
    calls = []
    install(lambda req: calls.append(req))
    assert api.post("/internal/open-image/generate", json={"connection":conf,"prompt":"hello"}).status_code == 403
    monkeypatch.setattr(controller._dns_resolver,"resolve",lambda *a,**k:["10.0.0.2"])
    assert api.post("/internal/open-image/probe",json={"connection":conf},headers=headers).status_code == 422
    assert calls==[]
    for overrides in ({"base_url":"http://models.example.com/v1"},{"base_url":"https://u:p@models.example.com"},
                      {"secret_ref":"AIEND_INTERNAL_SERVICE_SECRET"},{"base_url":"https://127.0.0.1/v1"},
                      {"encrypted_key":"dup"}):
        with pytest.raises(ValidationError):
            ImageConnectionSnapshot(**(conf|overrides))


@pytest.mark.parametrize("code", ["dns_timeout", "dns_busy", "dns_unavailable"])
def test_image_dns_errors_are_rejected_before_credentials_or_generation(wire, monkeypatch, code):
    from applications.shared.isolated_dns import DNSLookupError
    api, install, conf, headers = wire
    calls = []
    install(lambda request: calls.append(request))
    def reject(*args, **kwargs): raise DNSLookupError(code)
    monkeypatch.setattr(controller._dns_resolver, "resolve", reject)
    response = api.post("/internal/open-image/generate", json={"connection":conf,"prompt":"hello"}, headers=headers)
    assert response.status_code == 503 and response.json()["data"]["submission_rejected"]
    assert calls == [] and "test-left-key" not in response.text


def test_image_dns_metrics_are_internal_only(wire):
    api, _, _, headers = wire
    assert api.get("/internal/open-image/resolver-status").status_code == 403
    response=api.get("/internal/open-image/resolver-status",headers=headers)
    assert response.status_code==200 and response.json()["data"]["maximum"]==4
    assert "active" in response.json()["data"] and "test-left-key" not in response.text


@pytest.mark.parametrize("case",["redirect","failure","timeout","bad_result"])
def test_uncertain_post_is_not_marked_rejected_and_no_private_error_text(wire, case):
    api, install, conf, headers = wire
    calls = []
    def reply(req):
        calls.append(req)
        if case=="timeout":
            raise httpx.ReadTimeout("secret-upstream-body")
        if case=="redirect":
            return httpx.Response(307,headers={"Location":"https://other.example.com"})
        if case=="failure":
            return httpx.Response(500,text="secret-upstream-body")
        return httpx.Response(200,json={"data":[]})
    install(reply)
    res=api.post("/internal/open-image/generate",json={"connection":conf,"prompt":"hello"},headers=headers)
    assert res.status_code==502 and len(calls)==1
    assert not (res.json().get("data") or {}).get("submission_rejected")
    assert "secret-upstream-body" not in res.text and "test-left-key" not in res.text


def test_probe_absent_model_and_rejected_http(wire):
    api, install, conf, headers = wire
    install(lambda req:httpx.Response(200,json={"data":[{"id":"other"}]}))
    assert api.post("/internal/open-image/probe",json={"connection":conf},headers=headers).status_code==422
    install(lambda req:httpx.Response(429,text="secret details"))
    res=api.post("/internal/open-image/generate",json={"connection":conf,"prompt":"hello"},headers=headers)
    assert res.status_code==429 and res.json()["data"]["submission_rejected"]
    assert "secret details" not in res.text


@pytest.mark.parametrize('host,model', [
    ('api.openai.com', 'dall-e-2'), ('api.openai.com', 'dall-e-3'),
    ('api.openai.com', 'gpt-image-1'), ('api.openai.com', 'gpt-image-2'),
    ('strict.example.com', 'gpt-image-2'), ('strict.example.com', 'custom/paint'),
])
def test_default_generation_wire_payload(wire, host, model):
    api, install, connection, headers = wire
    connection = {**connection, 'base_url': f'https://{host}/v1', 'upstream_model': model}
    expected = {'model': model, 'prompt': 'A cup', 'size': '1024x1024', 'n': 1}
    seen = []

    def upstream(request):
        assert request.url.path == '/v1/images/generations'
        seen.append(json.loads(request.content))
        if seen[-1] != expected:
            return httpx.Response(422, json={'error': {'code': 'unsupported_image_parameter'}})
        return httpx.Response(200, json={'data': [{'b64_json': png_result()}]})

    install(upstream)
    for options in ({}, {'quality': None}):
        response = api.post('/internal/open-image/generate', headers=headers, json={
            'connection': connection, 'prompt': 'A cup', **options,
        })
        assert response.status_code == 200
    assert seen == [expected, expected]
