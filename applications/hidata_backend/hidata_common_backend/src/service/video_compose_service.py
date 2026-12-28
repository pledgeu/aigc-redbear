from __future__ import annotations

import os
import json
import math
import shutil
import subprocess
import tempfile
from hashlib import sha256
from applications.hidata_backend.shared.media.ad_caption_layout import timed_sentences
from difflib import SequenceMatcher
from pathlib import Path
from uuid import uuid4

import alibabacloud_oss_v2 as oss
import httpx
from applications.hidata_backend.hidata_common_backend.src.config.oss_client import oss_client
from applications.hidata_backend.hidata_common_backend.src.config.settings import settings
from django.db import transaction
from django.utils import timezone
from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFont, ImageStat

from applications.hidata_backend.hidata_common_backend.src.mapper.files_mapper import (
    FileMapper,
)
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask, GenerateTaskOutput, UserAsset
from applications.hidata_backend.hidata_common_backend.src.service.files_service import FileService
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
from applications.hidata_backend.hidata_common_backend.src.utils.oss_util import oss_util


class VideoComposeService:
    SIZE_BY_RATIO = {
        "9:16": (720, 1280),
        "16:9": (1280, 720),
        "21:9": (1680, 720),
        "3:4": (720, 960),
        "4:3": (960, 720),
        "1:1": (960, 960),
    }

    @staticmethod
    def _binary(name: str) -> str:
        from applications.hidata_backend.shared.media.runtime import media_executable
        try:
            return media_executable(name)
        except ValueError as exc:
            raise BusinessException(f"服务器缺少{name}，无法处理视频", 503) from exc

    @staticmethod
    def _run(command: list[str], timeout: int = 1800) -> None:
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise BusinessException(message="视频处理超时，请缩短素材后重试", status_code=504) from exc
        if result.returncode != 0:
            raise BusinessException(message=(result.stderr or "FFmpeg 执行失败")[-1000:], status_code=502)

    @staticmethod
    def _normalize(source: Path, target: Path, width: int, height: int, ffmpeg: str, ffprobe: str):
        probe = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", str(source)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if probe.returncode != 0:
            raise BusinessException(message=(probe.stderr or "无法读取视频")[-1000:], status_code=422)
        command = [ffmpeg, "-y", "-i", str(source)]
        if not probe.stdout.strip():
            command += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
        command += [
            "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black,fps=30",
            "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "2",
        ]
        if not probe.stdout.strip():
            command += ["-shortest"]
        command += ["-movflags", "+faststart", str(target)]
        VideoComposeService._run(command)

    @staticmethod
    def _probe(source: Path, ffprobe: str) -> tuple[float, bool]:
        duration = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(source)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if duration.returncode != 0:
            raise BusinessException(message=(duration.stderr or "无法读取媒体时长")[-1000:], status_code=422)
        try:
            seconds = float(duration.stdout.strip())
        except (TypeError, ValueError) as exc:
            raise BusinessException(message="无法读取媒体时长", status_code=422) from exc
        audio = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", str(source)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        return seconds, audio.returncode == 0 and bool(audio.stdout.strip())

    @staticmethod
    def _probe_video_size(source: Path, ffprobe: str) -> tuple[int, int]:
        probe = subprocess.run(
            [
                ffprobe, "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0", str(source),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if probe.returncode != 0:
            raise BusinessException(message=(probe.stderr or "无法读取视频分辨率")[-1000:], status_code=422)
        try:
            width, height = (int(value) for value in probe.stdout.strip().split("x", 1))
        except (TypeError, ValueError) as exc:
            raise BusinessException(message="无法读取视频分辨率", status_code=422) from exc
        if width < 2 or height < 2:
            raise BusinessException(message="视频分辨率无效", status_code=422)
        return width, height

    @staticmethod
    def _bounded_even_size(width: int, height: int, maximum: int = 4096) -> tuple[int, int]:
        scale = min(1.0, maximum / width, maximum / height)
        return (
            max(2, round(width * scale) // 2 * 2),
            max(2, round(height * scale) // 2 * 2),
        )

    @staticmethod
    def _resolve_owned_media(user_id: int, urls: list[str], allowed_types: set[str]) -> dict[str, File]:
        unique_urls = list(dict.fromkeys(str(value).strip() for value in urls if str(value).strip()))
        requested_keys = {url: oss_util.extract_managed_object_key(url) for url in unique_urls}
        requested_file_ids = {url: FileService.extract_client_file_id(url) for url in unique_urls}
        file_ids = {value for value in requested_file_ids.values() if value}
        owned_by_id = list(File.objects.filter(user_id=user_id, status=1, file_type__in=allowed_types, id__in=file_ids)) if file_ids else []
        by_id = {item.id: item for item in owned_by_id}
        managed_keys = {value for value in requested_keys.values() if value}
        owned_by_key = list(File.objects.filter(user_id=user_id, status=1, file_type__in=allowed_types, storage_path__in=managed_keys)) if managed_keys else []
        by_key = {item.storage_path: item for item in owned_by_key}
        legacy_urls = [
            url for url in unique_urls
            if requested_keys[url] is None and requested_file_ids[url] is None
        ]
        legacy = list(File.objects.filter(user_id=user_id, status=1, file_type__in=allowed_types, public_url__in=legacy_urls)) if legacy_urls else []
        by_legacy = {item.public_url: item for item in legacy}
        resolved = {
            url: (
                by_id.get(requested_file_ids[url])
                if requested_file_ids[url]
                else by_key.get(requested_keys[url])
                if requested_keys[url]
                else by_legacy.get(url)
            )
            for url in unique_urls
        }
        if any(item is None for item in resolved.values()):
            raise BusinessException(message="视频处理只能使用当前账号文件库中的素材", status_code=422)
        return resolved  # type: ignore[return-value]

    @staticmethod
    def _download_media(files_by_url: dict[str, File], workdir: Path) -> dict[str, Path]:
        from applications.hidata_backend.shared.media.subtitle_mask_service import download_public_media
        downloaded = {}
        for index, (url, record) in enumerate(files_by_url.items(), 1):
            suffix = "." + str(record.file_ext or "bin").lstrip(".")
            target = workdir / f"source-{index:03d}{suffix}"
            limit = 512 * 1024 * 1024
            key = FileService.tenant_oss_key(record)
            with target.open("wb") as output:
                if key:
                    result = oss_client.get_object(oss.models.GetObjectRequest(bucket=settings.ALIYUN_OSS_BUCKET, key=key))
                    with result.body as body:
                        written = 0
                        for chunk in body.iter_bytes():
                            written += len(chunk)
                            if written > limit:
                                raise BusinessException("视频剪辑素材超过 512 MB", 422)
                            output.write(chunk)
                else:
                    download_public_media(FileService.build_access_url(record), destination=output,
                        max_bytes=limit, timeout_seconds=900, label="视频剪辑素材")
            downloaded[url] = target
        return downloaded

    @staticmethod
    def _font_path() -> str:
        candidates = (
            "/System/Library/Fonts/PingFang.ttc",
            "/System/Library/Fonts/STHeiti Medium.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        )
        for candidate in candidates:
            if Path(candidate).exists():
                return candidate
        raise BusinessException(message="服务器缺少可用于视频文字的字体", status_code=503)

    @staticmethod
    def _render_text_image(overlay: dict, target: Path, width: int, height: int) -> None:
        image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        font = ImageFont.truetype(VideoComposeService._font_path(), int(overlay.get("font_size", 42)))
        text = str(overlay["text"])
        max_chars = max(4, int(width / max(12, int(overlay.get("font_size", 42))) * 1.7))
        lines: list[str] = []
        for paragraph in text.splitlines() or [text]:
            while not overlay.get("prewrapped") and len(paragraph) > max_chars:
                lines.append(paragraph[:max_chars])
                paragraph = paragraph[max_chars:]
            lines.append(paragraph)
        rendered = "\n".join(lines)
        box = draw.multiline_textbbox((0, 0), rendered, font=font, spacing=8, stroke_width=2)
        text_width, text_height = box[2] - box[0], box[3] - box[1]
        if overlay.get("prewrapped") and (text_width > width or text_height > height):
            raise BusinessException("字幕超出画面：" + text, 422)
        x = max(0, min(width - text_width, (width - text_width) * float(overlay.get("x", .5))))
        y = max(0, min(height - text_height, (height - text_height) * float(overlay.get("y", .82))))
        draw.multiline_text(
            (x, y), rendered, font=font, fill=ImageColor.getrgb(str(overlay.get("color", "#ffffff"))),
            spacing=8, align="center", stroke_width=2, stroke_fill=(0, 0, 0, 190),
        )
        image.save(target, format="PNG")

    @staticmethod
    def _caption_pages(text, width, settings):
        size = settings["caption_font_size"]
        font = ImageFont.truetype(VideoComposeService._font_path(), size)
        available = width * (1 - 2 * settings["caption_side_margin"]) - 4
        lines = []
        for paragraph in text.splitlines():
            line = ""
            for char in paragraph:
                if line and font.getlength(line + char) > available:
                    lines.append(line)
                    line = ""
                line += char
            lines.append(line)
        return ["\n".join(lines[i:i + 2]) for i in range(0, len(lines), 2)]

    @staticmethod
    def speech_overlays(pcm, duration, vocabulary, width, settings, *, expected_script=""):
        from applications.hidata_backend.shared.media.ad_speech_captions import speech_captions

        overlays = []
        cues = speech_captions(pcm, duration, vocabulary)
        if expected_script:
            # A strong vocabulary hint can make Whisper stop after the first clause.
            # Compare two actual transcriptions; never fill silence with script text.
            expected = "".join(ch for ch in expected_script if ch.isalnum()).casefold()

            def matched_characters(candidate):
                heard = "".join(ch for cue in candidate for ch in cue["text"] if ch.isalnum()).casefold()
                matches = SequenceMatcher(None, expected, heard, autojunk=False).get_matching_blocks()
                return sum(block.size for block in matches)

            matched = matched_characters(cues)
            if matched < len(expected) * .9:
                unprompted = speech_captions(pcm, duration, "")
                if matched_characters(unprompted) > matched:
                    cues = unprompted
        for cue in cues:
            pages = VideoComposeService._caption_pages(cue["text"], width, settings)
            span = cue["end"] - cue["start"]
            for index, page in enumerate(pages):
                overlays.append({"text": page, "prewrapped": True,
                    "font_size": settings["caption_font_size"], "y": settings["caption_y"],
                    "start": cue["start"] + span * index / len(pages),
                    "end": cue["start"] + span * (index + 1) / len(pages)})
        return overlays

    @staticmethod
    def _review_clip(clip, start, duration, cues, narration, width, settings):
        expected = clip.get("caption", "").strip()
        heard = "".join(c["text"].replace("\n", "") for c in cues)
        normalize = lambda text: "".join(c for c in text if c.isalnum()).casefold()
        wanted, actual = normalize(expected), normalize(heard)
        changes = []
        spans = []
        offset = 0
        for cue in cues:
            length = len(normalize(cue["text"]))
            spans.append((offset, offset + length, cue))
            offset += length
        matcher = SequenceMatcher(None, wanted, actual, autojunk=False)
        for kind, a, b, c, d in matcher.get_opcodes():
            if kind != "delete" and not (kind == "replace" and b - a > d - c):
                continue
            if c == d:
                # Missing words have no ASR timestamps. Include the gap and adjacent speech.
                left = max((cue["start"] for _, last, cue in spans if last <= c), default=0)
                right = min((cue["end"] for first, _, cue in spans if first >= c), default=duration)
            else:
                nearby = [cue for first, last, cue in spans if first < d and c < last]
                left, right = nearby[0]["start"], nearby[-1]["end"]
            changes.append(dict(expected=wanted[a:b], heard=actual[c:d], start=left, end=right))
        identity = [clip["id"], clip.get("version_id"), clip["url"], expected, clip.get("volume", 1),
                    duration, narration, start if narration else None]
        key = sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        review = {"shotId": clip["id"], "reviewKey": key, "start": start, "duration": duration,
                  "expected": expected, "heard": heard, "changes": changes,
                  "speechStart": cues[0]["start"] if cues else 0,
                  "speechEnd": cues[-1]["end"] if cues else duration,
                  "status": "mismatch" if changes else "passed"}
        # Keep every character of the script, including punctuation. Recognition supplies
        # timing anchors only. A missing or unrelated transcript uses one script window.
        sections = [(0, review["speechStart"])]
        end = review["speechEnd"]
        correction = clip.get("caption_correction") or {}
        if changes and correction.get("reviewKey") == key:
            begin, end = correction["start"], correction["end"]
            if not 0 <= begin < end <= duration + .001:
                raise BusinessException("字幕时间超出镜头，请重新核对", 422)
            sections = [(0, begin)]
            review["status"] = "confirmed"
        else:
            positions = [i for i, ch in enumerate(expected) if ch.isalnum() for _ in ch.casefold()]
            anchors = {block.b + i: positions[block.a + i]
                       for block in matcher.get_matching_blocks() for i in range(block.size)}
            for first, last, cue in spans[1:]:
                cut = next((anchors[i] for i in range(first, last) if i in anchors), None)
                if cut is not None and cut > sections[-1][0] and cue["start"] > sections[-1][1]:
                    sections.append((cut, cue["start"]))
        sections.append((len(expected), end))
        sections = [(i, max(0, min(duration, t))) for i, t in sections]
        saved_review = clip.get("saved_speech_review")
        if saved_review:
            if saved_review["reviewKey"] != key:
                raise BusinessException("音轨或镜头已更新，请重新合成后修复字幕", 409)
            review = dict(saved_review)
            sentences = review["sentences"]
        else:
            sentences = timed_sentences(expected, sections, clip.get("script_ends", []))
        repair = clip.get("caption_repair") or {}
        if repair.get("reviewKey") == key:
            sentences = repair["sentences"]
        if clip.get("confirmed_review_key") == key:
            review["status"] = "confirmed"
        if "".join(item["text"] for item in sentences) != expected:
            raise BusinessException("字幕原文与口播稿不一致，请重新打开成片", 409)
        layouts = [VideoComposeService._caption_pages(item["text"], width, settings) for item in sentences]
        # Short recognition fragments can fall entirely between two encoded frames.
        minimum = 2 / settings.get("fps", 25)
        if any(item["end"] - item["start"] < len(pages) * minimum for item, pages in zip(sentences, layouts)) and not saved_review and repair.get("reviewKey") != key:
            weights = [max(len(item["text"]), len(pages) * 4) for item, pages in zip(sentences, layouts)]
            total_weight = sum(weights)
            cursor = 0.
            for item, weight in zip(sentences, weights):
                item["start"] = cursor
                cursor += duration * weight / total_weight
                item["end"] = min(duration, cursor)
        review["sentences"] = sentences
        overlays = []
        previous = 0.
        for item, pages in zip(sentences, layouts):
            begin, finish = item["start"], item["end"]
            if not (previous <= begin < finish <= duration + .00001):
                raise BusinessException("字幕时间重叠或超出镜头：" + item["text"], 422)
            if "".join(pages).replace("\n", "") != item["text"].replace("\n", ""):
                raise BusinessException("字幕分页缺少口播原文：" + item["text"], 422)
            for i, page in enumerate(pages):
                if (finish - begin) / len(pages) < 1 / settings.get("fps", 25):
                    raise BusinessException("字幕显示不足一帧，请延长这句的显示时间：" + item["text"], 422)
                overlays.append({"text": page, "prewrapped": True, "font_size": settings["caption_font_size"],
                                 "y": settings["caption_y"], "start": start + begin + (finish - begin) * i / len(pages),
                                 "end": start + begin + (finish - begin) * (i + 1) / len(pages)})
            previous = finish
        return review, overlays

    @staticmethod
    def _missing_caption_frame(ffmpeg, workdir, base, film, overlays, fps):
        """Compare the decoded MP4 with the intended lettering over the same source frame."""
        def luminance_frame(path, frame, box):
            x, y, right, bottom = box
            width, height = right - x, bottom - y
            raw = subprocess.run([
                ffmpeg, "-v", "error", "-ss", f"{frame / fps:.9f}", "-i", str(path), "-frames:v", "1",
                "-vf", f"format=gray,crop={width}:{height}:{x}:{y}", "-f", "rawvideo", "pipe:1",
            ], check=True, capture_output=True, timeout=30).stdout
            return Image.frombytes("L", (width, height), raw) if len(raw) == width * height else None

        for index, overlay in enumerate(overlays):
            with Image.open(workdir / f"text-{index:03d}.png") as layer:
                alpha = layer.getchannel("A")
                box = alpha.getbbox()
                if not box:
                    return overlay
                frame = (math.ceil(overlay["start"] * fps - 1e-7) + math.ceil(overlay["end"] * fps - 1e-7) - 1) // 2
                base_pixels = luminance_frame(base, frame, box)
                actual = luminance_frame(film, frame, box)
                if base_pixels is None or actual is None:
                    return overlay
                mask = alpha.crop(box)
                expected = Image.composite(layer.convert("L").crop(box), base_pixels, mask)
                ink = mask.point(lambda a: 255 if a > 150 else 0)
                error = ImageStat.Stat(ImageChops.difference(actual, expected), ink).mean[0]
                contrast = ImageStat.Stat(ImageChops.difference(base_pixels, expected), ink).mean[0]
                if error > 26 and error > contrast * .60:
                    return overlay
        return None

    @staticmethod
    def _verify_delivery(path, ffprobe, width, height, duration, fps, clip_count):
        probe = subprocess.run(
            [ffprobe, "-v", "error", "-show_streams", "-of", "json", str(path)],
            check=True, capture_output=True, timeout=60,
        )
        streams = json.loads(probe.stdout)["streams"]
        video = next((s for s in streams if s["codec_type"] == "video"), {})
        audio = next((s for s in streams if s["codec_type"] == "audio"), {})
        tolerance = clip_count / fps + .05
        if ((video.get("width"), video.get("height"), video.get("codec_name"), audio.get("codec_name"))
                != (width, height, "h264", "aac") or
                any(abs(float(stream.get("duration") or 0) - duration) > tolerance for stream in (audio, video))):
            raise BusinessException("成片的画幅、编码或音视频时长未通过交付检查", 422)

    @staticmethod
    def render_timeline(
        user_id: int,
        clips: list[dict],
        audio_tracks: list[dict],
        text_overlays: list[dict],
        ratio: str,
        resolution_mode: str,
        fps: int,
        quality: str,
        title: str,
        delivery_settings: dict | None = None,
    ) -> dict:
        if not clips:
            raise BusinessException(message="时间线至少需要一个视频片段", status_code=422)
        video_urls = [str(item["url"]) for item in clips]
        audio_urls = [str(item["url"]) for item in audio_tracks]
        video_files = VideoComposeService._resolve_owned_media(user_id, video_urls, {"video"})
        audio_files = VideoComposeService._resolve_owned_media(user_id, audio_urls, {"audio", "video"}) if audio_urls else {}
        all_files = {**video_files, **audio_files}
        ffmpeg, ffprobe = VideoComposeService._binary("ffmpeg"), VideoComposeService._binary("ffprobe")
        with tempfile.TemporaryDirectory(prefix="hidata-timeline-") as temporary:
            workdir = Path(temporary)
            downloaded = VideoComposeService._download_media(all_files, workdir)
            if resolution_mode == "source":
                first_source = downloaded[str(clips[0]["url"])]
                width, height = VideoComposeService._bounded_even_size(
                    *VideoComposeService._probe_video_size(first_source, ffprobe)
                )
            elif resolution_mode == "full_hd":
                width, height = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080)}[ratio]
            else:
                width, height = VideoComposeService.SIZE_BY_RATIO.get(ratio, (1280, 720))
            if quality == "standard" and resolution_mode == "preset":
                width = max(2, int(width * 0.75) // 2 * 2)
                height = max(2, int(height * 0.75) // 2 * 2)
            rendered_clips: list[Path] = []
            shot_intervals = []
            speech_review = []
            text_overlays = list(text_overlays)
            timeline_duration = 0.0
            speech_subtitles = (delivery_settings or {}).get("caption_source") == "speech"
            review_script = (delivery_settings or {}).get("check_missing_speech", False)
            analyze_voice = speech_subtitles or review_script
            narration = next((t for t in audio_tracks if t["id"] == "narration" and t["volume"] > 0), None)
            for index, clip in enumerate(clips, 1):
                source = downloaded[str(clip["url"])]
                source_duration, has_audio = VideoComposeService._probe(source, ffprobe)
                trim_start = float(clip.get("trim_start", 0))
                trim_end = float(clip.get("trim_end", source_duration))
                if trim_start >= source_duration or trim_end > source_duration + 0.25:
                    raise BusinessException(message=f"第 {index} 个片段的裁剪范围超出原视频时长", status_code=422)
                source_length = min(trim_end, source_duration) - trim_start
                speed = float(clip.get("speed", 1))
                output_length = source_length / speed
                if not analyze_voice and delivery_settings and clip.get("caption"):
                    pages = VideoComposeService._caption_pages(clip["caption"], width, delivery_settings)
                    for page, text in enumerate(pages):
                        text_overlays.append({"id": clip["id"], "text": text, "prewrapped": True,
                            "font_size": delivery_settings["caption_font_size"], "y": delivery_settings["caption_y"],
                            "start": timeline_duration + output_length * page / len(pages),
                            "end": timeline_duration + output_length * (page + 1) / len(pages)})
                elif not analyze_voice and clip.get("caption"):
                    text_overlays.append({"id": clip["id"], "text": clip["caption"],
                                          "start": timeline_duration, "end": timeline_duration + output_length})
                target = workdir / f"clip-{index:03d}.mp4"
                fade_in = min(output_length / 2, float(clip.get("fade_in", 0)))
                fade_out = min(output_length / 2, float(clip.get("fade_out", 0)))
                vf = (
                    f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                    f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black,fps={fps},"
                    f"eq=brightness={float(clip.get('brightness', 0))}:"
                    f"contrast={float(clip.get('contrast', 1))}:"
                    f"saturation={float(clip.get('saturation', 1))},setpts=PTS/{speed}"
                )
                full_ad_clip = delivery_settings is not None and "trim_end" not in clip and trim_start == 0
                if full_ad_clip:
                    # Some imported clips have audio after the final video frame.
                    vf += ",tpad=stop_mode=clone:stop=-1"
                if fade_in > 0:
                    vf += f",fade=t=in:st=0:d={fade_in:.3f}"
                if fade_out > 0:
                    vf += f",fade=t=out:st={max(0, output_length - fade_out):.3f}:d={fade_out:.3f}"
                command = [ffmpeg, "-y"]
                if "trim_end" in clip or trim_start:
                    command += ["-ss", f"{trim_start:.3f}", "-t", f"{source_length:.3f}"]
                command += ["-i", str(source)]
                if not has_audio:
                    command += ["-f", "lavfi", "-t", f"{output_length:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
                command += [
                    "-map", "0:v:0", "-map", "0:a:0" if has_audio else "1:a:0",
                    "-vf", vf,
                    "-af", f"volume={float(clip.get('volume', 1))},atempo={speed}" + (",apad" if "trim_end" not in clip else "") if has_audio else "volume=0",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-ar", "48000", "-ac", "2",
                    *(["-t", f"{output_length:.6f}"] if full_ad_clip else ["-shortest"]),
                    "-movflags", "+faststart", str(target),
                ]
                VideoComposeService._run(command)
                if analyze_voice:
                    shot_intervals.append((clip, timeline_duration, output_length, has_audio))
                timeline_duration += output_length
                rendered_clips.append(target)

            concat = workdir / "concat.txt"
            concat.write_text("".join(f"file '{item.as_posix()}'\n" for item in rendered_clips), encoding="utf-8")
            base_path = workdir / "base.mp4"
            VideoComposeService._run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat), "-c", "copy", "-movflags", "+faststart", str(base_path)])
            final_path = workdir / "timeline.mp4"

            if analyze_voice and narration:
                # External narration can span cuts. Recognize it with the audible original voices, without music.
                pcm = workdir / "voices.f32"
                delay = max(0, int(float(narration.get("start", 0)) * 1000))
                VideoComposeService._run([
                    ffmpeg, "-y", "-i", str(base_path), "-ss", str(narration.get("trim_start", 0)),
                    "-t", str(narration["duration"]), "-i", str(downloaded[narration["url"]]),
                    "-filter_complex", f"[1:a]volume={narration['volume']},adelay={delay}|{delay}[vo];"
                    "[0:a][vo]amix=inputs=2:duration=first[voices]", "-map", "[voices]",
                    "-vn", "-ar", "16000", "-ac", "1", "-f", "f32le", str(pcm),
                ])

            for i, (clip, start, duration, has_audio) in enumerate(shot_intervals):
                cues = []
                if not clip.get("saved_speech_review") and (not review_script or clip.get("caption")) and (narration or (has_audio and clip.get("volume", 1) > 0)):
                    shot_pcm = workdir / "clip-voice.f32"
                    if narration:
                        # Slice the actual mixed voices on the same clock as the joined video.
                        with pcm.open("rb") as source, shot_pcm.open("wb") as target:
                            sample = round(start * 16000)
                            source.seek(sample * 4)
                            target.write(source.read((round((start + duration) * 16000) - sample) * 4))
                    else:
                        VideoComposeService._run([ffmpeg, "-y", "-i", str(rendered_clips[i]), "-map", "0:a:0",
                                                  "-vn", "-ar", "16000", "-ac", "1", "-f", "f32le", str(shot_pcm)])
                    if shot_pcm.stat().st_size:
                        cues = VideoComposeService.speech_overlays(
                            shot_pcm, duration, clip.get("caption") or title, width, delivery_settings,
                            expected_script=clip.get("caption", ""))
                if review_script or "version_id" in clip:
                    review, overlays = VideoComposeService._review_clip(
                        clip, start, duration, cues, narration, width, delivery_settings)
                    speech_review.append(review)
                    text_overlays.extend(overlays)
                else:
                    text_overlays.extend({**c, "start": start + c["start"], "end": start + c["end"]} for c in cues)


            if text_overlays or audio_tracks:
                command = [ffmpeg, "-y", "-i", str(base_path)]
                text_input_indexes: list[int] = []
                for index, overlay in enumerate(text_overlays):
                    text_image = workdir / f"text-{index:03d}.png"
                    VideoComposeService._render_text_image(overlay, text_image, width, height)
                    command += ["-loop", "1", "-i", str(text_image)]
                    text_input_indexes.append(len(text_input_indexes) + 1)
                audio_input_indexes: list[int] = []
                for track_index, track in enumerate(audio_tracks, 1):
                    source = downloaded[str(track["url"])]
                    audio_duration, has_audio = VideoComposeService._probe(source, ffprobe)
                    audio_end = float(track.get("trim_start", 0)) + float(track["duration"])
                    if not has_audio:
                        raise BusinessException(message=f"第 {track_index} 条音轨不包含可用音频", status_code=422)
                    if audio_end > audio_duration + 0.25:
                        raise BusinessException(message=f"第 {track_index} 条音轨的截取范围超出素材时长", status_code=422)
                    command += ["-ss", f"{float(track.get('trim_start', 0)):.3f}", "-t", f"{float(track['duration']):.3f}", "-i", str(source)]
                    audio_input_indexes.append(len(text_input_indexes) + len(audio_input_indexes) + 1)

                filters: list[str] = []
                current_video = "0:v"
                for index, (input_index, overlay) in enumerate(zip(text_input_indexes, text_overlays)):
                    output_label = f"vt{index}"
                    start, end = float(overlay.get("start", 0)), float(overlay["end"])
                    enable = f"gte(t,{start})*lt(t,{end})" if delivery_settings else f"between(t,{start},{end})"
                    filters.append(
                        f"[{current_video}][{input_index}:v]overlay=0:0:enable='{enable}'[{output_label}]"
                    )
                    current_video = output_label
                filters.append(f"[{current_video}]null[vout]")

                audio_labels = ["0:a"]
                track_labels = {}
                for list_index, (input_index, track) in enumerate(zip(audio_input_indexes, audio_tracks)):
                    label = f"music{list_index}"
                    delay = max(0, int(float(track.get("start", 0)) * 1000))
                    filters.append(
                        f"[{input_index}:a]volume={float(track.get('volume', .7))},"
                        f"adelay={delay}|{delay}[{label}]"
                    )
                    audio_labels.append(label)
                    if float(track.get("volume", .7)) > 0:
                        track_labels[track["id"]] = label
                if delivery_settings and "music" in track_labels:
                    voice = track_labels.get("narration")
                    if not voice and any(c.get("has_voiceover") and c.get("volume", 1) > 0 for c in clips):
                        voice = "0:a"
                    if voice:
                        music = track_labels["music"]
                        filters.extend([
                            f"[{voice}]asplit=2[voice_mix][voice_key]",
                            f"[voice_key]apad=whole_dur={timeline_duration:.3f}[voice_padded]",
                            f"[{music}][voice_padded]sidechaincompress=threshold=0.025:"
                            f"ratio={delivery_settings['music_duck_ratio']}:attack=20:release=300[ducked_music]",
                        ])
                        audio_labels[audio_labels.index(voice)] = "voice_mix"
                        audio_labels[audio_labels.index(music)] = "ducked_music"
                if len(audio_labels) > 1:
                    filters.append(
                        "".join(f"[{label}]" for label in audio_labels)
                        + f"amix=inputs={len(audio_labels)}:duration=first:dropout_transition=2[aout]"
                    )
                else:
                    filters.append("[0:a]anull[aout]")
                command += [
                    "-filter_complex", ";".join(filters), "-map", "[vout]", "-map", "[aout]",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-ar", "48000", "-ac", "2", "-t", f"{timeline_duration:.3f}",
                    "-movflags", "+faststart", str(final_path),
                ]
                VideoComposeService._run(command)
                if review_script and text_overlays:
                    def check_captions():
                        return VideoComposeService._missing_caption_frame(ffmpeg, workdir, base_path, final_path, text_overlays, fps)
                    missing = check_captions()
                    if missing:
                        for i, cue in enumerate(text_overlays):
                            first = math.ceil(cue["start"] * fps - 1e-7)
                            last = math.ceil(cue["end"] * fps - 1e-7) - 1
                            filters[i] = filters[i].split("enable=")[0] + f"enable='between(n,{first},{last})'[vt{i}]"
                        command[command.index("-filter_complex") + 1] = ";".join(filters)
                        VideoComposeService._run(command)
                        missing = check_captions()
                        if missing:
                            raise BusinessException(f"成片字幕画面核验失败（{missing['start']:.1f} 秒）：{missing['text']}", 422)
            else:
                shutil.copyfile(base_path, final_path)

            if delivery_settings:
                VideoComposeService._verify_delivery(final_path, ffprobe, width, height, timeline_duration, fps, len(clips))
            upload = oss_util.prepare_upload(user_id=user_id, file_type="video", suffix=".mp4")
            with final_path.open("rb") as stream:
                oss_util.upload_prepared_stream(stream, upload["key"], final_path.stat().st_size, "video/mp4")
            timeline_snapshot = {
                "clips": clips,
                "audio_tracks": audio_tracks,
                "text_overlays": text_overlays,
                "ratio": ratio,
                "resolution_mode": resolution_mode,
                "fps": fps,
                "quality": quality,
                "width": width,
                "height": height,
                "duration": timeline_duration,
            }
            if speech_review:
                timeline_snapshot["speech_review"] = speech_review
            if delivery_settings:
                timeline_snapshot["delivery_settings"] = delivery_settings
            with transaction.atomic():
                file_record = FileMapper.create_uploaded_file(
                    user_id=user_id,
                    file_name=upload["file_name"],
                    original_name=f"{title}.mp4",
                    file_type="video",
                    mime_type="video/mp4",
                    file_ext="mp4",
                    file_size=final_path.stat().st_size,
                    storage_type="oss",
                    storage_path=upload["key"],
                    public_url=upload["url"],
                    metadata={"source": "canvas_timeline_editor", "timeline": timeline_snapshot},
                    status=1,
                )
                task = GenerateTask.objects.create(
                    task_id=f"CANVAS-EDIT-{uuid4().hex}", user_id=user_id, task_type="video_to_video",
                    status="success", progress=100, title=title, prompt=f"剪辑 {len(clips)} 个视频片段",
                    params={"compatibility_source": "hidata_ai", **timeline_snapshot},
                    input_files=[{"file_id": video_files[url].id, "role": "input_video"} for url in video_urls],
                    result_summary={"clip_count": len(clips), "file_id": file_record.id, "duration": timeline_duration},
                    pricing_snapshot={"source": "local_ffmpeg"}, quoted_point=0, cost_point=0, finished_at=timezone.now(),
                )
                output = GenerateTaskOutput.objects.create(
                    task=task, user_id=user_id, output_type="video", file=file_record,
                    metadata={"source": "canvas_timeline_editor"}, sort_order=0,
                )
                UserAsset.objects.create(
                    user_id=user_id, task=task, output=output, file=file_record, asset_type="video",
                    title=title, visibility="private", metadata={"source": "canvas_timeline_editor"}, status=1,
                )
        return {
            "video_url": FileService.build_client_access_url(file_record),
            "task_id": task.task_id,
            "clip_count": len(clips),
            "file_id": file_record.id,
            "duration": timeline_duration,
            "status": "succeeded",
            "timeline": timeline_snapshot,
        }

    @staticmethod
    def merge(user_id: int, video_urls: list[str], ratio: str, source_node_ids: list[str]):
        urls = [str(value).strip() for value in video_urls if str(value).strip()]
        if len(urls) < 2:
            raise BusinessException(message="至少需要选择两个视频片段", status_code=422)
        by_url = VideoComposeService._resolve_owned_media(
            user_id,
            urls,
            {"video"},
        )
        ffmpeg, ffprobe = VideoComposeService._binary("ffmpeg"), VideoComposeService._binary("ffprobe")
        width, height = VideoComposeService.SIZE_BY_RATIO.get(ratio, (1280, 720))
        with tempfile.TemporaryDirectory(prefix="hidata-compose-") as temporary:
            workdir = Path(temporary)
            normalized = []
            downloaded = VideoComposeService._download_media(by_url, workdir)
            for index, url in enumerate(urls, 1):
                target = workdir / f"clip-{index:03d}.mp4"
                VideoComposeService._normalize(downloaded[url], target, width, height, ffmpeg, ffprobe)
                normalized.append(target)
            concat = workdir / "concat.txt"
            concat.write_text("".join(f"file '{item.as_posix()}'\n" for item in normalized), encoding="utf-8")
            final_path = workdir / "merged.mp4"
            VideoComposeService._run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat), "-c", "copy", "-movflags", "+faststart", str(final_path)])
            upload = oss_util.prepare_upload(user_id=user_id, file_type="video", suffix=".mp4")
            with final_path.open("rb") as stream:
                oss_util.upload_prepared_stream(stream, upload["key"], final_path.stat().st_size, "video/mp4")
            with transaction.atomic():
                file_record = FileMapper.create_uploaded_file(
                    user_id=user_id,
                    file_name=upload["file_name"],
                    original_name="canvas-merged.mp4",
                    file_type="video",
                    mime_type="video/mp4",
                    file_ext="mp4",
                    file_size=final_path.stat().st_size,
                    storage_type="oss",
                    storage_path=upload["key"],
                    public_url=upload["url"],
                    metadata={"source": "canvas_video_merge", "source_node_ids": source_node_ids},
                    status=1,
                )
                task = GenerateTask.objects.create(
                    task_id=f"CANVAS-MERGE-{uuid4().hex}",
                    user_id=user_id,
                    task_type="video_to_video",
                    status="success",
                    progress=100,
                    title="Canvas 视频合并",
                    prompt=f"合并 {len(urls)} 个 Canvas 视频",
                    params={"compatibility_source": "hidata_ai", "ratio": ratio, "source_node_ids": source_node_ids},
                    input_files=[{"file_id": by_url[url].id, "role": "input_video"} for url in urls],
                    result_summary={"video_count": len(urls), "file_id": file_record.id},
                    pricing_snapshot={"source": "local_ffmpeg"},
                    quoted_point=0,
                    cost_point=0,
                    finished_at=timezone.now(),
                )
                output = GenerateTaskOutput.objects.create(
                    task=task,
                    user_id=user_id,
                    output_type="video",
                    file=file_record,
                    metadata={"source": "canvas_video_merge"},
                    sort_order=0,
                )
                UserAsset.objects.create(
                    user_id=user_id,
                    task=task,
                    output=output,
                    file=file_record,
                    asset_type="video",
                    title="Canvas 视频合并",
                    visibility="private",
                    metadata={"source": "canvas_video_merge"},
                    status=1,
                )
        return {
            "video_url": FileService.build_client_access_url(
                file_record
            ),
            "file_id": file_record.id,
            "task_id": task.task_id,
            "video_count": len(urls),
            "status": "succeeded",
        }
