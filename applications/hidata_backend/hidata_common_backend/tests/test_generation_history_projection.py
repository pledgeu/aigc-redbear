"""The list presenter and SQL projection must evolve together."""
from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()
from applications.hidata_backend.hidata_common_backend.src.mapper.generation_mapper import GenerationMapper  # noqa: E402
from applications.hidata_backend.hidata_common_backend.src.schema.generation_schema import GenerateTaskListItemSchema  # noqa: E402


def test_generation_history_is_owner_scoped_stable_and_excludes_snapshots():
    query = GenerationMapper.list_user_tasks(user_id=17, offset=20, limit=20).query
    sql, parameters = query.sql_with_params()
    fields = set(GenerateTaskListItemSchema.model_fields) - {"model_code", "model_name"}
    for field in fields:
        assert f'"{field}"' in sql
    for private in ("pricing_config", "ai_providers", "params", "input_files", "result_summary", "pricing_snapshot"):
        assert private not in sql
    assert parameters == (17,) and '"user_id"' in sql
    assert query.order_by == ("-created_at", "-id")
    assert (query.low_mark, query.high_mark) == (20, 40)
