"""Local upload -> AIEND multipart -> supplier job -> private result -> console.

Only supplier HTTP is substituted. Authentication, bytes on disk, application
scope, provider checkpoints, API serialization and settlement remain real.
"""
from io import BytesIO
import json
import subprocess
import wave

from PIL import Image
import pytest

from applications.hidata_backend.hidata_common_backend.tests.test_hispeed_supplier_runtime import supplier_runtime, import_supplier
from applications.hidata_backend.hidata_common_backend.tests.test_open_media_connections import chain, tick
from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment, make_app, auth
from applications.hidata_backend.hidata_common_backend.src.controller import open_upload_controller
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
from applications.hidata_backend.hidata_common_backend.src.service import open_local_storage as local
from applications.hidata_backend.hidata_common_backend.src.service.files_service import file_security_scanner
from applications.hidata_backend.shared.providers.open_runtime_protocol import compile_card, media_parameters, runtime_payload


@pytest.fixture
def input_runtime(supplier_runtime, monkeypatch, tmp_path):
    env, manager, calls, state = supplier_runtime
    for card in state["cards"]:
        if card["type"] == "image":
            modes = ["text-to-image", "image-edit", "multi-reference"]
        elif card["type"] == "video":
            modes = ["text-to-video", "first-frame", "first-last", "reference", "edit", "extend"]
            card["param_schema"]["videos"] = {"type": "upload", "max_items": 2}
            card["param_schema"]["audios"] = {"type": "upload", "max_items": 2}
            card["frame_reference_exclusive"] = True
        else:
            continue
        card["param_schema"].update(mode={"type": "enum", "enum": modes}, images={"type": "upload", "max_items": 2})
    import_supplier(manager)
    env.client.app.include_router(open_upload_controller.router)
    env.client.app.include_router(open_upload_controller.developer_router)
    monkeypatch.setenv("HISPEED_LOCAL_STORAGE_DIR", str(tmp_path))
    monkeypatch.setattr(local, "enabled", lambda: True)
    monkeypatch.setattr(local, "public_addresses", lambda _: ["93.184.216.34"])
    monkeypatch.setattr(file_security_scanner, "scan_stream", lambda _: "clean")
    content = BytesIO()
    Image.new("RGB", (2, 2), "blue").save(content, "PNG")
    return env, calls, state, content.getvalue()


def upload_references(env, key, kinds, tmp_path):
    inputs, sources = [], []
    for index, kind in enumerate(kinds):
        if kind == "image":
            stream = BytesIO()
            Image.new("RGB", (320, 320), "blue" if index else "red").save(stream, "PNG")
            file = (f"source-{index}.png", stream.getvalue(), "image/png")
        elif kind == "audio":
            stream = BytesIO()
            with wave.open(stream, "wb") as wav:
                wav.setparams((1, 2, 16000, 0, "NONE", ""))
                wav.writeframes(b"\0\0" * (32000 + index * 4000))
            file = (f"source-{index}.wav", stream.getvalue(), "audio/wav")
        else:
            clip = tmp_path / f"source-{index}.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=green:s=854x480:r=24:d=2",
                            "-c:v", "libx264", str(clip)], check=True)
            file = (clip.name, clip.read_bytes(), "video/mp4")
        response = env.external.post("/api/open/v1/files", headers=auth(key), files={"file": file})
        assert response.status_code == 201, response.text
        inputs.append({"file_id": response.json()["file_id"], "role": f"supplier_{kind}s"})
        sources.append(file[1])
    return inputs, sources


