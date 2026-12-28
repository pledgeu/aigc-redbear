"""Test the two native transports against one economic order. No network.

Each provider worker gets only its own credential. In this single-threaded
simulation patch.dict emulates separate process environments. Production must
use separate workers for database-directed routing to avoid nested fallback.
"""

from datetime import timedelta
from decimal import Decimal
from functools import partial
import os
from unittest.mock import patch

import httpx
from django.db import transaction
from django.utils.timezone import now

from applications.hidata_aiend.src.controller.provider_job_controller import (
    ProviderJobRequest,
    run_provider_job,
)
from applications.hidata_aiend.src.provider.osprey import seedance25 as osprey
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_backend.hidata_common_backend.src.model.ai_model import (
    AiModel,
    AiProvider,
)
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
    OpenModelPublication,
)
from applications.hidata_backend.hidata_common_backend.src.schema.open_platform_schema import (
    GenerationRequest,
)
from applications.hidata_backend.hidata_common_backend.src.service.open_publication_version_service import (
    record_initial,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    dreamkey_service,
)
from applications.hidata_backend.shared.providers import dreamkey as dk

from ..gateway import billing, catalog, worker
from ..gateway.metering import Item
from ..procurement.settlement import receipt_args
from ..tests import world
from .checks import query

OPTIONS = dict(
    resolution="480p", duration=4, ratio="1:1", generate_audio=False, watermark=False
)
PROMPT = "synthetic motion"
SPEC = dict(osprey=osprey.TASKS, dreamkey=dk.ENDPOINT)
ITEMS = (
    Item("in", "prompt", "text"),
    Item(
        "out",
        "result",
        "video",
        width_px=640,
        height_px=640,
        duration_ms=4000,
        generated_ms=4000,
        resolution="480p",
        frame_count=96,
    ),
)


@transaction.atomic
def publish():
    primary, alternative = [
        AiProvider.objects.create(code=code, name=code, provider_type="video")
        for code in SPEC
    ]
    quote = dreamkey_service.quoted_config(dk.pricing(), OPTIONS, [], user_id=1)
    model = AiModel.objects.create(
        provider=alternative,
        code=dk.CODE,
        name=dk.NAME,
        model_type="video",
        input_types=["text"],
        output_types=["video"],
        pricing_config=quote,
    )
    pub = OpenModelPublication.objects.create(
        public_id=dk.CODE,
        model=model,
        display_name="Seedance 2.5",
        task_type="text_to_video",
        enabled=True,
        input_schema=dk.input_schema(),
        parameters=dk.PARAMETERS,
        defaults=dk.SUBMIT_DEFAULTS,
    )
    record_initial(pub, retail_multiplier="1.5")
    cap = catalog.publish(
        actor_id=2,
        public_id=dk.CODE,
        version=1,
        family="video",
        operation="generate",
        ports=(
            catalog.Port("in", "prompt", "text"),
            catalog.Port("out", "result", "video"),
        ),
        routes=tuple(
            catalog.Route(
                p.code,
                "test",
                p.code,
                SPEC[p.code],
                "native",
                "vault/test/" + p.code,
                dk.MODEL_ID,
                priority=n * 10,
            )
            for n, p in enumerate([primary, alternative], 1)
        ),
        enabled=True,
    )
    query(
        "INSERT INTO hs_mm.channel_health(channel_id,state) SELECT channel_id,'healthy' FROM hs_mm.routes WHERE capability_id=%s",
        cap,
    )
    query(
        """INSERT INTO hs_mm.tariffs(capability_id,side,currency,starts_at,multiplier,sealed)
        VALUES(%s,'sale','CNY',now()-interval '1 hour',1.5,true)""",
        cap,
    )
    for (cost,) in query(
        """INSERT INTO hs_mm.tariffs(capability_id,side,route_id,currency,starts_at)
        SELECT capability_id,'cost',id,'CNY',now()-interval '1 hour' FROM hs_mm.routes
        WHERE capability_id=%s RETURNING id""",
        cap,
        many=True,
    ):
        query(
            "INSERT INTO hs_mm.rates VALUES(%s,'supplier.units','base',1,0.000001,true)",
            cost,
        )
        query("UPDATE hs_mm.tariffs SET sealed=true WHERE id=%s", cost)
    return cap, Decimal(quote["quote_rule"]["price"])


