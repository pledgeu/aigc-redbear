import os

os.environ.setdefault("INTEGRATION_MOCK_ENABLED", "true")
os.environ.setdefault("OSS_TRANSFER_MOCK_ENABLED", "true")

from fastapi.testclient import TestClient  # noqa: E402

from applications.hidata_backend.hidata_canvas_backend.src.main import app  # noqa: E402


def test_canvas_backend_owns_one_canvas_api() -> None:
    paths = set(app.openapi()["paths"])

    assert "/api/canvas" in paths
    assert "/api/canvas/{canvas_id}" in paths
    assert "/api/canvas/{canvas_id}/view" in paths
    assert "/api/canvas/run-node" in paths
    assert "/api/canvas/tasks/{task_id}" in paths
    assert "/api/canvas/uploads/issue" in paths
    assert "/api/canvas/uploads/confirm" in paths
    assert "/api/canvas/integration/status" in paths
    assert "/api/canvas/canvases" not in paths
    assert "/api/canvas/workflows" not in paths
    assert not any("workflow" in path.lower() for path in paths)
    assert not any(path.startswith("/api/auth") for path in paths)


def test_canvas_openapi_uses_one_module_tag() -> None:
    tags = {
        tag
        for path_item in app.openapi()["paths"].values()
        for operation in path_item.values()
        if isinstance(operation, dict)
        for tag in operation.get("tags", [])
    }

    assert tags == {"hidata_canvas_backend模块"}


def test_canvas_integration_contract_is_control_plane_only() -> None:
    operation = app.openapi()["paths"]["/api/canvas/integration/mock/roundtrip"]["post"]
    request_schema = operation["requestBody"]["content"]["application/json"]["schema"]

    assert "multipart/form-data" not in operation["requestBody"]["content"]
    assert request_schema["$ref"].endswith("IntegrationRoundtripRequest")


def test_canvas_upload_contract_never_accepts_file_bytes() -> None:
    paths = app.openapi()["paths"]
    for path in ("/api/canvas/uploads/issue", "/api/canvas/uploads/confirm"):
        content = paths[path]["post"]["requestBody"]["content"]
        assert "application/json" in content
        assert "multipart/form-data" not in content


def test_cookie_authenticated_writes_require_csrf() -> None:
    client = TestClient(app)
    client.cookies.set("access_token", "not-decoded-by-middleware")
    response = client.post(
        "/api/canvas/uploads/issue",
        json={
            "filename": "reference.png",
            "content_type": "image/png",
            "content_length": 1024,
        },
    )

    assert response.status_code == 403
    assert response.json()["message"] == "CSRF 校验失败"
    response = client.patch(
        "/api/canvas/21/view",
        json={"revision": 1, "title": "new", "viewport": {"zoom": 1}, "selected_node_id": None},
    )
    assert response.status_code == 403
    assert response.json()["message"] == "CSRF 校验失败"
