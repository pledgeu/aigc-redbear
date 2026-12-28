"""Token6688 reference-media duration boundaries, including pinned catalogs."""
from types import SimpleNamespace

import pytest

from applications.hidata_backend.shared.providers.open_runtime_limits import validate_durations


def _validate(model, *, audio=(), video=(), mode="reference", duration="4"):
    inputs = [{"file_type": kind, "duration": seconds}
              for kind, clips in (("audio", audio), ("video", video)) for seconds in clips]
    validate_durations({"category": "video", "name": model}, {"mode": mode, "duration": duration}, inputs)


@pytest.mark.parametrize("model,audio_min,audio_max,video_min,video_max", [
    ("kling-v4", 5, None, 3, None),
    ("magi-2", None, None, 2, None),
    ("magi-2-special", 2, None, 2, None),
    ("minimax-h3", 2, 15, 2, 15),
    ("seedance-2-0-official", 1.8, 15, 2, 15),
    ("seedance-2-0-promo", 1.8, 15, 2, 15),
    ("seedance-2-0-special", 1.8, 15, 2, 15),
    ("seedance-2-5", 1.8, 30, 1.8, 30),
    ("seedance-2-5-promo", 2, 15, 2, 15),
    ("seedance-2-5-special", 2, 15, 2, 30),
    ("wan-3-0", 1, 15, 1, 15),
    ("wan-3-0-special", 1, 15, 1, 15),
])
def test_clip_minimums_and_total_limits(model, audio_min, audio_max, video_min, video_max):
    for field, label, minimum, maximum in (("audio", "音频", audio_min, audio_max),
                                           ("video", "视频", video_min, video_max)):
        _validate(model, **{field: [minimum or 0.25]})
        if minimum:
            with pytest.raises(ValueError, match=label + "每段"):
                _validate(model, **{field: [minimum, minimum - 0.001]})
        if maximum:
            _validate(model, **{field: [maximum / 2, maximum / 2]})
            with pytest.raises(ValueError, match=label + "总时长"):
                _validate(model, **{field: [maximum / 2, maximum / 2 + 0.001]})


@pytest.mark.parametrize("model", ["seedance-2-0-official", "seedance-2-0-promo", "seedance-2-0-special"])
def test_seedance_20_shares_duration_across_audio_and_video(model):
    _validate(model, audio=[1.8, 3.3], video=[9.9])
    with pytest.raises(ValueError, match="合计不能超过 15 秒"):
        _validate(model, audio=[1.8, 3.301], video=[9.9])


def test_other_models_keep_separate_audio_and_video_limits():
    _validate("seedance-2-5", audio=[30], video=[30])
    _validate("seedance-2-5-special", audio=[15], video=[30])
    _validate("minimax-h3", audio=[15], video=[15])
    _validate("kling-v4", audio=[16])  # 5-15s is recommended, only the minimum is enforced.


@pytest.mark.parametrize("model", ["wan-3-0", "wan-3-0-special"])
def test_wan_adds_only_source_video_and_output(model):
    _validate(model, duration="30", audio=[15])
    _validate(model, duration=25, audio=[15], video=[2, 3])
    with pytest.raises(ValueError, match="生成视频合计不能超过 30 秒"):
        _validate(model, duration="25", video=[2, 3.01])


def test_video_minimum_depends_on_mode():
    _validate("kling-v4", mode="extend", video=[2])
    _validate("seedance-2-5", mode="extend", video=[2])
    for model, minimum in (("kling-v4", 3), ("seedance-2-5", 4)):
        _validate(model, mode="edit", video=[minimum])
        with pytest.raises(ValueError, match="每段"):
            _validate(model, mode="edit", video=[minimum - 0.001])


def test_muse_extend_has_no_extra_tolerance_and_uses_the_stored_probe():
    _validate("muse-video", mode="extend", video=[10], duration="20")
    with pytest.raises(ValueError, match="续写源视频.*10 秒"):
        validate_durations({"name": "muse-video", "category": "video"}, {"mode": "extend"},
                           [{"file_type": "video", "duration": None, "media_info": {"duration": 10.000001}}])


def test_missing_durations_and_unrelated_catalogs_remain_compatible():
    _validate("wan-3-0", audio=[None, 0, "unknown", "NaN"], video=[None], duration="30")
    with pytest.raises(ValueError, match="音频总时长"):
        _validate("wan-3-0", audio=[None, 16])
    for catalog in ({}, {"category": "audio", "name": "wan-3-0"}, {"category": "video", "name": "other"}):
        validate_durations(catalog, {}, [{"file_type": "audio", "duration": 100}])


def test_overlong_muse_source_fails_before_supplier_estimate(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import open_runtime_service as runtime

    connection = SimpleNamespace(catalog={"name": "muse-video", "category": "video"})
    monkeypatch.setattr(runtime.aiend_client, "open_media", lambda *_: pytest.fail("unexpected supplier estimate"))
    with pytest.raises(runtime.BusinessException, match="续写源视频.*10 秒") as exc:
        runtime.quoted_config(connection, {}, {"mode": "extend"}, [{"file_type": "video", "duration": 11}], "", 7)
    assert exc.value.status_code == 422