@pytest.mark.parametrize("kind,kinds,expected", [
    ("image", ["image"], "image-edit"),
    ("image", ["image", "image"], "multi-reference"),
    ("video", ["image"], "first-frame"),
    ("video", ["video"], "reference"),
    ("video", ["image", "video", "image"], "reference"),
    ("video", ["audio"], "reference"),
    ("video", ["audio", "image", "video", "audio"], "reference"),
])
def test_omitted_mode_uses_references_in_quote_and_supplier_request(input_runtime, tmp_path, kind, kinds, expected):
    env, calls, _, _ = input_runtime
    _, key = make_app(env, "implicit-mode")
    inputs, sources = upload_references(env, key, kinds, tmp_path)
    body = {"model": "test-" + kind, "prompt": "hello", "input_files": inputs}
    quote = env.external.post("/api/open/v1/quotes", headers=auth(key), json=body)
    assert quote.status_code == 200, quote.text
    accepted = env.external.post("/api/open/v1/generations", headers=auth(key), json=body)
    assert accepted.status_code == 202, accepted.text
    task = GenerateTask.objects.get(task_id=accepted.json()["task_id"])
    tick(task)
    uploads = [raw for _, path, raw in calls if path == "/v1/files"]
    for source, upload in zip(sources, uploads, strict=True):
        assert source in upload
    invocation, = [json.loads(raw) for _, path, raw in calls if path == "/api/v1/model-runtime/invoke"]
    estimates = [json.loads(raw)["params"] for _, path, raw in calls if path == "/v1/pricing-estimate"]
    assert estimates and all(params == invocation["params"] for params in estimates)
    assert invocation["params"]["mode"] == task.params["mode"] == expected
    for media in {"image", "video", "audio"}:
        urls = [f"https://inputs.example.test/source-{i}.png" for i, item in enumerate(kinds, 1) if item == media]
        assert invocation["params"].get(media + "s", []) == urls
    if kind == "image":
        assert invocation["operation"] == "edit" and invocation["attachments"] == invocation["params"]["images"]
    if "video" in kinds:
        assert invocation["params"]["video_total_duration_sec"] == 2
    if "audio" in kinds:
        assert invocation["params"]["audio_total_duration_sec"] == sum(
            2 + index * 0.25 for index, media in enumerate(kinds) if media == "audio")
    else:
        assert "audio_total_duration_sec" not in invocation["params"]


@pytest.mark.parametrize("kind,mode,kinds", [
    ("image", "text-to-image", ["image"]),
    ("video", "text-to-video", ["video"]),
    ("video", "first-frame", ["image", "video"]),
    ("video", "first-last", ["image", "image", "video"]),
    ("video", "first-frame", ["image", "audio"]),
    ("video", "first-last", ["audio", "image", "image"]),
    ("video", "edit", ["image"]),
    ("video", "extend", []),
])
def test_conflicting_media_mode_rejected_before_supplier_or_freeze(input_runtime, tmp_path, kind, mode, kinds):
    env, calls, _, _ = input_runtime
    _, key = make_app(env, "invalid-mode")
    inputs, _ = upload_references(env, key, kinds, tmp_path)
    before = len(calls)
    body = {"model": "test-" + kind, "prompt": "hello", "parameters": {"mode": mode}, "input_files": inputs}
    for action in ["quotes", "generations"]:
        response = env.external.post("/api/open/v1/" + action, headers=auth(key), json=body)
        assert response.status_code == 422, response.text
        assert response.json()["error"]["code"] == "invalid_parameter"
    assert len(calls) == before and not GenerateTask.objects.exists() and not PointTransaction.objects.exists()


