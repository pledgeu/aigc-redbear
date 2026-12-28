"""Exercise the Osprey adapter with synthetic HTTP replies only."""

import json
import logging
from hashlib import sha256

import httpx
import pytest

from applications.hidata_aiend.src.provider.osprey import seedance25 as osprey
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.providers import dreamkey
from applications.shared.observability.logging_config import JsonLogFormatter

from . import test_osprey_seedance25 as provider_tests
from .test_osprey_seedance25 import complete, step

transport = provider_tests.transport


@pytest.mark.parametrize("draft", [True, False])
def test_forbidden_without_id_does_not_imply_invalid_parameters(transport, evidence, draft):
    calls, replies = transport
    replies.append((403, {"error": {"code": "AccessDenied", "message": "draft task not found: private-marker"}}))
    options = {"draft_task_id": "private-marker", "_draft_channel": "osprey"} if draft else {}
    with pytest.raises(BusinessException) as exc:
        step(duration=None, resolution="4k", provider_options=options)
    assert len(calls) == 1 and exc.value.submission_rejected
    assert exc.value.provider_error["provider_error_code"] == "GENERATION_ACCESS_DENIED"
    assert exc.value.provider_error["error_code"] == "GENERATION_ACCESS_DENIED"
    assert exc.value.provider_error["upstream_http_status"] == 403
    event, = (item for item in evidence() if item["event"] == "submit")
    assert event["task_sha256"] is None
    assert event["rejection_hints"] == ["draft", "access", "not_found"]
    assert "private-marker" not in json.dumps(event) + exc.value.message


@pytest.fixture
def evidence(caplog):
    caplog.set_level(logging.INFO, logger=osprey.__name__)

    def read():
        events = []
        for record in caplog.records:
            message = record.getMessage()
            if not message.startswith("hs_seedance25 "):
                continue
            assert logging.Formatter("%(message)s").format(record) == message
            assert json.loads(JsonLogFormatter().format(record))["message"] == message
            events.append(json.loads(message.split(" ", 1)[1]))
        return events

    return read


@pytest.mark.parametrize("case", [
    "matched", "non_draft", "direct", "missing_id", "accepted", "nested_id", "moderation",
    "different_id", "different_model", "different_path", "different_status",
    "different_type", "charged", "bool_quota", "not_balance", "sufficient", "mixed", "malformed_other", "invalid_json", "timeout",
])
def test_4k_draft_forbidden_requires_correlated_precharge_evidence(transport, monkeypatch, caplog, evidence, case):
    trace = "private-gateway-request-456"
    secret = "private-provider-token-123"
    monkeypatch.setenv(osprey.KEY, secret)
    refusal = "status_code=403, 预扣费额度失败, 用户剩余额度: ¥3.125142, 需要预扣费额度: ¥80.238671"
    rejection = {"error": {"code": "permission_denied", "message": refusal if case == "direct" else "forbidden"}}
    if case == "accepted":
        rejection["id"] = "task_accepted"
    if case == "nested_id":
        rejection["data"] = {"task_id": "task_ambiguous"}
    if case == "moderation":
        rejection["error"]["code"] = "ContentRisk"
    details = {"status_code": 403, "request_path": "/doubao/api/v3/contents/generations/tasks"}
    entry = dict(request_id=trace, type=5, model_name=dreamkey.MODEL_ID, quota=0, content=refusal)
    entry.update({
        "different_id": {"request_id": trace + "-other"},
        "different_model": {"model_name": "other-model"},
        "different_type": {"type": 2},
        "charged": {"quota": 1},
        "bool_quota": {"quota": False},
        "not_balance": {"content": "该账户没有该模型的访问权限"},
        "sufficient": {"content": refusal.replace("3.125142", "80.238671")},
    }.get(case, {}))
    if case == "different_path":
        details["request_path"] = "/api/v3/contents/generations/tasks"
    if case == "different_status":
        details["status_code"] = 429
    entry["other"] = "{" if case == "malformed_other" else json.dumps(details)
    calls = []

    def send(method, url, **kwargs):
        calls.append((method, url))
        assert kwargs["headers"]["Authorization"] == "Bearer " + secret
        assert kwargs["follow_redirects"] is False and kwargs["trust_env"] is False
        if method == "POST":
            headers = {} if case == "missing_id" else {"x-oneapi-request-id": trace}
            return httpx.Response(403, headers=headers, json=rejection)
        if case == "timeout":
            raise httpx.ReadTimeout("private-timeout")
        if case == "invalid_json":
            return httpx.Response(200, content=b"{")
        rows = [entry, {**entry, "quota": 1}] if case == "mixed" else [entry]
        return httpx.Response(200, json={"success": True, "data": rows})

    monkeypatch.setattr(httpx, "request", send)
    options = {} if case == "non_draft" else {"draft_task_id": "private-draft", "_draft_channel": "osprey"}
    params = dict(duration=None, resolution="4k", provider_options=options)
    if case == "accepted":
        assert step(**params)["provider_task_id"] == "task_accepted"
    else:
        with pytest.raises(BusinessException) as exc:
            step(**params)
        err = exc.value
        if case == "nested_id":
            assert not err.submission_rejected and err.status_code == 424
        elif case == "moderation":
            assert err.submission_rejected and "CONTENT_POLICY_VIOLATION" in err.message
        else:
            confirmed = case in ("matched", "non_draft", "direct")
            code = "PROVIDER_BALANCE_INSUFFICIENT" if confirmed else "GENERATION_ACCESS_DENIED"
            assert err.submission_rejected and err.provider_error["error_code"] == code
            if case != "missing_id":
                event, = (item for item in evidence() if item["event"] == "refusal")
                assert event["request_sha256"] == sha256(trace.encode()).hexdigest()
                assert event["insufficient_hold"] is confirmed
    expected = [("POST", osprey.TASKS)]
    if case not in ("direct", "missing_id", "accepted", "nested_id", "moderation"):
        expected.append(("GET", "https://open.ospreyai.cn/api/log/token"))
    assert calls == expected
    logs = "".join(JsonLogFormatter().format(r) for r in caplog.records if r.name == osprey.__name__)
    if case != "accepted":
        logs += err.message + str(err.provider_error)
    assert not any(v in logs for v in (trace, secret, "private-draft", "3.125142", "80.238671", "private-timeout"))


