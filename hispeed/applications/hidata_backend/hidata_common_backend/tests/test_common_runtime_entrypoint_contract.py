import importlib


def test_common_backend_entrypoint_imports_in_development_runtime() -> None:
    module = importlib.import_module(
        "applications.hidata_backend.hidata_common_backend.src.main"
    )

    assert module.app.title == "Common Backend"