@pytest.mark.parametrize("kind,mode", [("image", "image-edit"), ("video", "first-frame"), ("video", "first-last")])
@pytest.mark.parametrize("source", ["api", "playground"])
def test_uploaded_inputs_reach_supplier_and_results_are_visible_in_same_console(input_runtime, kind, mode, source):
    env, calls, state, raw = input_runtime
    path, key = make_app(env, "input-customer")
    other_path, other = make_app(env, "isolated")
    client = env.external if source == "api" else env.client
    base = "/api/open/v1" if source == "api" else path
    headers = auth(key) if source == "api" else {}
    count = 2 if mode == "first-last" else 1
    inputs = []
    for index in range(count):
        ticket = client.post(base + "/files/uploads", headers=headers,
            json={"filename": "frame.png", "size": len(raw), "content_type": "image/png"})
        assert ticket.status_code == 501 and File.objects.count() == index
        uploaded = client.post(base + "/files", headers=headers, files={"file": (f"frame-{index}.png", raw, "image/png")})
        assert uploaded.status_code == 201, uploaded.text
        file_id = uploaded.json()["file_id"]
        inputs.append({"file_id": file_id, "role": "supplier_images"})
        record = File.objects.get(pk=file_id)
        assert record.storage_type == "local" and record.public_url is None
        assert local._path(record.storage_path).read_bytes() == raw
        assert env.external.get(f"/api/open/v1/files/{file_id}/download").status_code == 401
        assert env.external.get(f"/api/open/v1/files/{file_id}/download", headers=auth(other)).status_code == 404
        assert env.client.get(f"{other_path}/files/{file_id}").status_code == 404
        assert env.client.get(f"{path}/files/{file_id}").json()["name"] == f"frame-{index}.png"
        preview = env.client.get(f"{path}/files/{file_id}/download")
        assert preview.status_code == 200 and preview.content == raw
        assert preview.headers["Cache-Control"] == "private, no-store"
    payload = {"model": "test-" + kind, "prompt": "hello", "parameters": {"mode": mode}, "input_files": inputs}
    quote = client.post(base + "/quotes", headers=headers, json=payload)
    assert quote.status_code == 200, quote.text
    accepted = client.post(base + "/generations", headers={**headers, "Idempotency-Key": "one-image-driven-task"}, json=payload)
    assert accepted.status_code == 202, accepted.text
    task = GenerateTask.objects.get(task_id=accepted.json()["task_id"])
    assert all(item["public_url"] is None for item in task.input_files)
    state["output_bytes"] = raw if kind == "image" else b"\x00\x00\x00\x18ftypmp42fixture-video"
    state["output_mime"] = "image/png" if kind == "image" else "video/mp4"
    tick(task)
    tick(task)
    assert task.status == "success", (task.error_message, task.result_summary)
    uploads = [content for _, url, content in calls if url == "/v1/files"]
    assert len(uploads) == count and all(raw in content for content in uploads)
    invocations = [json.loads(content) for _, url, content in calls if url == "/api/v1/model-runtime/invoke"]
    assert len(invocations) == 1
    upstream = invocations[0]
    assert upstream["params"]["mode"] == mode
    assert upstream["params"]["images"] == [f"https://inputs.example.test/source-{index + 1}.png" for index in range(count)]
    if kind == "image":
        assert upstream["operation"] == "edit" and upstream["attachments"] == upstream["params"]["images"]
    api_result = env.external.get(f"/api/open/v1/generations/{task.task_id}", headers=auth(key)).json()
    console = env.client.get(f"{path}/generations/{task.task_id}").json()
    assert api_result["status"] == console["status"] == "succeeded"
    assert api_result["input_files"] == console["input_files"] == inputs
    assert api_result["source"] == console["source"] == source
    assert console["outputs"][0]["type"] == kind
    for reader, result, reader_headers in [(env.external, api_result, auth(key)), (env.client, console, {})]:
        media = reader.get(result["outputs"][0]["url"], headers=reader_headers)
        assert media.status_code == 200 and media.content == state["output_bytes"]
    if kind == "video":
        preview = env.client.get(console["outputs"][0]["url"], headers={"Range": "bytes=4-11"})
        assert preview.status_code == 206 and preview.content == state["output_bytes"][4:12]
    assert env.external.get(api_result["outputs"][0]["url"], headers=auth(other)).status_code == 404
    assert env.client.get(path + "/generations").json()["items"][0]["task_id"] == task.task_id
    replay = client.post(base + "/generations", headers={**headers, "Idempotency-Key": "one-image-driven-task"}, json=payload)
    assert replay.json()["task_id"] == task.task_id
    assert GenerateTask.objects.count() == PointTransaction.objects.filter(transaction_type="task_cost").count() == 1
    env.wallet.refresh_from_db()
    assert env.wallet.frozen_balance == 0


