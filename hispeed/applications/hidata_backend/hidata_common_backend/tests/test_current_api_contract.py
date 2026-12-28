from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()

from applications.hidata_backend.hidata_canvas_backend.src.model.canvas_model import (  # noqa: E402
    Canvas,
    CanvasAssetLink,
    CanvasRevision,
    CanvasTaskLink,
)
from applications.hidata_backend.hidata_common_backend.src.main import app  # noqa: E402


def test_openapi_exposes_only_current_backend_routes() -> None:
    schema = app.openapi()
    paths = set(schema["paths"])

    assert not any(path.startswith("/hidata_backend_") for path in paths)
    assert {
        "/api/auth/login",
        "/api/ai/models",
        "/api/files",
        "/api/generation/tasks",
        "/api/assets",
        "/api/ark-portrait-assets/upload",
    } <= paths
    assert not any(path.startswith("/api/canvas") for path in paths)
    assert {path for path in paths if path.startswith("/internal/media/")} == {
        "/internal/media/files/resolve",
    }
    assert not any(path.startswith("/internal/generation/") for path in paths)


def test_openapi_uses_only_current_backend_module_tags() -> None:
    schema = app.openapi()
    tags = {
        tag
        for path_item in schema["paths"].values()
        for operation in path_item.values()
        if isinstance(operation, dict)
        for tag in operation.get("tags", [])
    }

    assert tags == {
        "hidata_common_backend模块",
        "HiSpeed Open API",
        "Seedance 2.5",
        "Developer Console",
        "hidata_common_backend联调",
        "hidata_common_backend internal media",
        "项目只读审阅",
        "注册推广",
        "渠道商推广记录",
        "作品广场",
        "workspace-reads",
        "media-composition",
        "素材名称",
        "用户工单",
        "群组管理",
    }


def test_seedance_tag_is_limited_to_v3_tasks_and_separate_from_v1_schema() -> None:
    from applications.hidata_backend.hidata_common_backend.src.controller.open_platform_controller import public_openapi

    base = "/api/v3/contents/generations/tasks"
    methods = {
        (path, verb)
        for path, ops in app.openapi()["paths"].items()
        for verb, operation in ops.items()
        if isinstance(operation, dict) and "Seedance 2.5" in operation.get("tags", [])
    }
    assert methods == {
        (base, "post"), (base, "get"),
        (base + "/{task_id}", "get"), (base + "/{task_id}", "delete"),
    }
    legacy = public_openapi()["paths"]
    assert "/api/open/v1/contents/generations/tasks" in legacy
    assert not any(path.startswith("/api/v3/") for path in legacy)


def test_openapi_does_not_expose_compatibility_schema_names() -> None:
    schemas = app.openapi()["components"]["schemas"]

    assert not any("Compatibility" in name for name in schemas)
    assert {"AuthLoginRequest", "AuthRegisterRequest", "AuthSession"} <= set(schemas)


def test_canvas_models_use_explicit_canvas_schema() -> None:
    assert {
        Canvas._meta.db_table,
        CanvasRevision._meta.db_table,
        CanvasTaskLink._meta.db_table,
        CanvasAssetLink._meta.db_table,
    } == {
        '"hidata_canvas"."canvases"',
        '"hidata_canvas"."canvas_revisions"',
        '"hidata_canvas"."canvas_task_links"',
        '"hidata_canvas"."canvas_asset_links"',
    }