def test_outbound_hash_and_matched_receipt_are_safe_in_both_log_formats(transport, evidence):
    calls, replies = transport
    prompt = "湖面上的测试纸船 🌅"
    task_id = "private-task-01"
    internal = "private-marker"
    replies.extend(
        [
            (200, {"id": task_id}),
            (200, {"id": task_id, "status": "running"}),
            (
                200,
                complete(
                    id=task_id,
                    status="SUCCEEDED",
                    seed=0,
                    generate_audio=False,
                    priority=9,
                    execution_expires_after=3600,
                    service_tier="default",
                    safety_identifier=internal,
                    extra=internal,
                    tools=[{"type": "web_search"}],
                    content={
                        "video_url": "https://example.test/video.mp4?key=" + internal,
                        "last_frame_url": "https://example.test/last.jpg",
                    },
                ),
            ),
        ]
    )
    job = step(
        prompt=prompt,
        ratio="1:1",
        seed=0,
        generate_audio=False,
        return_last_frame=True,
        provider_options={
            "priority": 9,
            "execution_expires_after": 3600,
            "safety_identifier": internal,
            "web_search": True,
            "callback_url": "https://example.test/callback",
        },
    )
    job = step(job)
    assert len(evidence()) == 1
    assert step(job)["state"] == "completed"
    sent, result = evidence()
    assert (sent["event"], result["event"]) == ("submit", "receipt")
    assert sent["task_sha256"] == result["task_sha256"] == sha256(task_id.encode()).hexdigest()
    raw = calls[0][2]["content"]
    payload = json.loads(raw)
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    assert sent["body_sha256"] == sha256(raw).hexdigest() and sent["body_bytes"] == len(raw)
    assert sent["canonical_sha256"] == sha256(canonical).hexdigest()
    assert sent["prompt_sha256"] == sha256(prompt.encode()).hexdigest()
    assert sent["fields"] == sorted(payload)
    assert sent["roles"] == ["text"]
    assert sent["parameters"] == {
        "model": dreamkey.MODEL_ID,
        "duration": 4,
        "resolution": "480p",
        "ratio": "1:1",
        "output_format": "mp4",
        "draft": False,
        "seed": 0,
        "priority": 9,
        "service_tier": "default",
        "execution_expires_after": 3600,
        "generate_audio": False,
        "watermark": False,
        "return_last_frame": True,
        "web_search": True,
    }
    # The provider need not echo the watermark or the request to include a last frame.
    assert result["parameters"] == {
        k: v for k, v in sent["parameters"].items() if k not in {"watermark", "return_last_frame"}
    }
    assert result["video"] and result["last_frame"] and result["total_tokens"] == 38800
    assert result["mismatches"] == [] and result["status"] == "succeeded"
    assert not any(
        value in str(evidence()) for value in (task_id, prompt, internal, "example.test", "Bearer", "primary")
    )