def test_application_library_includes_unused_uploads_and_reusable_outputs(input_runtime):
    env, _, state, raw = input_runtime
    path, key = make_app(env, "library")
    other_path, other_key = make_app(env, "other")
    upload = env.client.post(path + "/files", files={"file": ("photo.png", raw, "image/png")})
    assert upload.status_code == 201
    assert env.external.get(path + "/files").status_code == 401
    assert env.client.get(path + "/files").json() == {
        "items": [{**upload.json(), "source": "upload"}], "total": 1,
    }
    request = {"model": "test-image", "prompt": "hello", "parameters": {"mode": "image-edit"},
               "input_files": [{"file_id": upload.json()["file_id"], "role": "supplier_images"}]}
    accepted = env.client.post(path + "/generations", json=request)
    assert accepted.status_code == 202
    state.update(output_bytes=raw, output_mime="image/png")
    task = GenerateTask.objects.get()
    tick(task)
    tick(task)
    assert task.status == "success"
    library = env.external.get("/api/open/v1/files?type=image&limit=1", headers=auth(key))
    assert library.status_code == 200
    result, = library.json()["items"]
    assert result["source"] == "generation" and library.json()["total"] == 2
    assert env.client.get(path + "/files?offset=1").json()["items"] == [{**upload.json(), "source": "upload"}]
    assert env.client.get(path + "/files?type=audio").json() == {"items": [], "total": 0}
    assert env.client.get(other_path + "/files").json()["total"] == 0
    assert env.external.get("/api/open/v1/files", headers=auth(other_key)).json()["total"] == 0
    assert env.client.get(f"{path}/files/{result['file_id']}/download").content == raw
    assert env.client.get(f"{other_path}/files/{result['file_id']}/download").status_code == 404
    request["input_files"][0]["file_id"] = result["file_id"]
    assert env.client.post(path + "/quotes", json=request).status_code == 200
    assert env.client.post(other_path + "/quotes", json=request).status_code == 404
    archived = env.client.post(accepted.json()["status_url"] + "/archive", json={"archived": True})
    assert archived.status_code == 200
    assert env.client.get(path + "/files").json()["items"] == [{**upload.json(), "source": "upload"}]
    File.objects.filter(pk=upload.json()["file_id"]).update(status=0)
    assert env.client.get(path + "/files").json() == {"items": [], "total": 0}


@pytest.mark.parametrize("mode", ["image-edit", "first-frame", "first-last"])
def test_missing_images_rejected_before_upload_quote_or_freeze(input_runtime, mode):
    env, calls, _, _ = input_runtime
    _, key = make_app(env, "missing-image")
    before = len(calls)
    payload = {"model": "test-image" if mode == "image-edit" else "test-video", "prompt": "hello", "parameters": {"mode": mode}}
    for action in ["quotes", "generations"]:
        response = env.external.post("/api/open/v1/" + action, headers=auth(key), json=payload)
        assert response.status_code == 422, response.text
    assert len(calls) == before and not GenerateTask.objects.exists() and not PointTransaction.objects.exists()


def test_scalar_image_fields_use_the_edit_envelope_without_changing_supplier_field_names():
    catalog = compile_card({"name": "scalar-image", "type": "image", "param_schema": {
        "image_url": {"type": "string", "value_format": "media_url", "required": True}}})
    url = "https://inputs.example.test/source.png"
    result = runtime_payload(catalog, "scalar-image", "edit", {}, [{"role": "supplier_image_url", "public_url": url}])
    assert result["operation"] == "edit" and result["attachments"] == [url]
    assert result["params"]["image_url"] == url
    assert "images" not in result["params"]


