from applications.hidata_backend.hidata_canvas_backend.src.client.storage_function_client import (
    StorageFunctionClient,
)
from applications.hidata_backend.hidata_canvas_backend.src.config.settings import (
    settings,
)


def test_mock_upload_session_contains_no_file_body(monkeypatch) -> None:
    monkeypatch.setattr(settings, "OSS_TRANSFER_MOCK_ENABLED", True)
    result = StorageFunctionClient().invoke(
        "issue_upload",
        {
            "request_id": "canvas-test",
            "filename": "reference.png",
            "content_type": "image/png",
            "content_length": 1024,
            "object_key": "canvas/mock/canvas-test.png",
        },
    )

    assert result["transfer"] == "browser-direct-to-oss"
    assert result["required_headers"]["Content-Length"] == "1024"
    assert "body" not in result
    assert "content" not in result

    verified = StorageFunctionClient().invoke(
        "verify_upload",
        {"object_key": "canvas/mock/canvas-test.png", "content_length": 1024},
    )
    assert verified["status"] == "completed"
    assert verified["content_length"] == 1024
