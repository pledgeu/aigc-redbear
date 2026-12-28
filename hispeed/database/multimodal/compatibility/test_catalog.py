"""Synthetic contracts only. Run as a separate process to isolate Django settings."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import UUID

from database.multimodal import stages
from database.multimodal.compatibility import catalog


class Classification(unittest.TestCase):
    def test_text_task_needs_media_evidence(self):
        card = {"category": "chat", "file_inputs": {"max_files": 1, "roles": [{"type": "video", "max_count": 1}]}}
        runtime = SimpleNamespace(catalog=card)
        self.assertEqual(catalog.classify("text", runtime), "media_to_text")
        card["file_inputs"]["max_files"] = 0
        self.assertEqual(catalog.classify("text", runtime), "no_media_binding")
        card["category"] = "embedding"
        self.assertEqual(catalog.classify("text", runtime), "non_media_service")
        card["category"] = "rerank"
        self.assertEqual(catalog.classify("text", runtime), "non_media_service")

    def test_audio_to_text_and_unbound(self):
        card = {"category": "audio", "file_inputs": {"max_files": 1, "roles": [{"type": "audio", "max_count": 1}]}}
        runtime = SimpleNamespace(catalog=card)
        self.assertEqual(catalog.classify("text", runtime), "audio_to_text")
        self.assertEqual(catalog.classify("text", None), "unclassified")

    def test_denies_python_sockets(self):
        with self.assertRaises(RuntimeError):
            catalog.deny_external("socket.connect", ())


def fixtures():
    from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
    from applications.hidata_backend.hidata_common_backend.src.model.open_media_connection_model import OpenMediaConnection
    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenModelPublication
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
    from applications.hidata_backend.hidata_common_backend.src.service.open_publication_version_service import record_initial

    SystemConfig.objects.create(config_key="generation_pricing_policy",
        config_value=dict(point_value_cny="0.01", target_margin_rate="0.1", usd_cny_rate="7"))
    media = AiProvider.objects.create(code="open_media_v1", name="mock")
    pricing = dict(version=1, currency="CNY", cost_basis="effective", enabled=True,
        quote_rule={"strategy": "provider_quote"}, settlement_rule={"strategy": "provider_quote"})
    for i, (name, family, params) in enumerate([
        ("image", "image", {}),
        ("tts", "audio", {"voice": {"required": True, "type": "enum", "enum": ["x"]}}),
        ("whisper-1", "audio", {"audio": {"type": "upload", "required": True}}),
        ("chat", "chat", {}),
        ("media-chat", "chat", {"attachments": {"type": "upload"}}),
        ("video", "video", {"mode": {"type": "enum", "enum": ["first-frame"], "default": "first-frame"},
                            "images": {"type": "upload"}}),
        ("excluded", "embedding", {}),
    ]):
        card = catalog.runtime_proto.compile_card({"name": name, "type": family, "param_schema": params}, {"name": name})
        model = AiModel.objects.create(provider=media, code=f"openmedia-{i}", name=name, model_type=card["kind"],
            input_types=["image", "audio", "video", "text"], output_types=[card["kind"]], pricing_config=pricing)
        conn = OpenMediaConnection.objects.create(label=name, task_type=card["task_type"], catalog=card,
            protocol=catalog.runtime_proto.PROTOCOL, encrypted_key="sentinel_should_not_leave_database",
            base_url="https://upstream.invalid", upstream_model=name, prompt_field=card["prompt_field"],
            parameter_map=card["parameter_map"])
        pub = OpenModelPublication.objects.create(public_id=name, model=model, display_name=name,
            open_media_connection_id=conn.pk, task_type=card["task_type"], parameters=card["input_schema"]["properties"],
            input_schema=card["input_schema"], defaults=card["defaults"], enabled=True)
        record_initial(pub)
    native = catalog.dreamkey
    provider = AiProvider.objects.create(code="dreamkey", name="mock")
    model = AiModel.objects.create(provider=provider, code=native.CODE, name="mock", model_type="video",
        input_types=["text"], output_types=["video"], pricing_config=native.pricing())
    pub = OpenModelPublication.objects.create(public_id=native.CODE, model=model, display_name="mock",
        task_type="text_to_video", input_schema=native.input_schema(), enabled=True)
    record_initial(pub, retail_multiplier="1.6")


def check_candidate():
    from django.db import transaction
    from applications.hidata_backend.hidata_common_backend.src.service import (
        open_platform_service as api, open_compat_service as wave)
    from applications.hidata_backend.hidata_common_backend.src.schema.open_platform_schema import GenerationRequest

    caller = api.Caller(0, UUID(int=0))
    assert api._media_pilot(0) and api._media_pilot(2**63 - 1)

    def denied(status, func, *args, **kwargs):
        try:
            func(*args, **kwargs)
        except api.OpenError as error:
            assert error.status == status, error.code
            return
        raise AssertionError("expected a blocked request")

    def body(model, role=None, **params):
        files = [dict(role=role, file_id=1)] if role else []
        return GenerationRequest(model=model, prompt="test", parameters=params, input_files=files)

    assert api.model(0, "media-chat")["file_inputs"]["min_files"] == 1
    denied(404, api.model, 0, "chat")
    denied(404, api.model, 0, "excluded")
    denied(404, wave.request_input, caller, "hispeed/chat", {"prompt": "test"})
    with transaction.atomic(), patch.object(api, "require_app_files"), patch.object(api, "validate_owned_file_types"), \
            patch.object(api.GenerateService, "_quote_prepared_request", return_value=(None, None)) as probe:
        for lock in (False, True):
            for item in [body("image"), body("tts", voice="x"), body("whisper-1", "supplier_audio"),
                         body(catalog.dreamkey.MODEL_ID), body("media-chat", "supplier_attachments_video")]:
                api._prepare(caller, item, lock=lock)
        assert probe.call_count == 10
        denied(422, api._prepare, caller, body("media-chat", "supplier_attachments_video", messages=[{}]))
        denied(422, api._prepare, caller, body("media-chat", "supplier_attachments_video"), require_chat=True)
        denied(422, api.quote, caller, body("media-chat"))
        flat, _ = wave.request_input(caller, "hispeed/media-chat", {"prompt": "test"})
        denied(422, api.quote, caller, flat)
        with patch.object(api, "_reserve_generation", return_value=(SimpleNamespace(), True)), \
                patch.object(api, "enforce_submission_limits"):
            denied(422, api.create, caller, flat, "test-only")
            denied(422, api.create, caller, body("chat"), "test-only", require_chat=True)
        assert probe.call_count == 10
        with patch.object(api, "_reserve_generation", return_value=(SimpleNamespace(request_hash="prior"), False)), \
                patch.object(api.reads, "one", return_value={"task_id": "old"}) as replay:
            assert api.create(caller, body("chat"), "test-only", request_fingerprint="prior",
                              require_chat=True) == {"task_id": "old"}
            assert replay.call_count == 1
        transaction.set_rollback(True)


def verify(candidate):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    from applications.hidata_backend.hidata_common_backend.src.model.open_media_connection_model import OpenMediaConnection
    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenModelPublication
    fixtures()
    with CaptureQueriesContext(connection) as log:
        report = catalog.run()
    print(json.dumps(report))
    assert not report["issues"]
    assert report["counts"]["passed"] == 6 and report["counts"]["excluded"] == 2
    assert report["counts"]["samples_with_files"] == 3
    assert report["local_quotes"] == {"native_calculation": 1, "simulated_estimate": 5}
    assert report["default_acl"]["audio_to_text"]["native_denied_422"] == 1
    assert report["default_acl"]["media_to_text"]["only_generic_attachments"] == 1
    assert report["default_acl"]["non_media_service"]["openai_listed"] == 0
    assert all(q["sql"].split()[0] in {"SELECT", "SET", "BEGIN", "ROLLBACK"} for q in log)
    assert not connection.in_atomic_block
    if candidate:
        assert not report["policy_blockers"]
        assert report["default_acl"]["serialized_items"] == report["default_acl"]["wavespeed_available"] == 6
        assert report["default_acl"]["non_media_service"]["native_denied_422"] == 1
        assert report["default_acl"]["no_media_binding"]["listed"] == 0
        assert report["default_acl"]["media_to_text"]["openai_listed"] == 0
        check_candidate()
        return
    assert report["policy_blockers"] == {"native_without_media": 2, "chat_without_media": 2}
    assert report["default_acl"]["non_media_service"]["native_denied_422"] == 1
    OpenMediaConnection.objects.filter(upstream_model="tts").update(encrypted_key="")
    OpenModelPublication.objects.filter(public_id="image").update(active_version=2)
    with connection.cursor() as c:
        c.execute("""INSERT INTO hs_mm.model_aliases SELECT 'video', id, true
                     FROM hidata_common.open_model_publications WHERE public_id='tts'""")
    report = catalog.run()
    print(json.dumps(report))
    assert "upstream.invalid" not in json.dumps(report) and "sentinel" not in json.dumps(report)
    assert report["issues"] == dict(alias_conflict=1, catalog_or_alias=1, connector=1, active_version=1)
    assert report["counts"]["passed"] == 3 and report["counts"]["blocked"] == 3
    # A row hidden from discovery is still directly addressable. Check real model access too.
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
    from applications.hidata_backend.hidata_common_backend.src.service.model_access_service import access_key
    SystemConfig.objects.create(config_key="hispeed.hidden.chat", config_value={"hidden": True, "public_id": "chat"})
    report = catalog.run()
    assert report["default_acl"]["no_media_binding"]["listed"] == 0
    assert report["policy_blockers"]["native_without_media"] == 2
    SystemConfig.objects.create(config_key=access_key("openmedia-3"), config_value={"is_hidden": True})
    report = catalog.run()
    assert report["default_acl"]["no_media_binding"]["native_denied_404"] == 1
    assert report["policy_blockers"]["native_without_media"] == 1


def temporary_cluster(bindir, candidate):
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="hsmm-matrix-") as tmp:
        env = dict(HOME=tmp, PATH=f"{bindir}:/usr/bin:/bin", LC_ALL="C", PGPASSFILE="/dev/null")
        data = Path(tmp) / "pg"
        def run(cmd, *args):
            subprocess.run([bindir / cmd, *args], check=True, env=env, stdout=subprocess.DEVNULL)
        run("initdb", "-D", data, "-U", stages.OWNER, "--auth-local=trust", "--auth-host=reject", "--no-locale", "-E", "UTF8")
        run("pg_ctl", "-w", "-D", data, "-l", Path(tmp) / "server.log", "-o",
            f"-h '' -k {tmp} -p {stages.PORT} -c unix_socket_permissions=0700", "start")
        try:
            args = ["-h", tmp, "-p", stages.PORT, "-U", stages.OWNER]
            run("createdb", *args, stages.DB)
            stages.configure(tmp)
            if candidate:
                os.environ["HISPEED_MEDIA_PILOT_UIDS"] = "all"
                # Keep the real checkout untouched. Only this Django process imports the patched file.
                from applications.hidata_backend.hidata_common_backend.src import service
                src = Path("applications/hidata_backend/hidata_common_backend/src/service/open_platform_service.py")
                local = Path(tmp) / src
                local.parent.mkdir(parents=True)
                shutil.copyfile(stages.ROOT / src, local)
                subprocess.run(["git", "apply", "--no-index", Path(__file__).with_name("media-only.patch")],
                               cwd=tmp, env=env, check=True)
                service.__path__.insert(0, str(local.parent))
                from applications.hidata_backend.hidata_common_backend.src.service import open_platform_service as api
                assert Path(api.__file__).resolve() == local.resolve()
            stages.create_schema(tmp, False)
            for name in ("05_preflight.sql", "10_catalog.sql"):
                run("psql", "-XqAt", *args, "-d", stages.DB, "-v", "ON_ERROR_STOP=1", "-f", stages.HERE / name)
            from django.db import connections
            try:
                with patch("socket.socket.connect", side_effect=RuntimeError("network denied")):
                    verify(candidate)
            finally:
                connections.close_all()
        finally:
            run("pg_ctl", "-D", data, "-m", "immediate", "-w", "stop")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("assertions must be enabled")
    candidate = "--candidate" in sys.argv
    if candidate:
        sys.argv.remove("--candidate")
    if len(sys.argv) == 2:
        temporary_cluster(Path(sys.argv.pop()), candidate)
    elif candidate:
        raise SystemExit("supply a PostgreSQL bindir")
    unittest.main()