@pytest.mark.parametrize("model", ["muse-video", "flux-3-video", "grok-imagine-video", "veo-4-omni"])
def test_source_video_for_extension_is_not_a_general_reference(model):
    catalog = compile_card({"name": model, "type": "video", "param_schema": {
        "mode": {"type": "enum", "enum": ["text-to-video", "reference", "extend"]},
        "images": {"type": "upload"}, "videos": {"type": "upload"}}})
    video = {"role": "supplier_videos", "file_type": "video", "media_info": {"duration": 4},
             "public_url": "https://inputs.example.test/clip.mp4"}
    request = {}
    params = media_parameters(catalog, request, [video], catalog["defaults"])
    assert request == {} and params == {"mode": "extend"}
    body = runtime_payload(catalog, model, "continue", params, [video])
    assert body["params"]["video_total_duration_sec"] == 4  # Legacy fragmented MP4.
    assert body["params"]["videos"] == [video["public_url"]]
    with pytest.raises(ValueError, match="续写"):
        media_parameters(catalog, {"mode": "reference"}, [video], catalog["defaults"])
    image = {"role": "supplier_images"}
    if model == "muse-video":
        assert media_parameters(catalog, {}, [video, image], catalog["defaults"]) == params
    else:
        with pytest.raises(ValueError, match="续写"):
            media_parameters(catalog, {}, [video, image], catalog["defaults"])


def _muse_catalog():
    return compile_card({"name": "muse-video", "type": "video", "param_schema": {
        "mode": {"type": "enum", "enum": ["text-to-video", "reference", "first-frame", "extend", "director"]},
        "images": {"type": "upload", "max_items": 9}, "videos": {"type": "upload"},
        "duration": {"type": "enum", "enum": ["4", "10", "20", "30", "60"], "default": "10"},
        "aspect_ratio": {"type": "string", "default": "16:9"}, "resolution": {"type": "string", "default": "720p"},
        "style_preset": {"type": "string", "default": "none"}, "mute_voice": {"type": "boolean", "default": False},
        "skill_preset": {"type": "multi_enum", "enum": ["none", "rack_focus_mood"]}}})


@pytest.mark.parametrize("request_params", [{}, {"duration": "10", "mode": "extend"}, {"duration": "20"}])
def test_muse_extension_keeps_optional_image_omits_inactive_fields_and_preserves_request(request_params):
    catalog = _muse_catalog()
    files = [{"role": "supplier_images", "file_type": "image", "public_url": "https://example.com/image"},
             {"role": "supplier_videos", "file_type": "video", "duration": 4, "public_url": "https://example.com/clip"}]
    original = dict(request_params)
    supplied = media_parameters(catalog, request_params, files, catalog["defaults"])
    assert request_params == original
    assert supplied == {"mode": "extend", "duration": "20"}
    params = {**catalog["defaults"], **supplied}
    for client in ("", "GT1"):
        body = runtime_payload(catalog, "muse-video", "continue", params, files, client)
        assert body["params"] == {"prompt": "continue", "mode": "extend", "video_total_duration_sec": 4,
                                  "images": [files[0]["public_url"]], "videos": [files[1]["public_url"]]}


@pytest.mark.parametrize("mode,images,videos,params,error", [
    ("extend", 2, 1, {}, "续写"), ("extend", 0, 2, {}, "续写"), ("extend", 0, 1, {"duration": "4"}, "duration"),
    ("director", 7, 0, {}, "导演"), ("director", 1, 0, {"duration": "4"}, "导演"),
    ("director", 0, 0, {"aspect_ratio": "4:3"}, "导演"), ("director", 1, 0, {"mute_voice": True}, "mute_voice"),
    ("reference", 5, 0, {"duration": "20"}, "超过 4"), ("reference", 1, 0, {"aspect_ratio": "3:2", "duration": "4"}, "3:2"),
    ("first-frame", 1, 0, {"aspect_ratio": "2:3"}, "2:3"),
    ("first-frame", 1, 0, {"skill_preset": ["none", "rack_focus_mood"]}, "技能")])
def test_muse_conditional_options_rejected_before_quote(mode, images, videos, params, error):
    catalog = _muse_catalog()
    files = [{"role": "supplier_images"}] * images + [{"role": "supplier_videos"}] * videos
    with pytest.raises(ValueError, match=error):
        media_parameters(catalog, {"mode": mode, **params}, files, catalog["defaults"])


