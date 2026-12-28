from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
MANUAL_SQL_ROOT = REPOSITORY_ROOT / "lab/postgresql/manual"
PRODUCTION_SOURCE_ROOTS = [
    REPOSITORY_ROOT / "applications/hidata_backend/hidata_common_backend/src",
    REPOSITORY_ROOT / "applications/hidata_backend/hidata_canvas_backend/src",
    REPOSITORY_ROOT / "applications/hidata_backend/hidata_manage_backend/src",
]


def test_common_public_contract_uses_task_id() -> None:
    contract_paths = [
        REPOSITORY_ROOT
        / "applications/hidata_backend/hidata_common_backend/src/controller/generation_controller.py",
        REPOSITORY_ROOT
        / "applications/hidata_backend/hidata_common_backend/src/schema/generation_schema.py",
        REPOSITORY_ROOT
        / "applications/hidata_backend/hidata_common_backend/src/schema/assets_schema.py",
        REPOSITORY_ROOT
        / "applications/hidata_backend/hidata_common_backend/src/service/generation_service.py",
    ]

    for path in contract_paths:
        source = path.read_text(encoding="utf-8")
        assert "task_no" not in source, path
        assert "task_id" in source, path


def test_common_frontend_prefers_canonical_id_without_losing_historical_metadata() -> None:
    # Previously-open clients and persisted transaction metadata still contain
    # legacy aliases. Rejecting every occurrence broke this compatibility seam.
    src = REPOSITORY_ROOT / "applications/hidata_frontend/hidata_common_frontend/src"
    display = (src / "entities/payment/points-display.ts").read_text()
    assert "item?.task_id || item?.task_no" in display
    for panel in ("features/creator-home/CreatorPointsPanel.vue", "pages/payment/ui/PointsActivity.vue"):
        source = (src / panel).read_text()
        assert "entities/payment/points-display" in source, panel
        assert "taskNumber(item.metadata)" in source, panel


def test_legacy_aliases_cannot_return_as_orm_task_columns() -> None:
    # Compatibility adapters may expose aliases of task.task_id; storage must
    # remain canonical and may never recreate the retired database column.
    for source_root in PRODUCTION_SOURCE_ROOTS:
        for path in (source_root / "model").glob("*.py"):
            source = path.read_text(encoding="utf-8")
            assert 'db_column="task_no"' not in source, path
            assert "db_column='task_no'" not in source, path
            assert "task_no = models." not in source, path
            assert "taskNo = models." not in source, path


def test_generate_task_model_uses_migrated_task_id_column_only() -> None:
    model_source = (
        REPOSITORY_ROOT
        / "applications/hidata_backend/hidata_common_backend/src/model/generation_model.py"
    ).read_text(encoding="utf-8")

    assert "task_id = models.CharField" in model_source
    assert 'db_column="task_id"' in model_source
    assert "GENERATION_TASK_ID_DB_COLUMN" not in model_source
    assert "task_no" not in model_source


def test_phase_16_migration_changes_only_public_identifier_names() -> None:
    migration = (MANUAL_SQL_ROOT / "phase_16_common_task_id_migrate.sql").read_text(
        encoding="utf-8"
    )
    normalized = migration.lower()

    assert "rename column task_no to task_id" in normalized
    assert "rename constraint" in normalized
    assert "generate_tasks.id" in migration
    assert "\nupdate " not in normalized
    assert "\ndelete from " not in normalized
    assert "\ninsert into " not in normalized
    assert "alter column" not in normalized
    assert "drop column" not in normalized


def test_phase_16_verifies_public_and_internal_identity_shapes() -> None:
    verification = (MANUAL_SQL_ROOT / "phase_16_common_task_id_verify.sql").read_text(
        encoding="utf-8"
    )

    for check_name in (
        "public_task_id_shape",
        "internal_primary_key_shape",
        "numeric_fk_column_shapes",
        "orphan_generate_task_outputs",
        "orphan_generation_outbox",
        "orphan_user_assets",
    ):
        assert check_name in verification


def test_phase_17_fk_migration_is_rename_only_and_complete() -> None:
    migration = (MANUAL_SQL_ROOT / "phase_17_generation_task_fk_migrate.sql").read_text(
        encoding="utf-8"
    )
    verification = (
        MANUAL_SQL_ROOT / "phase_17_generation_task_fk_verify.sql"
    ).read_text(encoding="utf-8")
    normalized = migration.lower()

    for table_name in (
        "generate_task_outputs",
        "generation_outbox",
        "user_assets",
        "canvas_task_links",
    ):
        assert table_name in migration
        assert table_name in verification

    assert "rename column task_id to generation_task_pk" in normalized
    assert "rename constraint" in normalized
    assert "alter index" in normalized
    assert "canonical_generation_task_indexes_present" in verification
    assert "canonical_generation_task_constraints_present" in verification
    assert "\nupdate " not in normalized
    assert "\ndelete from " not in normalized
    assert "\ninsert into " not in normalized
    assert "drop column" not in normalized


def test_generation_task_fk_columns_are_canonical_after_cutover() -> None:
    expected_model_sources = {
        "applications/hidata_backend/hidata_common_backend/src/model/generation_model.py": 2,
        "applications/hidata_backend/hidata_canvas_backend/src/model/canvas_model.py": 1,
    }

    for relative_path, expected_count in expected_model_sources.items():
        source = (REPOSITORY_ROOT / relative_path).read_text(encoding="utf-8")
        assert source.count('db_column="generation_task_pk"') == expected_count
        assert "GENERATION_TASK_FK_DB_COLUMN" not in source
        assert "generation_task_fk_db_column" not in source


def test_generation_task_fk_transition_setting_was_removed() -> None:
    checked_paths = [
        REPOSITORY_ROOT
        / "applications/hidata_backend/hidata_common_backend/src/config/settings.py",
        REPOSITORY_ROOT
        / "applications/hidata_backend/hidata_canvas_backend/src/config/settings.py",
        REPOSITORY_ROOT
        / "applications/hidata_backend/hidata_common_backend/.env.example",
        REPOSITORY_ROOT
        / "applications/hidata_backend/hidata_canvas_backend/.env.example",
    ]

    for path in checked_paths:
        source = path.read_text(encoding="utf-8")
        assert "GENERATION_TASK_FK_DB_COLUMN" not in source, path
