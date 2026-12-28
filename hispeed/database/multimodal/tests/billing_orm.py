"""Django P1 checks. stages.py rolls back this suite before the contention tests."""

from dataclasses import replace
from decimal import Decimal
from unittest import TestCase

from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test.utils import CaptureQueriesContext

from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    UserPointAccount,
)
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
    GenerateTask,
)
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
    OpenModelPublication,
)
from applications.hidata_backend.hidata_common_backend.src.model.system_model import (
    SystemConfig,
)
from applications.hidata_backend.hidata_common_backend.src.schema.open_platform_schema import (
    GenerationRequest,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    open_platform_service,
    provider_balance_service,
)
from applications.hidata_backend.hidata_common_backend.src.service.open_platform_errors import (
    OpenError,
)
from applications.hidata_backend.hidata_common_backend.src.service.open_publication_version_service import (
    record_initial,
)
from database.multimodal.gateway import billing, catalog
from database.multimodal.gateway.metering import Item, Receipt
from database.multimodal.tests import world


def _sql(statement, *params):
    with connection.cursor() as cur:
        cur.execute(statement, params)
        return cur.fetchone() if cur.description else None


def _succeed(order):
    GenerateTask.objects.filter(pk=order.task_id).update(status="processing")
    _sql(
        """INSERT INTO hs_mm.attempts(request_id,attempt_no,capability_id,route_id,channel_id,cost_tariff_id)
            SELECT q.id,1,q.capability_id,r.id,r.channel_id,hs_mm.select_tariff(q.capability_id,now(),NULL,r.id)
            FROM hs_mm.requests q JOIN hs_mm.routes r ON r.capability_id=q.capability_id
            WHERE q.id=%s ORDER BY r.priority LIMIT 1""",
        order.request_id,
    )
    _sql(
        "UPDATE hs_mm.attempts SET state='succeeded',finished_at=clock_timestamp() WHERE request_id=%s",
        order.request_id,
    )


def _balance():
    return UserPointAccount.objects.values_list("balance", "frozen_balance").get(user_id=1)


def _voice():
    # New multimodal capabilities can share a provider account, while keeping distinct product revisions.
    model = AiModel.objects.create(
        provider_id=1,
        code="voice",
        name="Voice",
        model_type="audio",
        input_types=["text"],
        output_types=["audio"],
    )
    pub = OpenModelPublication.objects.create(
        public_id="voice", model=model, display_name="Voice", task_type="text_to_audio", enabled=True
    )
    record_initial(pub)
    route = replace(world.catalogue_options()["routes"][0], upstream_code="voice-v2")
    cap = catalog.publish(
        actor_id=2,
        public_id="voice",
        version=1,
        family="audio",
        operation="tts",
        ports=(catalog.Port("in", "prompt", "text"), catalog.Port("out", "speech", "audio")),
        routes=(route,),
        enabled=True,
    )
    _sql(
        """INSERT INTO hs_mm.tariffs(capability_id,side,currency,starts_at,multiplier,sealed)
            VALUES(%s,'sale','CNY',now()-interval '1 hour',1.5,true)""",
        cap,
    )
    (cost,) = _sql(
        """INSERT INTO hs_mm.tariffs(capability_id,side,route_id,currency,starts_at)
                     SELECT capability_id,'cost',id,'USD',now()-interval '1 hour' FROM hs_mm.routes
                     WHERE capability_id=%s RETURNING id""",
        cap,
    )
    _sql("INSERT INTO hs_mm.rates VALUES(%s,'audio.out_ms','base',60000,.005,true)", cost)
    _sql("UPDATE hs_mm.tariffs SET sealed=true WHERE id=%s", cost)
    voice = GenerationRequest(model="voice", prompt="sample", max_points=25)
    items = (Item("in", "prompt", "text"), Item("out", "speech", "audio", duration_ms=61000))
    with TestCase().assertRaises(ValueError):
        world.submit("voice", body=voice, operation="tts", bounds=items)
    order = world.submit("voice", body=voice, operation="tts", bounds=items, cost_bound_cny=Decimal(".14"))
    assert order.quoted_points == 21
    _succeed(order)
    before = _balance()
    # Current exchange rate changes after acceptance. Only the frozen value is valid.
    entry = SystemConfig.objects.get(config_key="generation_pricing_policy")
    entry.config_value["usd_cny_rate"] = "8"
    entry.save()
    invoice = Receipt("voice-1", "USD", Decimal(".01"), Decimal("7"))
    for invalid in [None, replace(invoice, fx_to_cny=Decimal(8))]:
        with TestCase().assertRaises(ValueError):
            billing.settle(order.request_id, items, receipt=invalid)
        assert _balance() == before
        assert _sql("SELECT count(*) FROM hs_mm.io_items WHERE request_id=%s", order.request_id) == (0,)
    assert billing.settle(order.request_id, items, receipt=invoice) == 11
    assert _sql(
        """SELECT amount FROM hs_mm.line_amounts WHERE request_id=%s AND side='cost'""", order.request_id
    ) == (Decimal(".010"),)
    assert billing.compare(order.request_id, items).proposed == 11


