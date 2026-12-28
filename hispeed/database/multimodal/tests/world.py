"""Synthetic data shared by staged Django checks. No real supplier calls or credentials."""

from hashlib import md5
from uuid import UUID

from django.db import connection, transaction

from applications.hidata_backend.hidata_common_backend.src.model.ai_model import (
    AiModel,
    AiProvider,
)
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    PointTransaction,
    UserPointAccount,
)
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
    OpenApiKey,
    OpenApiKeyBudget,
    OpenApplication,
    OpenModelPublication,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.service.open_publication_version_service import (
    record_initial,
)

APP = UUID(int=1)
OTHER = UUID(int=2)
KEY = UUID(md5(b"key", usedforsecurity=False).hexdigest())
BUDGET = UUID(md5(b"budget", usedforsecurity=False).hexdigest())


@transaction.atomic
def catalogue():
    from database.multimodal.gateway.catalog import publish

    with connection.cursor() as cur:
        cur.execute("SELECT current_database(), current_setting('listen_addresses')")
        if cur.fetchone() != ("hsmm_lab_django", ""):
            raise RuntimeError("Isolated Django lab required")
    user = User.objects.create(account="demo", password_hash="!")
    admin = User.objects.create(account="lab-admin", password_hash="!", role="admin")
    assert (user.pk, admin.pk) == (1, 2)
    UserPointAccount.objects.create(user=user, balance=1000)
    PointTransaction.objects.create(
        user=user,
        transaction_no="synthetic-credit",
        transaction_type="admin_adjust",
        change_amount=1000,
        balance_after=1000,
    )
    app = OpenApplication.objects.create(id=APP, owner=user, name="alpha")
    OpenApplication.objects.create(id=OTHER, owner=user, name="beta")
    budget = OpenApiKeyBudget.objects.create(id=BUDGET, application=app, spend_limit_cny=10)
    OpenApiKey.objects.create(
        id=KEY, application=app, budget=budget, name="demo", digest="0" * 64, prefix="synthetic"
    )
    provider = AiProvider.objects.create(code="p1", name="alpha", provider_type="image")
    AiProvider.objects.create(code="p2", name="beta", provider_type="image")
    model = AiModel.objects.create(
        provider=provider,
        code="img",
        name="X",
        model_type="image",
        input_types=["text", "image"],
        output_types=["image"],
    )
    publication = OpenModelPublication.objects.create(
        public_id="x",
        model=model,
        display_name="X",
        enabled=True,
        parameters={
            "quality": {"type": "string", "enum": ["hd", "standard"]},
            "max_images": {"type": "integer", "minimum": 1, "maximum": 4},
        },
        defaults={"quality": "hd", "max_images": 2},
    )
    record_initial(publication)
    assert publish(**catalogue_options()) == 1
    with connection.cursor() as cur:
        cur.execute("INSERT INTO hs_mm.channel_health(channel_id,state) VALUES(1,'healthy'),(2,'healthy')")


def catalogue_options():
    from database.multimodal.gateway.catalog import Port, Route

    return dict(
        actor_id=2,
        public_id="x",
        version=1,
        family="image",
        operation="generate",
        ports=(
            Port("in", "prompt", "text"),
            Port("in", "reference", "image", 0, 4),
            Port("out", "result", "image", 1, 4),
        ),
        routes=(
            Route(
                "p1",
                "alpha",
                "primary",
                "https://example.invalid",
                "native",
                "vault/demo/1",
                "image-v1",
                priority=10,
            ),
            Route(
                "p2",
                "beta",
                "backup",
                "https://example.invalid",
                "native",
                "vault/demo/2",
                "other-v1",
                priority=20,
            ),
        ),
        aliases=("x-alias",),
        enabled=True,
    )


@transaction.atomic
def tariffs():
    with connection.cursor() as cur:
        cur.execute("""INSERT INTO hs_mm.tariffs(capability_id,side,route_id,currency,starts_at)
            VALUES (1,'sale',NULL,'CNY',now()-interval '1 hour'),
                   (1,'cost',1,'USD',now()-interval '1 hour'),(1,'cost',2,'CNY',now()-interval '1 hour')""")
        cur.execute("""INSERT INTO hs_mm.rates VALUES
            (1,'image.out','hd',1,.061,true),(1,'image.out','standard',1,.031,true),(1,'api.calls','base',1,.001,true),
            (2,'image.out','hd',1,.005,true),(3,'image.out','hd',1,.05,true)""")
        cur.execute("UPDATE hs_mm.tariffs SET sealed=true")
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import (
        SystemConfig,
    )

    SystemConfig.objects.create(
        config_key="generation_pricing_policy",
        config_value={"point_value_cny": "0.01", "usd_cny_rate": "7", "target_margin_rate": "0.333333"},
    )


def submit(tag: str, *, enqueue=None, **overrides):
    from applications.hidata_backend.hidata_common_backend.src.schema.open_platform_schema import (
        GenerationRequest,
    )
    from applications.hidata_backend.hidata_common_backend.src.service.open_platform_service import (
        Caller,
    )
    from database.multimodal.gateway.billing import submit

    options = dict(
        caller=Caller(1, APP, KEY),
        operation="generate",
        client_ip="192.0.2.1",
        body=GenerationRequest(
            model="x", prompt="sample", parameters={"quality": "hd", "max_images": 2}, max_points=20
        ),
    )
    return submit(idempotency_key=tag, enqueue=enqueue, **(options | overrides))


def settle(request_id):
    from database.multimodal.gateway.billing import Item, settle

    return settle(
        request_id,
        (
            Item("in", "prompt", "text"),
            Item("out", "result", "image", width_px=1024, height_px=1024, quality="hd"),
        ),
    )


def release(request_id, reason):
    from database.multimodal.gateway.billing import release

    return release(request_id, reason)