def send(claim, reply, expected):
    code, endpoint, product, task, upstream, state = query(
        """
       SELECT p.code,c.endpoint,m.upstream_code,t.task_id,t.provider_task_id,
              t.result_summary #> '{_provider_job,provider_state}'
       FROM hs_mm.attempts a JOIN hs_mm.routes r ON a.route_id=r.id
       JOIN hs_mm.channels c ON c.id=r.channel_id JOIN hs_mm.provider_models m ON m.id=r.provider_model_id
       JOIN hidata_common.ai_providers p ON p.id=r.provider_id
       JOIN hs_mm.reservations w USING(request_id)
       JOIN hidata_common.generate_tasks t ON t.id=w.task_id
       WHERE a.id=%s AND w.task_id=%s AND c.id=%s""",
        claim.attempt_id,
        claim.task_id,
        claim.channel_id,
    )
    assert (
        task
        and product == dk.MODEL_ID
        and code == expected
        and endpoint.rstrip("/") == SPEC[code]
    )
    assert claim.work in ("submit", "poll")
    post = claim.work == "submit"
    if post:
        assert not state and not upstream
    else:
        import json

        if isinstance(state, str):
            state = json.loads(state)
        assert state["seedance_channel"] == code and upstream == claim.upstream_id
    job = ProviderJobRequest(
        family="video",
        model="dreamkey/" + dk.CODE,
        action=claim.work,
        payload=dict(prompt=PROMPT, **OPTIONS) if post else {},
        provider_state=state or {},
        provider_task_id=upstream or "",
    )
    url = (
        osprey.TASKS + ("" if post else "/" + upstream)
        if code == "osprey"
        else dk.ENDPOINT
        + ("/videos/generations" if post else "/videos/tasks/" + upstream)
    )

    def transport(method, address, **kw):
        assert method == ("POST" if post else "GET") and address == url
        assert not kw["follow_redirects"] and not kw["trust_env"]
        assert kw["headers"]["Authorization"] == "Bearer lab-" + code
        if isinstance(reply, Exception):
            raise reply
        return httpx.Response(reply[0], json=reply[1])

    env = {
        "AIEND_INTERNAL_SERVICE_SECRET": "test-service",
        osprey.KEY: "lab-osprey" if code == "osprey" else "",
        "HISPEED_SEEDANCE_PRIMARY": code,
        "DREAMKEY_ENDPOINT": dk.ENDPOINT,
        "DREAMKEY_API_KEY": "lab-dreamkey" if code == "dreamkey" else "",
    }
    with (
        patch.dict(os.environ, env),
        patch.object(httpx, "request", side_effect=transport) as http,
    ):
        try:
            response = run_provider_job(job, x_service_secret="test-service").data
        except osprey.Unavailable as e:
            assert (
                post
                and e.submission_rejected
                and not e.provider_error.get("submission_has_task_id")
            )
            worker.record_outcome(
                claim, state="rejected", error="unavailable", http_status=429
            )
            return
        except BusinessException as e:
            assert (
                post
                and e.provider_error.get("submission_uncertain")
                and not e.submission_rejected
            )
            worker.record_outcome(claim, state="unknown", error="uncertain")
            return
        finally:
            assert http.call_count == 1
    state = response["provider_state"]
    assert state["seedance_channel"] == code
    if post:
        import json

        assert response["state"] == "submitted"
        with transaction.atomic():
            worker.record_outcome(
                claim, state="accepted", upstream_id=response["provider_task_id"]
            )
            query(
                """UPDATE hidata_common.generate_tasks SET result_summary=jsonb_build_object(
                '_provider_job',jsonb_build_object('provider_state',%s::jsonb)) WHERE id=%s""",
                json.dumps(state),
                claim.task_id,
            )
    else:
        assert (
            response["provider_task_id"] == upstream
            and response["state"] == "completed"
        )
        assert response["result"]["provider_name"] == code
        worker.record_outcome(claim, state="succeeded")
        return Decimal(response["result"]["usage"]["provider_cost_cny"])