@pytest.mark.parametrize("change", ["swapped", "wrong_role", "other_url", "extra_content"])
def test_reject_equal_count_media_substitution_before_submission(transport, monkeypatch, change):
    calls, _ = transport
    original = dreamkey.build_params

    def mutate(request, context):
        data = original(request, context)
        content = data["content"]
        if change == "swapped":
            content[1], content[2] = content[2], content[1]
        elif change == "wrong_role":
            content[2]["role"] = "first_frame"
        elif change == "other_url":
            content[1]["image_url"]["url"] = "https://example.test/unrelated.jpg"
        else:
            content[1]["extra"] = "forbidden"
        return data

    monkeypatch.setattr(dreamkey, "build_params", mutate)
    with pytest.raises(BusinessException) as error:
        step(
            images=[
                {"role": "first_frame", "url": "https://example.test/start.jpg"},
                {"role": "last_frame", "url": "https://example.test/end.jpg"},
            ]
        )
    assert error.value.submission_rejected and not calls


def test_mixed_media_and_draft_identifiers_are_not_logged(transport, evidence):
    _, replies = transport
    replies.extend([(200, {"id": "media"}), (200, {"id": "draft"})])
    step(
        images=[{"role": "reference_image", "url": "https://example.test/start.jpg"}],
        videos=["https://example.test/clip.mp4"],
        audios=["https://example.test/voice.wav"],
        provider_options={"omni_reference_task_type": "reference"},
    )
    step(
        duration=None,
        resolution="1080p",
        provider_options={"draft_task_id": "private-example-id", "_draft_channel": "osprey"},
    )
    mixed, draft = evidence()
    assert mixed["roles"] == ["text", "reference_image", "reference_video", "reference_audio"]
    assert mixed["parameters"]["omni_reference_task_type"] == "reference"
    assert draft["roles"] == ["draft_task"] and draft["prompt_sha256"] is None
    assert not any(k in str(evidence()) for k in ("private-example-id", "https://", "example.test"))


@pytest.mark.parametrize("mode,echo", [("edit", "edit"), ("auto", "extend"), ("reference", None)])
def test_optional_receipt_fields_only_keep_actual_echoes(transport, evidence, mode, echo):
    _, replies = transport
    options = {"omni_reference_task_type": echo, "watermark": False, "return_last_frame": True}
    replies.extend([(200, {"id": "task_cn"}), (200, complete(**options))])
    job = step(
        videos=["https://example.test/clip.mp4"], ratio="adaptive", duration=-1 if mode == "edit" else 4,
        return_last_frame=True, provider_options={"omni_reference_task_type": mode},
    )
    metadata = step(job)["result"]["provider_metadata"]
    receipt = evidence()[-1]
    assert receipt["mismatches"] == []
    for key, value in options.items():
        if value is None:
            assert key not in metadata and key not in receipt["parameters"]
        else:
            assert metadata[key] == receipt["parameters"][key] == value
            assert type(metadata[key]) is type(value)


@pytest.mark.parametrize("echo", [{}, {"omni_reference_task_type": "private-input", "watermark": 0, "return_last_frame": "true"}])
def test_legacy_job_never_invents_unreported_or_malformed_options(transport, evidence, echo):
    _, replies = transport
    replies.extend([(200, {"id": "task_cn"}), (200, complete(**echo))])
    job = step(return_last_frame=True)
    job["provider_state"].pop("expected_fields")
    metadata = step(job)["result"]["provider_metadata"]
    fields = {"watermark", "return_last_frame", "omni_reference_task_type"}
    assert fields.isdisjoint(metadata) and fields.isdisjoint(evidence()[-1]["parameters"])


@pytest.mark.parametrize("echo", ["edit", "auto", "private-input", 1])
def test_explicit_mode_conflict_rechecks_the_accepted_task(transport, evidence, echo):
    calls, replies = transport
    replies.extend([(200, {"id": "task_cn"}), (200, complete(omni_reference_task_type=echo)),
                    (200, complete(omni_reference_task_type="extend"))])
    job = step(videos=["https://example.test/clip.mp4"], ratio="adaptive",
               provider_options={"omni_reference_task_type": "extend"})
    with pytest.raises(BusinessException) as error:
        step(job)
    assert error.value.status_code == 502 and not error.value.provider_error.get("terminal")
    assert evidence()[-1]["mismatches"] == ["omni_reference_task_type"]
    assert "private-input" not in str(evidence())
    assert step(job)["state"] == "completed"
    assert [(m, url) for m, url, _ in calls] == [
        ("POST", osprey.TASKS), ("GET", osprey.TASKS + "/task_cn"), ("GET", osprey.TASKS + "/task_cn")
    ]


