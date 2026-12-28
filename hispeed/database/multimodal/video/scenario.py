"""Internal video rehearsal. No production configuration or external destination."""

import base64
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from functools import partial
from hashlib import sha256
from unittest import TestCase
from unittest.mock import patch

from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.utils.timezone import now

from applications.hidata_backend.hidata_common_backend.src.model.ai_model import (
    AiModel,
    AiProvider,
)
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    PointTransaction,
    UserPointAccount,
)
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
    GenerateTask,
    GenerateTaskOutput,
)
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
    OpenApiKey,
    OpenApiKeyBudget,
    OpenApplication,
    OpenGeneration,
    OpenModelPublication,
)
from applications.hidata_backend.hidata_common_backend.src.model.system_model import (
    SystemConfig,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.schema.open_platform_schema import (
    GenerationRequest,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    dreamkey_service,
    seedance_callbacks,
    seedance_service,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    open_platform_service as api,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    open_webhook_service as hooks,
)
from applications.hidata_backend.hidata_common_backend.src.service.open_publication_version_service import (
    record_initial,
)
from applications.hidata_backend.shared.providers import dreamkey
from database.multimodal.gateway import billing, catalog, media, worker
from database.multimodal.gateway.metering import Item
from database.multimodal.procurement.settlement import receipt_args
from database.multimodal.tests import world

CALLER = api.Caller(1, world.APP, world.KEY)
PROMPT = Item("in", "prompt", "text")
TASK_CALLBACK = "https://customer.invalid/status"
APP_CALLBACK = "https://customer.invalid/terminal"
UPSTREAM = "synthetic-seedance-job"
PARAMS = dict(duration=4, resolution="480p", ratio="16:9", generate_audio=False)
POLL_SECONDS = 45
raises = TestCase().assertRaises


def sql(query, *args):
    with connection.cursor() as cur:
        cur.execute(query, args)
        return cur.fetchone() if cur.description else None


def switch(role):
    assert role in {"api", "maintenance", "webhook", "pilot"}
    login = "hs_login_" + role
    connection.close()
    connection.settings_dict["USER"] = login
    connection.settings_dict["OPTIONS"]["options"] = "-c statement_timeout=10000"
    assert sql(
        "SELECT current_user,session_user,rolsuper,inet_server_addr() FROM pg_roles WHERE rolname=current_user"
    ) == (login, login, False, None)


@transaction.atomic
def publish():
    if sql(
        "SELECT current_database(),current_setting('listen_addresses'),inet_server_addr(),current_user"
    ) != ("hsmm_canary", "", None, "hsmm_stage_owner"):
        raise RuntimeError("Expected empty local demonstration database")
    user = User.objects.create(account="lab-video", password_hash="!")
    admin = User.objects.create(account="lab-admin", password_hash="!", role="admin")
    assert (user.pk, admin.pk) == (1, 2)
    UserPointAccount.objects.create(user=user, balance=1000)
    PointTransaction.objects.create(
        user=user,
        transaction_no="lab-credit",
        transaction_type="admin_adjust",
        change_amount=1000,
        balance_after=1000,
    )
    app = OpenApplication.objects.create(id=world.APP, owner=user, name="authorized")
    OpenApplication.objects.create(id=world.OTHER, owner=user, name="unrelated")
    budget = OpenApiKeyBudget.objects.create(application=app, spend_limit_cny=10)
    OpenApiKey.objects.create(
        id=world.KEY, application=app, budget=budget, name="offline", digest="0" * 64, prefix="synthetic"
    )
    provider = AiProvider.objects.create(code="dreamkey", name="offline", provider_type="video")
    model = AiModel.objects.create(
        provider=provider,
        code=dreamkey.CODE,
        name=dreamkey.NAME,
        model_type="video",
        input_types=["text"],
        output_types=["video"],
        pricing_config=dreamkey_service.quoted_config(dreamkey.pricing(), PARAMS, [], user_id=1),
    )
    pub = OpenModelPublication.objects.create(
        public_id=dreamkey.CODE,
        model=model,
        display_name="Seedance 2.5",
        task_type="text_to_video",
        enabled=True,
        input_schema=dreamkey.input_schema(),
        parameters=dreamkey.PARAMETERS,
        defaults=dreamkey.SUBMIT_DEFAULTS,
    )
    record_initial(pub, retail_multiplier="1.5")
    cap = catalog.publish(
        actor_id=2,
        public_id=dreamkey.CODE,
        version=1,
        family="video",
        operation="generate",
        ports=(catalog.Port("in", "prompt", "text"), catalog.Port("out", "result", "video")),
        routes=(
            catalog.Route(
                "dreamkey",
                "test",
                "offline",
                "https://upstream.invalid",
                "native",
                "vault/offline/video",
                dreamkey.MODEL_ID,
            ),
        ),
        enabled=True,
    )
    sql(
        "INSERT INTO hs_mm.channel_health(channel_id,state) SELECT channel_id,'healthy' FROM hs_mm.routes WHERE capability_id=%s",
        cap,
    )
    sql(
        """INSERT INTO hs_mm.tariffs(capability_id,side,currency,starts_at,multiplier,sealed)
           VALUES(%s,'sale','CNY',now()-interval '1 hour',1.5,true)""",
        cap,
    )
    (cost,) = sql(
        """INSERT INTO hs_mm.tariffs(capability_id,side,route_id,currency,starts_at)
          SELECT capability_id,'cost',id,'CNY',now()-interval '1 hour' FROM hs_mm.routes
          WHERE capability_id=%s RETURNING id""",
        cap,
    )
    sql("INSERT INTO hs_mm.rates VALUES(%s,'supplier.units','base',1,0.000001,true)", cost)
    sql("UPDATE hs_mm.tariffs SET sealed=true WHERE id=%s", cost)
    SystemConfig.objects.create(
        config_key="generation_pricing_policy",
        config_value={"point_value_cny": "0.01", "usd_cny_rate": "7", "target_margin_rate": "0.333333"},
    )


def accept():
    params, prompt, files = seedance_service.parse(
        dict(
            model=dreamkey.MODEL_ID,
            content=[{"type": "text", "text": "Moving test pattern."}],
            **PARAMS,
            callback_url=TASK_CALLBACK,
        )
    )

    # Resolve only the synthetic host; both the application hook and Ark callback validate their URL.
    def resolve(host):
        assert host == "customer.invalid"
        return "192.0.2.123"

    switch("api")
    with patch.object(hooks.transport, "resolve_address", resolve):
        config = hooks.configure(CALLER, APP_CALLBACK, True)
        clean = dreamkey_service.prepare(CALLER, params, files)
    assert "callback_url" not in clean
    quote = dreamkey_service.quoted_config(dreamkey.pricing(), clean, [], user_id=1)
    bound = Decimal(quote["quote_rule"]["price"])
    switch("pilot")
    body = GenerationRequest(model=dreamkey.MODEL_ID, prompt=prompt, parameters=clean, max_points=308)

    def submit():
        return world.submit(
            "video-lab-1",
            body=body,
            cost_bound_cny=bound,
            bounds=(PROMPT, Item("out", "result", "video")),
            enqueue=partial(worker.enqueue, deadline_at=now() + timedelta(hours=2)),
        )

    # The gateway reserves application webhooks, but Ark callbacks require a separate legacy subscription.
    with transaction.atomic():
        order = submit()
        assert order.created and order.quoted_points == 289
        link = OpenGeneration.objects.select_related("task").get(pk=order.request_id)
        seedance_callbacks.reserve_callback(link, TASK_CALLBACK)
        link.save(update_fields=["snapshot"])
        assert "customer.invalid" not in str(link.snapshot) and "callback_url" not in link.task.params
    assert submit() == replace(order, created=False)
    return order, base64.b64decode(config["secret"].removeprefix("whsec_"), validate=True), quote


def wallet():
    return UserPointAccount.objects.values_list("balance", "frozen_balance").get(user_id=1)


def poll(order):
    switch("pilot")
    first = worker.claim(order.task_id)
    assert first.work == "submit" and first.upstream_id is None
    task = GenerateTask.objects.get(pk=order.task_id)
    payload = dreamkey_service.provider_payload(task, {})
    assert "callback_url" not in payload["provider_options"]
    assert payload["provider_options"]["_token_rates"] == dreamkey.RATES
    assert all(payload[k] == v for k, v in PARAMS.items())
    worker.record_outcome(first, state="accepted", upstream_id=UPSTREAM, retry_after=POLL_SECONDS)
    for tick in range(1, 61):
        # Accelerate only the due time on this disposable DB. Do not alter the server/system clock.
        assert worker.claim(order.task_id) is None
        assert sql(
            """UPDATE hs_mm.task_control SET next_run_at=clock_timestamp()
                      WHERE task_id=%s AND next_run_at>clock_timestamp() AND step='poll'
                      RETURNING step""",
            order.task_id,
        ) == ("poll",)
        ticket = worker.claim(order.task_id)
        assert (
            ticket.work == "poll" and ticket.attempt_id == first.attempt_id and ticket.upstream_id == UPSTREAM
        )
        assert ticket.submit_key == first.submit_key and wallet() == (711, 289)
        if tick == 29:
            sql(
                "UPDATE hs_mm.task_control SET lease_until=clock_timestamp()-interval '1 second' WHERE task_id=%s",
                order.task_id,
            )
            stale = ticket
            ticket = worker.claim(order.task_id)
            assert ticket.work == "poll" and ticket.upstream_id == UPSTREAM
            with raises(worker.StaleClaim):
                worker.record_outcome(stale, state="succeeded")
        if tick == 60:
            break
        worker.record_outcome(ticket, state="unknown" if tick == 7 else "accepted", retry_after=POLL_SECONDS)
    assert sql("SELECT count(*) FROM hs_mm.attempts WHERE request_id=%s", order.request_id) == (1,)
    assert sql("SELECT retry_count FROM hs_mm.task_control WHERE task_id=%s", order.task_id) == (2,)
    print(
        "PASS 60 poll cycles (45 logical minutes), timeout and expired worker, one upstream intent",
        flush=True,
    )
    return ticket


def complete(ticket):
    notice = worker.Notice(ticket.channel_id, UPSTREAM, "synthetic-complete")
    # A verified receipt at the gateway boundary. No supplier is contacted or impersonated.
    event = dict(
        event_type="succeeded", verified_body=b'{"status":"succeeded","id":"synthetic-seedance-job"}'
    )
    assert worker.receive_callback(notice, **event)
    assert not worker.receive_callback(notice, **event)
    with raises(ValueError):
        worker.receive_callback(notice, event_type="succeeded", verified_body=b'{"changed":true}')
    with raises(ValueError):
        worker.record_outcome(ticket, state="succeeded", notice=replace(notice, upstream_id="foreign"))
    worker.record_outcome(ticket, state="succeeded", notice=notice)
    assert not worker.receive_callback(replace(notice, event_id="late-copy"), **event)
    assert sql(
        """SELECT count(*) FILTER(WHERE state='applied'),count(*) FILTER(WHERE state='ignored')
                    FROM hs_mm.callback_inbox WHERE attempt_id=%s""",
        ticket.attempt_id,
    ) == (1, 1)
    assert wallet() == (711, 289)
    return worker.claim(ticket.task_id)


def deliver(order, store, movie, fields, quote):
    assert store.work == "store" and store.upstream_id == UPSTREAM
    size = movie.stat().st_size
    output = worker.prepare_output(store, role="result", mime="video/mp4", size=size)
    key = output.object_key
    assert key.startswith("hidata_ai/users/1/videos/") and key.endswith(".mp4")
    bucket = movie.parent / "objects"
    target = bucket / key
    assert target.resolve().is_relative_to(bucket.resolve())
    target.parent.mkdir(parents=True)
    assert not connection.in_atomic_block
    raw = movie.read_bytes()
    with target.open("xb") as handle:
        handle.write(raw)
    assert target.stat().st_size == size and sha256(target.read_bytes()).digest() == sha256(raw).digest()
    assert File.objects.get(pk=output.file_id).status == 0

    # Test-only exact invoice in CNY. Counts are supplier-specific, not inferred from the video bytes.
    price = dreamkey.cost(38432, PARAMS["resolution"], False, rates=quote["provider_price_snapshot"]["rates"])
    assert price == Decimal("1.748656")
    kwargs = receipt_args(reference=store.upstream_id, amount_cny=price, source="settled")
    items = (PROMPT, Item("out", "result", "video", **fields, resolution="480p", generated_ms=4000))
    settle = partial(billing.settle, items=items, **kwargs)
    with raises(PermissionDenied):
        worker.deliver(store, outputs=[replace(output, object_key="other")], settle=settle)
    assert wallet() == (711, 289) and not GenerateTaskOutput.objects.exists()
    assert sql("SELECT count(*) FROM hs_mm.video_usage") == (0,)
    assert sql("SELECT count(*) FROM hs_mm.cost_receipts") == (0,)
    assert worker.deliver(store, outputs=[output], settle=settle) == 263
    with raises(worker.StaleClaim):
        worker.deliver(store, outputs=[output], settle=settle)
    assert settle(order.request_id) == 263
    assert worker.claim(store.task_id) is None
    assert wallet() == (737, 0)
    assert sql(
        "SELECT width_px,height_px,duration_ms,generated_ms,frame_count FROM hs_mm.video_usage WHERE request_id=%s",
        order.request_id,
    ) == (854, 480, 4000, 4000, 96)
    assert sql("SELECT count(*),sum(amount) FROM hs_mm.cost_receipts") == (1, price)
    assert sql("SELECT count(*),sum(delta_available),sum(delta_frozen) FROM hs_mm.reservation_events") == (
        2,
        -263,
        0,
    )
    assert GenerateTaskOutput.objects.get(task_id=store.task_id).file_id == output.file_id
    caller = dict(user_id=1, application_id=world.APP, key_id=world.KEY, model=dreamkey.MODEL_ID)
    file = media.authorized_file(output.file_id, **caller)
    assert file.storage_path == key and file.file_size == size and not file.public_url
    with raises(PermissionDenied):
        media.authorized_file(output.file_id, **(caller | dict(application_id=world.OTHER, key_id=None)))
    print(
        "PASS output 854x480 4s 96 frames, rollback before publication, one capture 263/289, 26 returned",
        flush=True,
    )
    return output.file_id


def exercise(movie, fields):
    publish()
    order, secret, quote = accept()
    print("PASS Seedance 2.5 admission, replay and encrypted callback reservation", flush=True)
    from .callbacks import Receiver

    receiver = Receiver(order, secret, APP_CALLBACK, TASK_CALLBACK, movie.parent / "inbox")
    assert receiver.advance(0, switch).status == "awaiting"
    assert receiver.ark == ["queued"] and not receiver.app
    ticket = poll(order)
    assert receiver.advance(2, switch).status == "awaiting"
    assert receiver.ark == ["queued", "running"] and not receiver.app
    switch("pilot")
    store = complete(ticket)
    file_id = deliver(order, store, movie, fields, quote)
    receiver.terminal(file_id, switch)
    receiver.download(movie, switch)