def exercise():
    assert query("SELECT current_database(),current_setting('listen_addresses')") == (
        "hsmm_lab_django",
        "",
    )
    cap, bound = publish()

    def submit(token):
        body = GenerationRequest(
            model=dk.MODEL_ID, prompt=PROMPT, parameters=OPTIONS, max_points=308
        )
        return world.submit(
            token,
            body=body,
            bounds=ITEMS,
            cost_bound_cny=bound,
            enqueue=partial(worker.enqueue, deadline_at=now() + timedelta(hours=2)),
        )

    order = submit("switch")
    first = worker.claim(order.task_id)
    send(first, (429, {"error": {"code": "rate_limit"}}), "osprey")
    second = worker.claim(order.task_id)
    assert (
        first.channel_id != second.channel_id and first.submit_key != second.submit_key
    )
    send(second, (200, {"task_id": "demo-accepted"}), "dreamkey")
    # After the primary recovers, the accepted job still belongs to DreamKey.
    poll = worker.claim(order.task_id)
    assert poll.work == "poll" and poll.attempt_id == second.attempt_id
    amount = send(
        poll,
        (
            200,
            dict(
                task_id=poll.upstream_id,
                status="succeeded",
                model=dk.MODEL_ID,
                resolution="480p",
                duration=4,
                usage={"total_tokens": 38800},
                content={"video_url": "https://cdn.invalid/synthetic.mp4"},
            ),
        ),
        "dreamkey",
    )
    assert amount == Decimal("1.7654")
    store = worker.claim(order.task_id)
    out = worker.prepare_output(store, role="result", mime="video/mp4", size=900)
    kwargs = receipt_args(
        reference=poll.upstream_id, amount_cny=amount, source="settled"
    )
    worker.deliver(
        store, outputs=[out], settle=partial(billing.settle, items=ITEMS, **kwargs)
    )
    assert not submit("switch").created
    assert query(
        """SELECT count(*),sum(delta_available),sum(delta_frozen) FROM hs_mm.reservation_events
        WHERE request_id=%s""",
        order.request_id,
    ) == (2, -265, 0)
    assert query(
        """SELECT p.code,a.state,c.amount FROM hs_mm.attempts a
         JOIN hs_mm.channels h ON a.channel_id=h.id JOIN hidata_common.ai_providers p ON h.provider_id=p.id
         LEFT JOIN hs_mm.cost_receipts c ON c.attempt_id=a.id WHERE a.request_id=%s ORDER BY a.attempt_no""",
        order.request_id,
        many=True,
    ) == [("osprey", "rejected", None), ("dreamkey", "succeeded", amount)]
    print(
        "PASS Osprey 429 -> DreamKey accepted, 2 channel attempts, 1 order, 1 synthetic receipt and 1 capture"
    )

    unknown = submit("timeout")
    send(worker.claim(unknown.task_id), httpx.ReadTimeout("ambiguous"), "osprey")
    retry = worker.claim(unknown.task_id)
    assert retry.work == "reconcile" and retry.channel_id == first.channel_id
    assert query(
        "SELECT count(*) FROM hs_mm.attempts WHERE request_id=%s", unknown.request_id
    ) == (1,)
    query(
        """UPDATE hs_mm.channel_health SET state='open',probe_after=now()+interval '1 hour'
             WHERE channel_id=%s""",
        first.channel_id,
    )
    assert query("SELECT hs_mm.pick_route(%s)", cap) == query(
        "SELECT route_id FROM hs_mm.attempts WHERE id=%s", second.attempt_id
    )
    assert query(
        "SELECT state FROM hs_mm.reservations WHERE request_id=%s", unknown.request_id
    ) == ("held",)
    query(
        """UPDATE hs_mm.channel_health SET state='open',probe_after=now()+interval '1 hour'
             WHERE channel_id=%s""",
        second.channel_id,
    )
    assert query("SELECT hs_mm.pick_route(%s)", cap) == (None,)
    print(
        "PASS unknown POST -> reconcile only; no backup send, original hold retained; open circuit exclusion"
    )
