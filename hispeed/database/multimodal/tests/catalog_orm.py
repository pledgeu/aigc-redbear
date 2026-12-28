"""P0 only. The stages runner wraps all modifications in a rollback-only transaction."""

from dataclasses import replace

from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext

from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
    OpenApiKey,
    OpenModelPublication,
)
from applications.hidata_backend.hidata_common_backend.src.model.system_model import (
    SystemConfig,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import (
    access_key,
)
from applications.hidata_backend.hidata_common_backend.src.service.open_publication_version_service import (
    record_initial,
)
from database.multimodal.gateway import catalog
from database.multimodal.tests import world


def _refused(error, function, **kwargs):
    try:
        with transaction.atomic():
            function(**kwargs)
    except error:
        return
    raise AssertionError(f"{function.__name__} unexpectedly accepted invalid input")


def _mixed_profile(options, request):
    model = AiModel.objects.create(
        provider_id=1,
        code="mixed",
        name="Mixed",
        model_type="multimodal",
        input_types=["text", "image", "video", "audio"],
        output_types=["text", "audio"],
    )
    pub = OpenModelPublication.objects.create(
        public_id="mixed", model=model, display_name="Mixed", task_type="multimodal_understand", enabled=True
    )
    record_initial(pub)
    mixed = options | dict(
        public_id="mixed",
        operation="understand",
        execution="stream",
        family="multimodal",
        aliases=(),
        enabled=False,
        ports=(
            catalog.Port("in", "frame", "image"),
            catalog.Port("in", "clip", "video"),
            catalog.Port("in", "source", "audio"),
            catalog.Port("out", "description", "text"),
            catalog.Port("out", "speech", "audio", 0, 1),
        ),
        routes=(replace(options["routes"][0], upstream_code="mixed-v1"),),
    )
    cap = catalog.publish(**mixed)
    query = request | dict(model="mixed", operation="understand", execution="stream")
    _refused(LookupError, catalog.resolve, **query)
    catalog.set_enabled(actor_id=2, capability_id=cap, enabled=True)
    assert catalog.resolve(**query).family == "multimodal"
    _refused(
        ValueError,
        catalog.publish,
        **(
            mixed
            | dict(
                profile="text",
                ports=(catalog.Port("in", "input", "text"), catalog.Port("out", "description", "text")),
            )
        ),
    )
    OpenModelPublication.objects.filter(pk=pub.pk).update(active_version=2)
    _refused(LookupError, catalog.resolve, **query)


def run():
    assert connection.in_atomic_block
    with connection.cursor() as cur:
        cur.execute(
            "SELECT current_database(),current_setting('listen_addresses'),to_regclass('hs_mm.requests')"
        )
        assert cur.fetchone() == ("hsmm_lab_django", "", None)
    options = world.catalogue_options()
    principal = dict(user_id=1, application_id=world.APP, key_id=world.KEY, client_ip="192.0.2.1", model="x")
    request = dict(**principal, operation="generate")
    assert catalog.publish(**options) == 1
    assert catalog.resolve(**request).capability_id == 1
    with CaptureQueriesContext(connection) as queries:
        probe = catalog.shadow(**(request | {"model": "x-alias"}))
    assert all(q["sql"].strip().upper().startswith("SELECT") for q in queries)
    assert probe["provider_match"] and [r["provider"] for r in probe["candidates"]] == ["p1", "p2"]
    assert probe["release"].public_id == "x" and "vault/" not in repr(probe)
    with connection.cursor() as cur:
        cur.execute("SELECT count(*),bool_and(changes::text NOT LIKE '%%vault/%%') FROM hs_mm.audit_events")
        assert cur.fetchone() == (1, True)
        cur.execute("SELECT count(*) FROM hs_mm.routes")
        assert cur.fetchone() == (2,)
    _refused(PermissionDenied, catalog.publish, **(options | {"actor_id": 1}))
    _refused(ValueError, catalog.publish, **(options | {"version": 2}))
    _refused(ValueError, catalog.publish, **(options | {"ports": options["ports"][:1]}))
    _refused(ValueError, catalog.publish, **(options | {"ports": options["ports"][1:]}))
    _refused(
        ValueError,
        catalog.publish,
        **(options | {"routes": (replace(options["routes"][0], secret_ref="raw"),)}),
    )
    _refused(
        ValueError,
        catalog.publish,
        **(options | {"routes": (replace(options["routes"][0], parameter_map={"api_key": "public_input"}),)}),
    )
    # A failed extension rolls back both the new alias and its audit event.
    _refused(
        ValueError,
        catalog.publish,
        **(
            options
            | {
                "aliases": ("new-name",),
                "routes": (replace(options["routes"][0], endpoint="https://changed.invalid"),),
            }
        ),
    )
    _refused(LookupError, catalog.resolve, **(request | {"model": "new-name"}))
    OpenModelPublication.objects.create(public_id="conflict", model_id=1, display_name="reserved")
    _refused(ValueError, catalog.publish, **(options | {"aliases": ("conflict",)}))
    _mixed_profile(options, request)
    catalog.set_enabled(actor_id=2, capability_id=1, enabled=False)
    assert catalog.publish(**options) == 1
    _refused(LookupError, catalog.resolve, **request)
    assert catalog.authorize(**principal) == 1
    catalog.set_enabled(actor_id=2, capability_id=1, enabled=True)
    assert catalog.resolve(**request).version == 1
    assert catalog.resolve(**(request | {"key_id": None})).publication_id == 1
    _refused(PermissionDenied, catalog.resolve, **(request | {"application_id": world.OTHER}))
    _refused(PermissionDenied, catalog.resolve, **(request | {"user_id": 2, "key_id": None}))
    User.objects.filter(pk=1).update(status=0)
    _refused(PermissionDenied, catalog.resolve, **(request | {"key_id": None}))
    User.objects.filter(pk=1).update(status=1)
    scope = SystemConfig.objects.create(
        config_key="hispeed.scope.v1." + str(world.BUDGET),
        config_value={"revision": 1, "application": str(world.APP), "mode": "read", "models": ["x"]},
    )
    _refused(PermissionDenied, catalog.resolve, **request)
    assert catalog.authorize(**(principal | {"model": "x-alias"})) == 1
    scope.config_value.update(mode="invoke", models=["x-alias"])
    scope.save()
    _refused(PermissionDenied, catalog.authorize, **(principal | {"model": "x-alias"}))
    scope.config_value.update(models=["x"])
    scope.save()
    with connection.cursor() as cur:
        cur.execute(
            "INSERT INTO hs_mm.key_policies(budget_id,revision,mode) VALUES(%s,1,'read')", [world.BUDGET]
        )
        _refused(PermissionDenied, catalog.authorize, **principal)
        cur.execute("INSERT INTO hs_mm.key_models VALUES(%s,1)", [world.BUDGET])
        cur.execute("INSERT INTO hs_mm.key_networks VALUES(%s,'192.0.2.0/24')", [world.BUDGET])
        assert catalog.authorize(**principal) == 1
        _refused(PermissionDenied, catalog.resolve, **request)
        _refused(PermissionDenied, catalog.authorize, **(principal | {"client_ip": None}))
        _refused(PermissionDenied, catalog.authorize, **(principal | {"client_ip": "198.51.100.1"}))
        cur.execute("UPDATE hs_mm.key_policies SET mode='invoke', revision=2")
        assert catalog.resolve(**request).model_id == 1
        cur.execute(
            """INSERT INTO hs_mm.key_validity VALUES(%s,now()-interval '1 hour',now()-interval '2 hours')""",
            [world.KEY],
        )
        _refused(PermissionDenied, catalog.authorize, **principal)
        _refused(PermissionDenied, catalog.resolve, **request)
        cur.execute("DELETE FROM hs_mm.key_validity WHERE key_id=%s", [world.KEY])
    OpenApiKey.objects.filter(pk=world.KEY).update(active=False)
    _refused(PermissionDenied, catalog.authorize, **principal)
    OpenApiKey.objects.filter(pk=world.KEY).update(active=True)
    SystemConfig.objects.create(config_key=access_key("img"), config_value={"hidden_user_ids": [1]})
    _refused(PermissionDenied, catalog.resolve, **request)
    _refused(PermissionDenied, catalog.authorize, **(principal | {"key_id": None}))