def test_muse_valid_options_still_reach_first_frame_and_director():
    catalog = _muse_catalog()
    image = {"role": "supplier_images", "public_url": "https://example.com/image"}
    for mode, options in [("first-frame", {"duration": "4", "mute_voice": True, "skill_preset": ["rack_focus_mood"]}),
                          ("director", {"duration": "30", "aspect_ratio": "1:1"}), ("reference", {"aspect_ratio": "3:2"})]:
        supplied = media_parameters(catalog, {"mode": mode, **options}, [image], catalog["defaults"])
        params = {**catalog["defaults"], **supplied}
        upstream = runtime_payload(catalog, "muse-video", "test", params, [image])["params"]
        assert options.items() <= upstream.items()
        assert upstream["images"] == [image["public_url"]]
        assert ("style_preset" in upstream) == (mode != "director")


def _audio_catalog(model, **flags):
    return compile_card({"name": model, "type": "video", **flags, "param_schema": {
        "mode": {"type": "enum", "enum": ["text-to-video", "reference", "first-frame", "first-last", "edit"]},
        "audios": {"type": "upload", "max_items": 10}, "images": {"type": "upload", "max_items": 2},
        "videos": {"type": "upload"}, "quality": {"type": "enum", "enum": ["standard", "flash"]}}})


@pytest.mark.parametrize("model,needs", [
    ("wan-3-0", "visual"), ("minimax-h3", "visual"), ("seedance-2-0-promo", "visual"),
    ("seedance-2-0-special", "visual"), ("seedance-2-0-official", "image"), ("seedance-2-5-special", "image"),
    ("seedance-2-5", None), ("seedance-2-5-promo", None), ("wan-3-0-special", None),
])
def test_legacy_audio_rules_match_supplier_without_republishing(model, needs):
    catalog = _audio_catalog(model)
    assert _audio_catalog(model, frame_reference_exclusive=True) == catalog
    audio, image, video = ({"role": "supplier_" + kind} for kind in ("audios", "images", "videos"))
    with pytest.raises(ValueError, match="参考音频"):
        media_parameters(catalog, {"mode": "first-frame"}, [image, audio], {})
    assert media_parameters(catalog, {}, [image, audio], {}) == {"mode": "reference"}
    if needs:
        with pytest.raises(ValueError, match="参考音频"):
            media_parameters(catalog, {}, [audio], {})
    else:
        assert media_parameters(catalog, {}, [audio], {}) == {"mode": "reference"}
    if needs == "image":
        with pytest.raises(ValueError, match="图片"):
            media_parameters(catalog, {"mode": "reference"}, [video, audio], {})
    else:
        assert media_parameters(catalog, {}, [video, audio], {}) == {"mode": "reference"}


def test_wan_special_economy_allows_only_still_references():
    catalog = _audio_catalog("wan-3-0-special")
    image = {"role": "supplier_images"}
    for role in ("supplier_audios", "supplier_videos"):
        files = [image, {"role": role}]
        with pytest.raises(ValueError, match="480p"):
            media_parameters(catalog, {}, files, {"resolution": "480p"})
        assert media_parameters(catalog, {"resolution": "720p"}, files, {})["mode"] == "reference"
    assert media_parameters(catalog, {"resolution": "480p"}, [image], {})["mode"] == "first-frame"


