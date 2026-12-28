"""Real MP3 encode, private download and idempotent delivery of paid music results."""
import base64
import json
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from django.db.models import Sum

from applications.hidata_backend.hidata_common_backend.tests.test_hispeed_supplier_runtime import (
    auth, chain, environment, generation, import_supplier, make_app, supplier_runtime, tick,  # noqa: F401
)
from applications.hidata_backend.hidata_common_backend.src.config.oss_client import oss_client
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask, GenerateTaskOutput
from applications.hidata_backend.hidata_common_backend.src.service import open_music_encoding as music
from applications.shared import public_media


def tone(path, options):
    subprocess.run([
        music.media_executable("ffmpeg"), "-v", "error", "-nostdin", "-f", "lavfi",
        "-i", "sine=frequency=440:duration=1.2:sample_rate=48000", "-c:a", "libmp3lame", *options, str(path),
    ], check=True, timeout=10)
    return path.read_bytes()


def probe(path):
    info = subprocess.check_output([
        music.media_executable("ffprobe"), "-v", "error", "-of", "json",
        "-show_entries", "stream=codec_name,bit_rate,sample_rate,duration", str(path),
    ], timeout=10)
    return json.loads(info)["streams"][0]


def publish_music(manager, state):
    state["cards"].append({"name": "music", "type": "audio", "param_schema": {
        "operation": {"type": "enum", "enum": ["generate", "extend"], "default": "generate"},
        "bitrate": {"type": "enum", "enum": ["128000", "192000", "256000"], "default": "256000"},
        "sample_rate": {"type": "enum", "enum": ["44100", "48000"], "default": "44100"},
    }})
    import_supplier(manager)


def test_mp3_encoding_and_provider_result_recovery(supplier_runtime, chain, monkeypatch, tmp_path):
    env, manager, calls, state = supplier_runtime
    publish_music(manager, state)
    _, key = make_app(env, "music")
    headers = {**auth(key), "Idempotency-Key": "one-song-encoding"}
    body = {"model": "music", "prompt": "hello", "parameters": {"sample_rate": "44100", "bitrate": "256000"}}
    path = "/api/open/v1/generations"
    response = env.external.post(path, headers=headers, json=body)
    assert response.status_code == 202, response.text
    task = GenerateTask.objects.get(task_id=response.json()["task_id"])
    assert task.result_summary["_provider_job"]["route"]["music_mp3"] == {"sample_rate": 44100, "bitrate": 256000}
    cloud = chain[-1]
    uploads = []

    def save(request):
        assert request.acl == "private" and request.content_type == "audio/mpeg" and request.key.endswith(".mp3")
        cloud[request.key] = request.body.read()
        assert len(cloud[request.key]) == request.content_length
        uploads.append(request.key)

    monkeypatch.setattr(oss_client, "put_object", save)
    pool = Mock()
    malformed = Mock(status=200, headers={"Content-Type": "audio/mpeg"})
    malformed.stream.return_value = [b"bad MP3"]
    original = tone(tmp_path / "vbr.mp3", ["-q:a", "3"])
    real = Mock(status=200, headers={"Content-Type": "audio/mpeg", "Content-Length": str(len(original))})
    real.stream.return_value = [original]
    pool.return_value.request.side_effect = [malformed, real]
    monkeypatch.setattr(public_media.urllib3, "HTTPSConnectionPool", pool)
    monkeypatch.setattr(public_media, "resolve_public_address", lambda *a, **kw: "93.184.216.34")
    generation.GenerateService.execute_task(task.pk)
    tick(task)
    assert task.status == "pending" and task.result_summary["_provider_job"]["phase"] == "completed"
    assert not uploads and not GenerateTaskOutput.objects.exists()
    env.wallet.refresh_from_db()
    assert env.wallet.frozen_balance == 5 and task.cost_point == 0
    previous = list(calls)
    tick(task)
    assert task.status == "success", task.result_summary
    assert calls == previous and len([c for c in calls if c[1] == "/api/v1/model-runtime/invoke"]) == 1
    assert task.cost_point == 2 and len(uploads) == 1
    output = GenerateTaskOutput.objects.get(task=task)
    assert output.metadata["transcoded"] and output.file.mime_type == "audio/mpeg"
    result = env.external.get(response.json()["status_url"], headers=headers).json()
    data = env.external.get(result["outputs"][0]["url"], headers=headers)
    assert data.status_code == 200 and data.headers["content-type"] == "audio/mpeg"
    assert data.content == cloud[uploads[0]]
    target = tmp_path / "result.mp3"
    target.write_bytes(data.content)
    stream = probe(target)
    assert (stream["codec_name"], stream["sample_rate"], stream["bit_rate"]) == ("mp3", "44100", "256000")
    assert float(stream["duration"]) == pytest.approx(1.2, abs=0.08)
    assert env.external.post(path, headers=headers, json=body).json()["task_id"] == task.task_id
    assert len(uploads) == 1 and PointTransaction.objects.aggregate(n=Sum("change_amount"))["n"] == -2
    env.wallet.refresh_from_db()
    assert env.wallet.frozen_balance == 0


