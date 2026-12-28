import importlib


def test_canvas_backend_entrypoint_imports_in_development_runtime() -> None:
    module = importlib.import_module(
        "applications.hidata_backend.hidata_canvas_backend.src.main"
    )

    assert module.app.title == "Canvas Backend"


def test_canvas_backend_registers_request_logging_middleware() -> None:
    module = importlib.import_module(
        "applications.hidata_backend.hidata_canvas_backend.src.main"
    )

    middleware_names = {
        middleware.cls.__name__ for middleware in module.app.user_middleware
    }
    assert "RequestLoggingMiddleware" in middleware_names
