import importlib


def test_aiend_entrypoint_imports_without_eager_provider_sdk_imports() -> None:
    module = importlib.import_module("applications.hidata_aiend.src.main")

    assert module.app.title == "AI Service"


def test_aiend_registers_request_logging_middleware() -> None:
    module = importlib.import_module("applications.hidata_aiend.src.main")

    assert any(
        middleware.cls.__name__ == "RequestLoggingMiddleware"
        for middleware in module.app.user_middleware
    )