def test_audio_policies_are_specific_to_supplier_mode_and_version():
    audio, image, video = ({"role": "supplier_" + kind} for kind in ("audios", "images", "videos"))
    for name in ("kling-v4", "magi-2", "magi-2-special"):
        with pytest.raises(ValueError, match="参考音频"):
            media_parameters(_audio_catalog(name), {"mode": "first-frame"}, [image, audio], {})
    with pytest.raises(ValueError, match="标准版"):
        media_parameters(_audio_catalog("kling-v4"), {}, [image, audio], {"quality": "flash"})
    with pytest.raises(ValueError, match="标准版"):
        media_parameters(_audio_catalog("kling-v4"), {"mode": "edit"}, [video, audio], {})
    assert media_parameters(_audio_catalog("seedance-2-0-official"), {"mode": "edit"}, [video, audio], {}) == {"mode": "edit"}
    for model in ("seedance-2-5", "seedance-2-5-special", "seedance-2-5-promo"):
        catalog = _audio_catalog(model)
        assert media_parameters(catalog, {"quality": "flash"}, [image] + [audio] * 5, {})["mode"] == "reference"
        with pytest.raises(ValueError, match="5 段"):
            media_parameters(catalog, {"quality": "flash"}, [image] + [audio] * 6, {})
    for catalog in (_audio_catalog("custom"), _audio_catalog("wan-3-0", frame_reference_exclusive=False)):
        assert media_parameters(catalog, {"mode": "first-frame"}, [image, audio], {}) == {"mode": "first-frame"}


def test_audio_seconds_require_verified_complete_metadata_and_video_modality():
    audio = {"role": "supplier_audios", "file_type": "audio", "public_url": "https://inputs.example.test/sample.wav"}
    probed = {**audio, "duration": None, "media_info": {"duration": 2.25}}
    catalog = _audio_catalog("seedance-2-5")
    catalog["parameter_map"]["seconds"] = "audio_total_duration_sec"
    def params(files):
        return runtime_payload(catalog, catalog["name"], "hello", {"seconds": 100}, files)["params"]
    assert params([probed])["audio_total_duration_sec"] == 2.25
    for missing in (None, 0, -1, True, "NaN", "unknown"):
        assert "audio_total_duration_sec" not in params([probed, {**audio, "duration": missing}])
    for category, name in (("audio", "whisper-1"), ("chat", "omni")):
        non_video = compile_card({"name": name, "type": category, "param_schema": {"audios": {"type": "upload"}}})
        payload = runtime_payload(non_video, name, "hello", {}, [probed])
        assert "audio_total_duration_sec" not in payload["params"]


def test_chat_does_not_route_attachments_into_a_messages_only_stream():
    catalog = compile_card({"name": "omni", "type": "chat", "param_schema": {"attachments": {"type": "upload"}}})
    files = [{"role": "supplier_attachments_video"}]
    with pytest.raises(ValueError, match="messages"):
        media_parameters(catalog, {"messages": [{"role": "user", "content": "hello"}]}, files, {})
    assert media_parameters(catalog, {}, files, {}) == {}


def test_sdk_binary_upload_is_private_and_reusable_without_second_copy(input_runtime):
    from applications.hidata_backend.hidata_common_backend.src.controller import open_compat_controller as compat
    from applications.hidata_backend.hidata_common_backend.src.service import open_compat_service as service

    env, _, _, raw = input_runtime
    env.client.app.include_router(compat.router)
    path, key = make_app(env, "sdk-binary")
    _, other = make_app(env, "another-app")
    upload = service.SDK_PREFIX + "/media/upload/binary"
    payload = {"file": ("frame.png", raw, None)}
    assert env.external.post(upload, files=payload).status_code == 401
    reply = env.external.post(upload, files=payload, headers=auth(key))
    assert reply.status_code == 200, reply.text
    data = reply.json()["data"]
    url = data["download_url"]
    assert env.external.get(url).content == raw
    assert env.external.get(url + "x").status_code == 404
    assert env.client.get(path + "/files").json()["items"][0]["file_id"] == data["file_id"]
    quote = service.PREFIX + "/model/price"
    body = {"model_id": "hispeed/test-image", "input": {"prompt": "edit", "mode": "image-edit", "images": [url]}}
    assert env.external.post(quote, headers=auth(other), json=body).status_code == 404
    price = env.external.post(quote, headers=auth(key), json=body)
    assert price.status_code == 200, price.text
    assert File.objects.count() == 1 and not GenerateTask.objects.exists()
    assert env.external.post(upload, headers=auth(key), files={"file": ("note.txt", b"hello")}).status_code == 415
