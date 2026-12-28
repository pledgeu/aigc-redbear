from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

import httpx
from django.db import transaction
from django.utils import timezone
from PIL import Image, ImageColor, ImageDraw, ImageFont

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
            with target.open("wb") as output:
                download_public_media(FileService.build_access_url(record), destination=output,
                    max_bytes=512 * 1024 * 1024, timeout_seconds=900, label="视频剪辑素材")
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
            while len(paragraph) > max_chars:
                lines.append(paragraph[:max_chars])
                paragraph = paragraph[max_chars:]
            lines.append(paragraph)
        rendered = "\n".join(lines)
        box = draw.multiline_textbbox((0, 0), rendered, font=font, spacing=8, stroke_width=2)
        text_width, text_height = box[2] - box[0], box[3] - box[1]
        x = max(0, min(width - text_width, (width - text_width) * float(overlay.get("x", .5))))
        y = max(0, min(height - text_height, (height - text_height) * float(overlay.get("y", .82))))
        draw.multiline_text(
            (x, y), rendered, font=font, fill=ImageColor.getrgb(str(overlay.get("color", "#ffffff"))),
            spacing=8, align="center", stroke_width=2, stroke_fill=(0, 0, 0, 190),
        )
        image.save(target, format="PNG")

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
            else:
                width, height = VideoComposeService.SIZE_BY_RATIO.get(ratio, (1280, 720))
            if quality == "standard" and resolution_mode == "preset":
                width = max(2, int(width * 0.75) // 2 * 2)
                height = max(2, int(height * 0.75) // 2 * 2)
            rendered_clips: list[Path] = []
            timeline_duration = 0.0
            for index, clip in enumerate(clips, 1):
                source = downloaded[str(clip["url"])]
                source_duration, has_audio = VideoComposeService._probe(source, ffprobe)
                trim_start = float(clip.get("trim_start", 0))
                trim_end = float(clip["trim_end"])
                if trim_start >= source_duration or trim_end > source_duration + 0.25:
                    raise BusinessException(message=f"第 {index} 个片段的裁剪范围超出原视频时长", status_code=422)
                source_length = min(trim_end, source_duration) - trim_start
                speed = float(clip.get("speed", 1))
                output_length = source_length / speed
                timeline_duration += output_length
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
                if fade_in > 0:
                    vf += f",fade=t=in:st=0:d={fade_in:.3f}"
                if fade_out > 0:
                    vf += f",fade=t=out:st={max(0, output_length - fade_out):.3f}:d={fade_out:.3f}"
                command = [ffmpeg, "-y", "-ss", f"{trim_start:.3f}", "-t", f"{source_length:.3f}", "-i", str(source)]
                if not has_audio:
                    command += ["-f", "lavfi", "-t", f"{output_length:.3f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
                command += [
                    "-map", "0:v:0", "-map", "0:a:0" if has_audio else "1:a:0",
                    "-vf", vf,
                    "-af", f"volume={float(clip.get('volume', 1))},atempo={speed}" if has_audio else "volume=0",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-ar", "48000", "-ac", "2", "-shortest", "-movflags", "+faststart", str(target),
                ]
                VideoComposeService._run(command)
                rendered_clips.append(target)

            concat = workdir / "concat.txt"
            concat.write_text("".join(f"file '{item.as_posix()}'\n" for item in rendered_clips), encoding="utf-8")
            base_path = workdir / "base.mp4"
            VideoComposeService._run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat), "-c", "copy", "-movflags", "+faststart", str(base_path)])
            final_path = workdir / "timeline.mp4"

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
                    filters.append(
                        f"[{current_video}][{input_index}:v]overlay=0:0:"
                        f"enable='between(t,{float(overlay.get('start', 0))},{float(overlay['end'])})'[{output_label}]"
                    )
                    current_video = output_label
                filters.append(f"[{current_video}]null[vout]")

                audio_labels = ["0:a"]
                for list_index, (input_index, track) in enumerate(zip(audio_input_indexes, audio_tracks)):
                    label = f"music{list_index}"
                    delay = max(0, int(float(track.get("start", 0)) * 1000))
                    filters.append(
                        f"[{input_index}:a]volume={float(track.get('volume', .7))},"
                        f"adelay={delay}|{delay}[{label}]"
                    )
                    audio_labels.append(label)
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
            else:
                shutil.copyfile(base_path, final_path)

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