@pytest.mark.parametrize("value", [1, "00038800", 2**63 - 1, str(2**63 - 1)])
def test_token_evidence_matches_settlement_integer(transport, evidence, value):
    _, replies = transport
    replies.extend([(200, {"id": "task_cn"}), (200, complete(usage={"total_tokens": value}))])
    usage = step(step())["result"]["usage"]
    assert type(usage["total_tokens"]) is int
    assert usage["total_tokens"] == evidence()[-1]["total_tokens"] == int(value)
    assert usage["provider_cost_cny"] == str(dreamkey.cost(int(value), "480p", False))


@pytest.mark.parametrize("value", [
    None, False, True, 0, -1, 1.0, 1.5, 2**63, str(2**63), "0", "1e3", "42.0", "+1", " 1", "1\n",
    "１２", "1_000", "12345678901234567890", [], {},
])
def test_invalid_token_receipt_never_settles_or_changes_channel(transport, evidence, value):
    calls, replies = transport
    replies.extend([(200, {"id": "task_cn"}), (200, complete(usage={"total_tokens": value})), (200, complete())])
    job = step()
    with pytest.raises(BusinessException) as error:
        step(job)
    assert error.value.status_code == 502 and not error.value.provider_error.get("terminal")
    receipt = evidence()[-1]
    assert receipt["mismatches"] == ["total_tokens"] and receipt["total_tokens"] is None
    assert step(job)["result"]["usage"]["total_tokens"] == 38800
    assert [(m, url) for m, url, _ in calls] == [
        ("POST", osprey.TASKS), ("GET", osprey.TASKS + "/task_cn"), ("GET", osprey.TASKS + "/task_cn")
    ]


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("seed", False),
        ("duration", 4.0),
        ("draft", 0),
        ("generate_audio", 1),
        ("output_format", "private-input"),
        ("ratio", "private-input"),
        ("resolution", "1080p"),
    ],
)
def test_uppercase_success_cannot_bypass_receipt_checks(transport, evidence, key, value):
    calls, replies = transport
    replies.extend([(200, {"id": "task_cn"}), (200, complete(status="SUCCEEDED", **{"seed": 0, key: value}))])
    job = step(ratio="1:1", seed=0)
    with pytest.raises(BusinessException) as error:
        step(job)
    assert error.value.status_code == 502 and [row[0] for row in calls] == ["POST", "GET"]
    assert evidence()[-1]["mismatches"] == [key]
    assert "private-input" not in str(evidence())


def test_ambiguous_submission_logged_without_second_post(transport, evidence):
    calls, replies = transport
    replies.append(httpx.ReadTimeout("private-transport-error"))
    with pytest.raises(BusinessException):
        step()
    (event,) = evidence()
    assert event["transport"] == "uncertain" and event["task_sha256"] is None and len(calls) == 1
    assert "private-transport-error" not in str(event)


def test_adaptive_pixel_ratio_from_real_480p_shape(transport, evidence):
    from applications.hidata_backend.hidata_common_backend.src.service.seedance_public import (
        receipt_fields,
    )

    _, replies = transport
    replies.extend([(200, {"id": "task_cn"}), (200, complete(ratio="427:240"))])
    job = step(ratio="adaptive")
    assert step(job)["state"] == "completed"
    sent, reply = evidence()
    assert sent["parameters"]["ratio"] == "adaptive"
    assert reply["parameters"]["ratio"] == "427:240"
    assert receipt_fields({"ratio": "427:240"}) == {"ratio": "427:240"}
    assert "427:240" not in dreamkey.PARAMETERS["ratio"]["enum"]


@pytest.mark.parametrize("bad", [None, "1:0", "0:1", "-1:1", "9999:9999", "2000:1", "42:42\n", "4:3?key", {"n": 1}])
def test_real_ratio_must_be_bounded_positive_integers(bad):
    from applications.hidata_backend.hidata_common_backend.src.service.seedance_public import (
        receipt_fields,
    )

    assert "ratio" not in osprey._parameters({"ratio": bad})
    assert "ratio" not in receipt_fields({"ratio": bad})
