"""Initialize an empty application database or upgrade its known v1 schema."""

import importlib
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
BACKEND = ROOT / "applications" / "hidata_backend"
SCHEMAS = ("hidata_common", "hidata_ai", "hidata_canvas")
AI_TABLES = (
    "ai_providers", "ai_models", "generate_tasks", "generate_task_outputs",
    "ark_provider_accounts", "ark_asset_groups", "ark_portrait_assets", "ark_portrait_asset_grants",
)
VERSION = 2


def load_models():
    from django.apps import apps

    for domain in ("common", "canvas"):
        folder = BACKEND / f"hidata_{domain}_backend" / "src" / "model"
        if not folder.is_dir():
            raise RuntimeError(f"Missing model directory: {folder}")
        for path in sorted(folder.glob("*_model.py")):
            importlib.import_module(".".join(path.relative_to(ROOT).with_suffix("").parts))
    return [
        model
        for label in ("hidata", "hidata_canvas")
        for model in apps.all_models[label].values()
    ]


def verify_models(cursor, connection, models):
    for model in models:
        table = connection.ops.quote_name(model._meta.db_table)
        cursor.execute(f"SELECT * FROM {table} LIMIT 0")
        missing = {field.column for field in model._meta.local_fields} - {
            column.name for column in cursor.description
        }
        if missing:
            raise RuntimeError(f"{table} missing columns {sorted(missing)}. Review migrations.")


def create_tables(connection, cursor, models):
    for schema in SCHEMAS:
        cursor.execute(f'CREATE SCHEMA "{schema}"')
    cursor.execute("SET LOCAL search_path = hidata_common, hidata_ai, public")
    # Keep all unqualified tables together until deferred FKs have been created.
    with connection.schema_editor() as editor:
        for model in models:
            managed = model._meta.managed
            try:
                # The app manages several tables outside Django migrations.
                # The ORM still declares their indexes, which Django otherwise skips.
                model._meta.managed = True
                editor.create_model(model)
            finally:
                model._meta.managed = managed
    for table in AI_TABLES:
        cursor.execute(f'ALTER TABLE hidata_common."{table}" SET SCHEMA hidata_ai')
    cursor.execute(Path(__file__).with_name("constraints.sql").read_text(encoding="utf-8"))


def seed():
    from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import (
        GENERATION_PRICING_POLICY,
    )
    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
        Plan, UserPointAccount, UserSubscription,
    )
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import User, UserProfile
    from applications.hidata_backend.hidata_common_backend.src.utils.admin_access import ADMIN_ACCOUNTS
    from applications.hidata_backend.hidata_common_backend.src.utils.encryption_util import generate_password_hash

    plan = Plan.objects.create(code="free", name="免费套餐", monthly_points=0, price_amount=0)
    SystemConfig.objects.create(
        config_key="generation_pricing_policy", config_value=GENERATION_PRICING_POLICY,
        description="初始计价配置，启用模型前请核对费率",
    )
    account = os.getenv("APP_ADMIN_ACCOUNT", "").strip()
    password = os.getenv("APP_ADMIN_PASSWORD", "")
    if not account and not password:
        return
    if not re.fullmatch(r"[a-zA-Z0-9_.@-]{3,100}", account) or account not in ADMIN_ACCOUNTS:
        raise RuntimeError("Set APP_ADMIN_ACCOUNT and include it in ADMIN_ALLOWED_ACCOUNTS.")
    if len(password.strip()) < 12 or len(password) > 128:
        raise RuntimeError("Set APP_ADMIN_PASSWORD to a unique 12–128 character password.")
    user = User.objects.create(
        account=account, password_hash=generate_password_hash(password),
        username="管理员", role="super_admin", status=1,
    )
    UserProfile.objects.create(user=user)
    UserPointAccount.objects.create(user=user)
    UserSubscription.objects.create(user=user, plan=plan)


def align_schema(cursor):
    """Apply only our local, atomic v1-to-v2 DDL. Never replay a database dump."""
    cursor.execute(Path(__file__).with_name("align_v2.sql").read_text(encoding="utf-8"))


def initialize_catalog():
    """Retire legacy routes without breaking task references or copying credentials."""
    from django.utils import timezone
    from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
    from applications.hidata_backend.hidata_common_backend.src.service.hispeed_catalog_sync import lock_provider

    provider, _ = lock_provider()
    now = timezone.now()
    AiProvider.objects.filter(status=1).exclude(pk=provider.pk).update(status=3, updated_at=now)
    # Unbound models were also selectable in the original catalog.
    AiModel.objects.filter(status=1).exclude(provider=provider).update(status=3, updated_at=now)
    SystemConfig.objects.filter(
        status=1, config_key__startswith="model_provider_route.",
    ).update(status=0, updated_at=now)


def initialize():
    # Require the dedicated application configuration. Do not discover local .env files.
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    os.environ["DJANGO_SETTINGS_MODULE"] = "applications.hidata_backend.hidata_common_backend.src.config.settings"
    from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
    setup_django()
    from django.db import connection, transaction

    config = connection.settings_dict
    if config["NAME"] != "app" or not config["HOST"] or not config["USER"]:
        raise RuntimeError("Require DATABASE_NAME=app and explicit DATABASE_USER and DATABASE_HOST.")
    models = load_models()
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), current_setting('server_version_num')::int")
        name, version = cursor.fetchone()
        if name != "app" or version < 150000:
            raise RuntimeError("Require the dedicated app database on PostgreSQL 15+.")
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext('app.bootstrap'))")
        cursor.execute("SELECT to_regclass('hidata_common.app_schema_version')")
        if cursor.fetchone()[0]:
            cursor.execute("SELECT version FROM hidata_common.app_schema_version")
            version_rows = cursor.fetchall()
            if version_rows == [(1,)]:
                align_schema(cursor)
                print("Upgraded the existing application schema to v2.")
            elif version_rows != [(VERSION,)]:
                raise RuntimeError("Unexpected schema version. Review migrations.")
            else:
                print("Application schema already initialized. Checking the selected model catalog.")
            verify_models(cursor, connection, models)
            initialize_catalog()
            return
        cursor.execute("""
            SELECT EXISTS (
                SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE left(n.nspname, 3) <> 'pg_' AND n.nspname <> 'information_schema'
                AND c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
            )
        """)
        if cursor.fetchone()[0]:
            raise RuntimeError("Application initialization requires an empty database. Refusing existing objects.")
        create_tables(connection, cursor, models)
        cursor.execute("CREATE TABLE hidata_common.app_schema_version (version integer PRIMARY KEY)")
        cursor.execute("INSERT INTO hidata_common.app_schema_version VALUES (1)")
        align_schema(cursor)
        verify_models(cursor, connection, models)
        seed()
        initialize_catalog()
    print(f"Initialized application schema v{VERSION}, free plan, pricing policy and configured model provider.")


if __name__ == "__main__":
    initialize()
