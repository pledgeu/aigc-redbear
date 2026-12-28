"""Reference durations checked against Token6688's video cards before quoting."""
from .open_runtime_protocol import _media_seconds


# Pinned catalogs do not include the supplier's duration constraints. Each
# pair is (minimum per clip, maximum total), first for audio, then for video.
_SEEDANCE_20 = {"seedance-2-0-official", "seedance-2-0-promo", "seedance-2-0-special"}
_WAN_30 = {"wan-3-0", "wan-3-0-special"}
_LIMITS = {
    **{name: ((1.8, 15), (2, 15)) for name in _SEEDANCE_20},
    **{name: ((1, 15), (1, 15)) for name in _WAN_30},
    "seedance-2-5": ((1.8, 30), (1.8, 30)),
    "seedance-2-5-promo": ((2, 15), (2, 15)),
    "seedance-2-5-special": ((2, 15), (2, 30)),
    "minimax-h3": ((2, 15), (2, 15)),
    "kling-v4": ((5, None), (0, None)),
    "magi-2": ((0, None), (2, None)),
    "magi-2-special": ((2, None), (2, None)),
    "muse-video": ((0, None), (0, 10)),
}


def _check(clips, label, minimum, maximum):
    # Old uploads may lack probe metadata. Known clips alone can still prove
    # a violation. Round sums to ffprobe precision, without a duration grace.
    if any(0 < seconds < minimum for seconds in clips):
        raise ValueError(f"{label}每段时长至少为 {minimum} 秒")
    total = round(sum(clips), 6)
    if maximum is not None and total > maximum:
        raise ValueError(f"{label}总时长不能超过 {maximum} 秒")
    return total


def validate_durations(catalog, params, inputs):
    """Validate trusted input-file snapshots, leaving legacy unknowns to the supplier."""
    name = catalog.get("name")
    if catalog.get("category") != "video" or name not in _LIMITS or not inputs:
        return
    mode = params.get("mode")
    if name == "muse-video" and mode != "extend":
        return
    audio_limits, video_limits = _LIMITS[name]
    if name == "seedance-2-5" and mode == "edit":
        video_limits = (4, 30)
    if name == "kling-v4" and mode in ("edit", "reference"):
        video_limits = (3, None)

    audio = [_media_seconds(item) for item in inputs if item.get("file_type") == "audio"]
    video = [_media_seconds(item) for item in inputs if item.get("file_type") == "video"]
    audio_total = _check(audio, "参考音频", *audio_limits)
    video_total = _check(video, "续写源视频" if name == "muse-video" else "参考视频", *video_limits)
    if name in _SEEDANCE_20 and round(audio_total + video_total, 6) > 15:
        raise ValueError("参考音频与参考视频合计不能超过 15 秒")
    if name in _WAN_30 and video_total:
        output = _media_seconds({"duration": params.get("duration")})
        if output and round(video_total + output, 6) > 30:
            raise ValueError("参考视频与生成视频合计不能超过 30 秒，请缩短生成时长")
