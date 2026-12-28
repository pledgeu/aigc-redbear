from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[4]


def test_manage_public_contracts_use_task_id() -> None:
    paths = [
        "applications/hidata_backend/hidata_manage_backend/src/controller/content_controller.py",
        "applications/hidata_backend/hidata_manage_backend/src/controller/logs_controller.py",
        "applications/hidata_backend/hidata_manage_backend/src/service/content_service.py",
        "applications/hidata_backend/hidata_manage_backend/src/service/log_service.py",
    ]

    for relative_path in paths:
        source = (REPOSITORY_ROOT / relative_path).read_text(encoding="utf-8")
        assert "task_no" not in source, relative_path
        assert "task_id" in source, relative_path


def test_public_task_paths_use_task_id() -> None:
    from applications.hidata_backend.hidata_manage_backend.src.main import app

    route_paths = set()
    for route in app.routes:
        if hasattr(route, "original_router"):
            route_paths.update(
                getattr(child, "path", "") for child in route.original_router.routes
            )
        else:
            route_paths.add(getattr(route, "path", ""))
    assert "/api/admin/logs/tasks/{task_id}" in route_paths
    assert "/api/admin/content/{task_id}" in route_paths
    assert "/api/admin/content/{task_id}/visibility" in route_paths
    assert "/api/admin/users/{user_id}" in route_paths
    assert "/api/admin/users/{user_id}/password" in route_paths
    assert "/api/admin/billing/payments/{payment_no}/reconcile" in route_paths
