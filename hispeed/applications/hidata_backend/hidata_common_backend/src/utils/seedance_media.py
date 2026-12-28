"""Inspect verified local bytes; ffprobe never reads a caller-supplied URL."""
from fractions import Fraction
import json
import shutil
import subprocess
import tempfile


def _mp3_duration(path):
    # Older ffprobe versions count MP3 encoder delay and end padding in
    # format.duration. Decoded frames omit both when gapless tags are present.
    # Read past the 30s limit so an overlong input cannot be clipped to 30.
    result = subprocess.run([
        "ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
        "-select_streams", "a:0", "-read_intervals", "%+31", "-show_frames",
        "-show_entries", "stream=sample_rate:frame=nb_samples", "-of", "json", path,
    ], capture_output=True, timeout=15, check=True)
    body = json.loads(result.stdout)
    streams = body.get("streams", [])
    samples = sum(int(frame.get("nb_samples", 0)) for frame in body.get("frames", []))
    if result.stderr or not samples or len(streams) != 1:
        raise ValueError("Cannot measure MP3 samples")
    return samples / int(streams[0].get("sample_rate", 0))


def media_info(stream, mime_type, suffix):
    position = stream.tell()
    try:
        stream.seek(0)
        if mime_type.startswith("image/"):
            try:
                from PIL import Image
                with Image.open(stream) as image:
                    width, height = image.size
                    image.verify()
                    return {"width": width, "height": height}
            except (ValueError, OSError, SyntaxError):
                stream.seek(0)
        with tempfile.NamedTemporaryFile(suffix=suffix) as temporary:
            shutil.copyfileobj(stream, temporary)
            temporary.flush()
            result = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
                "-show_entries", "format=duration,format_name:format_tags=major_brand:stream=codec_type,codec_name,width,height,avg_frame_rate,duration:stream_disposition=attached_pic",
                "-of", "json", temporary.name], capture_output=True, timeout=15, check=True)
            body = json.loads(result.stdout)
            info = {}
            duration = body.get("format", {}).get("duration")
            if mime_type == "audio/mpeg":
                if body.get("format", {}).get("format_name") != "mp3":
                    raise ValueError("Expected an MP3 stream")
                if duration is None or float(duration) <= 31:
                    duration = _mp3_duration(temporary.name)
                    info["decoded_samples"] = True
            if duration is not None:
                info["duration"] = round(float(duration), 6)
        if mime_type.startswith("video/"):
            container = body.get("format", {})
            if "mov" in container.get("format_name", "").split(","):
                brand = container.get("tags", {}).get("major_brand", "").strip()
                info["container"] = "mov" if brand == "qt" else "mp4"
            info["audio_codecs"] = [s.get("codec_name", "") for s in body.get("streams", [])
                                    if s.get("codec_type") == "audio"]
            info["video_codecs"] = [s.get("codec_name", "") for s in body.get("streams", [])
                                    if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")]
        for item in body.get("streams", []):
            if item.get("codec_type") == "video" and not item.get("disposition", {}).get("attached_pic"):
                info.update({key: item[key] for key in ("width", "height") if key in item})
                rate = item.get("avg_frame_rate")
                if rate and rate != "0/0":
                    info["fps"] = float(Fraction(rate))
                break
        return info
    except (OSError, ValueError, subprocess.SubprocessError, ZeroDivisionError):
        return {}
    finally:
        stream.seek(position)