def run():
    caller = open_platform_service.Caller(1, world.APP, world.KEY)
    with TestCase().assertRaises(OpenError):
        world.submit("one", body=GenerationRequest(model="x", prompt="sample", max_points=12))
    assert _balance() == (1000, 0)
    assert _sql("SELECT count(*) FROM hidata_common.open_generations") == (0,)
    one = world.submit("one")
    assert one.created and one.quoted_points == 13 and _balance() == (987, 13)
    assert world.submit("one").created is False
    with TestCase().assertRaises(OpenError):
        world.submit("one", body=GenerationRequest(model="x", prompt="changed"))
    _succeed(one)
    items = (
        Item("in", "prompt", "text"),
        Item("out", "result", "image", width_px=1024, height_px=1024, quality="hd"),
    )
    invoice = Receipt("image-1", "USD", Decimal(".005"), Decimal("7"))
    for _ in range(2):
        assert billing.settle(one.request_id, items, receipt=invoice) == 7
    with TestCase().assertRaises(ValueError):
        billing.settle(one.request_id, items, receipt=replace(invoice, amount=Decimal(".01")))
    assert _balance() == (993, 0)
    with CaptureQueriesContext(connection) as queries:
        assert billing.compare(one.request_id, items) == billing.Comparison(7, 7, 1)
    assert all(q["sql"].strip().startswith("SELECT") for q in queries)
    assert billing.report(caller, one.task_number)["charged_points"] == 7
    assert open_platform_service.get(caller, one.task_number)["charged_points"] == 7
    cost = provider_balance_service.task_cost(
        GenerateTask.objects.filter(pk=one.task_id)
        .values("status", "model__provider__code", "model__code", "pricing_snapshot", "result_summary")
        .get()
    )
    assert cost["provider_code"] == "p1" and cost["cost_cny"] == Decimal(".035")
    _sql(
        """INSERT INTO hs_mm.key_validity VALUES(%s,now()-interval '1 hour',now()-interval '2 hours')""",
        world.KEY,
    )
    with TestCase().assertRaises(PermissionDenied):
        world.submit("one")
    with TestCase().assertRaises(PermissionDenied):
        billing.report(caller, one.task_number)
    _sql("DELETE FROM hs_mm.key_validity WHERE key_id=%s", world.KEY)
    _voice()
    _video()
    assert _balance() == (972, 0)
    _sql("SELECT hs_mm.refresh_day((now() AT TIME ZONE 'UTC')::date)")
    assert _sql("SELECT sum(request_count),sum(succeeded),sum(net_points) FROM hs_mm.daily_usage") == (
        3,
        3,
        28,
    )
    print(
        "PASS quote cap, replay/expiry, image, voice and video, locked FX, receipt, read-only comparison, net points"
    )


def _video():
    model = AiModel.objects.create(
        provider_id=1,
        code="movie",
        name="Movie",
        model_type="video",
        input_types=["text"],
        output_types=["video"],
    )
    pub = OpenModelPublication.objects.create(
        public_id="movie", model=model, display_name="Movie", task_type="text_to_video", enabled=True
    )
    record_initial(pub)
    route = replace(world.catalogue_options()["routes"][0], upstream_code="movie-v1")
    cap = catalog.publish(
        actor_id=2,
        public_id="movie",
        version=1,
        family="video",
        operation="generate",
        ports=(catalog.Port("in", "prompt", "text"), catalog.Port("out", "movie", "video")),
        routes=(route,),
        enabled=True,
    )
    (price,) = _sql(
        """INSERT INTO hs_mm.tariffs(capability_id,side,currency,starts_at)
                     VALUES(%s,'sale','CNY',now()-interval '1 hour') RETURNING id""",
        cap,
    )
    (cost,) = _sql(
        """INSERT INTO hs_mm.tariffs(capability_id,side,route_id,currency,starts_at)
                     SELECT capability_id,'cost',id,'CNY',now()-interval '1 hour' FROM hs_mm.routes
                     WHERE capability_id=%s RETURNING id""",
        cap,
    )
    _sql(
        """INSERT INTO hs_mm.rates VALUES(%s,'video.generated_ms','720p',1000,.022,true),
             (%s,'video.frames','720p',1,.0001,true),(%s,'video.out_ms','720p',1,.000012,true)""",
        price,
        price,
        cost,
    )
    _sql("UPDATE hs_mm.tariffs SET sealed=true WHERE id IN (%s,%s)", price, cost)
    body = GenerationRequest(model="movie", prompt="sample", max_points=20)
    video = Item(
        "out",
        "movie",
        "video",
        width_px=1280,
        height_px=720,
        resolution="720p",
        duration_ms=4042,
        generated_ms=4000,
        frame_count=97,
    )
    prompt = Item("in", "prompt", "text")
    job = world.submit("video", body=body, bounds=(prompt, video))
    assert job.quoted_points == 10
    _succeed(job)
    with TestCase().assertRaises(ValueError):
        billing.settle(job.request_id, (prompt, replace(video, resolution="1080p")))
    assert billing.settle(job.request_id, (prompt, video)) == 10
    assert _sql(
        """SELECT sum(amount) FROM hs_mm.line_amounts WHERE request_id=%s AND side='sale'""", job.request_id
    ) == (Decimal(".0977"),)
    assert _sql(
        "SELECT known_cny,missing_receipts FROM hs_mm.request_report WHERE id=%s", job.request_id
    ) == (None, 1)
