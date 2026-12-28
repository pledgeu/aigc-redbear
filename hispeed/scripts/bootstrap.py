"""Create a new, empty standalone database; never migrate an existing HiData DB."""
import importlib
import json
import os
from pathlib import Path


CATALOG_TABLES = (
    "ai_providers", "ai_models", "open_image_connections", "open_media_connections",
    "open_model_publications", "open_model_publication_versions", "system_configs",
)


def read_catalog(path):
    payload = json.loads(path.read_text())
    if not isinstance(payload, dict) or set(payload) - set(CATALOG_TABLES):
        raise ValueError("Only model and pricing configuration can be bootstrapped")
    if any(row.get("config_key") != "generation_pricing_policy" for row in payload.get("system_configs", [])):
        raise ValueError("Unexpected system configuration in catalog")
    return payload


def ensure_registration_plan():
    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import Plan
    Plan.objects.get_or_create(code="free", defaults={
        "name": "免费套餐", "monthly_points": 0, "price_amount": 0, "status": 1,
    })


def initialize():
    from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
    setup_django()
    from django.apps import apps
    from django.db import connection, transaction
    from django.contrib.auth.hashers import make_password
    from django.core.management.color import no_style
    root = Path(__file__).resolve().parents[1]
    package = "applications.hidata_backend.hidata_common_backend.src.model"
    for path in sorted((root / "applications/hidata_backend/hidata_common_backend/src/model").glob("*.py")):
        importlib.import_module(f"{package}.{path.stem}")
    models = list(apps.all_models["hidata"].values())
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass('public.hispeed_schema_version')")
        initialized = cursor.fetchone()[0] is not None
        if initialized:
            cursor.execute("SELECT version FROM public.hispeed_schema_version")
            if cursor.fetchone() != (1,):
                raise RuntimeError("Unsupported HiSpeed schema version; use a reviewed migration")
            ensure_registration_plan()
            print("HiSpeed database already initialized; existing accounts and balances retained")
            return
        cursor.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema NOT IN ('pg_catalog','information_schema')")
        if cursor.fetchone()[0]:
            raise RuntimeError("Bootstrap requires an EMPTY dedicated database; refusing existing tables")
    # All foreign-key targets are created before deferred SQL is executed.
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("CREATE SCHEMA IF NOT EXISTS hidata_common")
            cursor.execute("CREATE SCHEMA IF NOT EXISTS hidata_ai")
        with connection.schema_editor() as editor:
            for model in models:
                editor.create_model(model)
        catalog = root / "database/catalog.private.json"
        if catalog.exists():
            payload = read_catalog(catalog)
            by_table = {m._meta.db_table: m for m in models}
            for table in CATALOG_TABLES:
                model = by_table[table]
                for record in payload.get(table, []):
                    # The snapshot is configuration only, never customer identities or tasks.
                    model.objects.create(**record)
            with connection.cursor() as cursor:
                for statement in connection.ops.sequence_reset_sql(no_style(), models):
                    cursor.execute(statement)
        from applications.hidata_backend.hidata_common_backend.src.model.users_model import User, UserProfile
        from applications.hidata_backend.hidata_common_backend.src.model.billing_model import UserPointAccount, PointTransaction
        from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenApplication
        from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
        from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
        policy = GlobalPricingPolicySchema(
            point_value_cny=os.environ.get("HISPEED_POINT_VALUE_CNY", "0.01"),
            target_margin_rate="0.333333", usd_cny_rate=os.environ.get("HISPEED_USD_CNY_RATE", "7"),
        )
        SystemConfig.objects.get_or_create(config_key="generation_pricing_policy", defaults={
            "config_value": policy.model_dump(mode="json"), "status": 1,
            "description": "Standalone initial tariff; configure exchange rate before USD pricing",
        })
        ensure_registration_plan()
        if os.environ.get("HISPEED_INSTALL_SEEDANCE") == "true":
            from scripts.register_dreamkey import install_publication
            install_publication()
        password = os.environ["HISPEED_ADMIN_PASSWORD"]
        if len(password) < 12:
            raise RuntimeError("HISPEED_ADMIN_PASSWORD must contain at least 12 characters")
        user = User.objects.create(account=os.environ.get("HISPEED_ADMIN_ACCOUNT", "hispeed_admin"),
            password_hash=make_password(password), username="HiSpeed 管理员", role="admin", status=1)
        UserProfile.objects.create(user=user)
        points = int(os.environ.get("HISPEED_INITIAL_POINTS", "0"))
        if points < 0:
            raise RuntimeError("Initial points cannot be negative")
        UserPointAccount.objects.create(user=user, balance=points)
        if points:
            PointTransaction.objects.create(user=user, transaction_no="hispeed-bootstrap", transaction_type="admin_adjust",
                change_amount=points, balance_after=points, description="Standalone instance initial credit")
        OpenApplication.objects.create(owner=user, name="HiSpeed 默认应用")
        with connection.cursor() as cursor:
            cursor.execute("CREATE TABLE public.hispeed_schema_version (version integer PRIMARY KEY)")
            cursor.execute("INSERT INTO public.hispeed_schema_version VALUES (1)")
    print(f"Initialized {len(models)} tables, administrator and default application")


if __name__ == "__main__":
    initialize()