@pytest.mark.parametrize("parameters", [{}, {"operation": "extend", "bitrate": "192000"}])
def test_implicit_defaults_and_non_generation_keep_the_original_delivery(supplier_runtime, monkeypatch, parameters):
    env, manager, _, state = supplier_runtime
    publish_music(manager, state)
    app, _ = make_app(env, "music")
    monkeypatch.setattr(music, "media_executable", Mock(side_effect=AssertionError("must not need FFmpeg")))
    body = {"model": "music", "prompt": "hello", "parameters": parameters}
    response = env.client.post(app + "/generations", json=body, headers={"Idempotency-Key": "original-music"})
    assert response.status_code == 202, response.text
    task = GenerateTask.objects.get(task_id=response.json()["task_id"])
    assert "music_mp3" not in task.result_summary["_provider_job"]["route"]
    generation.GenerateService.execute_task(task.pk)
    tick(task)
    assert task.status == "success"
    assert not GenerateTaskOutput.objects.get(task=task).metadata.get("transcoded")


def test_matching_mp3_is_bit_exact_and_only_requested_fields_are_changed(tmp_path):
    raw = tone(tmp_path / "original.mp3", ["-b:a", "192000"])
    item = {"b64_json": base64.b64encode(raw).decode()}
    tracks = music.prepare_tracks({"audios": [item, item]}, {"bitrate": 192000}, tmp_path)
    assert all(p.read_bytes() == raw and info["transcoded"] is False for p, info in tracks)
    path, info = music._encode(tracks[0][0], tmp_path / "changed.mp3", {"bitrate": 128000})
    assert info["transcoded"] and probe(path)["sample_rate"] == "48000" and probe(path)["bit_rate"] == "128000"


def test_non_runtime_music_and_other_audio_are_excluded():
    options = {"sample_rate": "44100", "bitrate": "128000"}
    legacy = SimpleNamespace(protocol="token6688_v1", upstream_model="music")
    other = SimpleNamespace(protocol=music.PROTOCOL, upstream_model="speech")
    assert music.requested_mp3(legacy, options, options) is None
    assert music.requested_mp3(other, options, options) is None


def test_no_external_protocol_or_oversized_input_reaches_encoder(monkeypatch, tmp_path):
    runner = Mock(side_effect=AssertionError("Unexpected external process"))
    monkeypatch.setattr(subprocess, "run", runner)
    with pytest.raises(ValueError):
        music.prepare_tracks({"audios": [{"url": "file:///invalid"}]}, {"sample_rate": 48000}, tmp_path)
    monkeypatch.setattr(music, "MAX_BYTES", 64)
    (tmp_path / "oversize").mkdir()
    with pytest.raises(ValueError):
        music.prepare_tracks({"audios": [{"base64": "A" * 500}]}, {"bitrate": 128000}, tmp_path / "oversize")
