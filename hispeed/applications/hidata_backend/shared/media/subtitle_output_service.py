"""Local, verified assembly of mask-guided repair; provider output is not final media."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

from PIL import Image, ImageFilter

from applications.hidata_backend.shared.media.errors import (
    MediaProcessingError as BusinessException,
)
from applications.hidata_backend.shared.media.runtime import media_executable
from applications.hidata_backend.shared.media.subtitle_mask_service import (
    normalize_subtitle_mask,
)


def inspect_video(path: Path) -> dict:
    result = subprocess.run(
        [
            media_executable("ffprobe"),
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_streams",
            "-show_frames",
            "-show_entries",
            "stream=width,height,pix_fmt,color_transfer,avg_frame_rate:stream_side_data=rotation:frame=best_effort_timestamp_time",
            "-of",
            "json",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=300,
    )
    data = json.loads(result.stdout)
    if not data.get("streams") or not data.get("frames"):
        raise ValueError("视频不包含可解码的画面")
    stream = data["streams"][0]
    pts = [float(frame["best_effort_timestamp_time"]) for frame in data["frames"]]
    fps = Fraction(stream["avg_frame_rate"])
    if (
        fps <= 0
        or abs(pts[0]) > 0.002
        or any(abs(t - i / fps) > 0.002 for i, t in enumerate(pts))
    ):
        raise ValueError("当前合成要求从零开始的恒定帧率视频，请先规范时间轴再提交模型")
    if any(item.get("rotation", 0) % 360 for item in stream.get("side_data_list", [])):
        raise ValueError("请先应用视频旋转，再按显示尺寸制作蒙版并提交模型")
    if stream.get("pix_fmt") not in {
        "yuv420p",
        "yuvj420p",
        "yuv422p",
        "yuv444p",
        "rgb24",
        "bgr24",
        "gbrp",
    }:
        raise ValueError("当前合成只支持8位SDR视频，不能隐式降低HDR或高位深画质")
    if stream.get("color_transfer") in {"smpte2084", "arib-std-b67"}:
        raise ValueError("HDR视频需要单独的色彩处理流程")
    return {
        "width": stream["width"],
        "height": stream["height"],
        "fps": str(fps),
        "frames": len(pts),
        "duration": float(len(pts) / fps),
    }


def audio_packets(path: Path) -> list:
    result = subprocess.run(
        [
            media_executable("ffprobe"),
            "-v",
            "error",
            "-select_streams",
            "a",
            "-show_packets",
            "-show_data_hash",
            "sha256",
            "-show_entries",
            "packet=stream_index,pts_time,duration_time,data_hash",
            "-of",
            "json",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=300,
    )
    # Stream indexes can change when subtitle/data tracks are removed.
    streams = {}
    for packet in json.loads(result.stdout).get("packets", []):
        streams.setdefault(packet["stream_index"], []).append(
            (
                packet["data_hash"],
                float(packet.get("pts_time", 0)),
                float(packet.get("duration_time", 0)),
            )
        )
    return [streams[index] for index in sorted(streams)]


def finalize_subtitle_repair(
    source: Path,
    repaired: Path,
    mask: Path,
    destination: Path,
    *,
    active_frame_ranges: list[tuple[int, int]] | None = None,
    feather_pixels: int = 0,
) -> dict:
    """Use model pixels only in the mask; ranges are inclusive start/exclusive end.

    Ranges must come from checked subtitle timing, never assumed from silence.
    This checks media integrity, not the visual truth of reconstructed backgrounds.
    """
    source, repaired, mask = (
        Path(p).resolve(strict=True) for p in (source, repaired, mask)
    )
    destination = Path(destination).absolute()
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("输出文件已存在，请选择新的文件名")
    if destination.suffix.lower() != ".mp4":
        raise ValueError("当前字幕合成输出需要.mp4扩展名")
    if type(feather_pixels) is not int or not 0 <= feather_pixels <= 8:
        raise ValueError("融合边缘宽度必须为0到8像素，且蒙版须留出相应的无字幕边距")
    original, generated = inspect_video(source), inspect_video(repaired)
    if original != generated:
        raise ValueError("模型结果的尺寸、帧率或帧数与原片不一致，已停止合成")
    if original["width"] % 2 or original["height"] % 2:
        raise ValueError("当前MP4输出要求视频宽高为偶数")
    checked_mask, mask_report = normalize_subtitle_mask(
        mask.read_bytes(),
        padding=0,
        expected_size=(original["width"], original["height"]),
    )
    ranges = (
        active_frame_ranges
        if active_frame_ranges is not None
        else [(0, original["frames"])]
    )
    if not isinstance(ranges, (list, tuple)) or any(
        not isinstance(item, (list, tuple)) or len(item) != 2 for item in ranges
    ):
        raise ValueError("字幕帧区间必须是开始帧和结束帧组成的数组")
    previous = 0
    for start, end in ranges:
        if (
            type(start) is not int
            or type(end) is not int
            or not previous <= start < end <= original["frames"]
        ):
            raise ValueError("字幕帧区间必须按顺序排列、不重叠且在原视频范围内")
        previous = end
    enable = "+".join(f"between(n,{start},{end - 1})" for start, end in ranges) or "0"
    with tempfile.TemporaryDirectory(
        prefix=".subtitle-final-", dir=destination.parent
    ) as temp:
        normalized_mask = Path(temp) / "mask.png"
        normalized_mask.write_bytes(checked_mask)
        if feather_pixels:
            # Feather inward only: never alter pixels outside the approved mask.
            # Callers must leave this margin around glyphs to avoid text leakage.
            with Image.open(normalized_mask) as binary:
                alpha = binary.copy()
                for radius in range(1, feather_pixels + 1):
                    eroded = binary.filter(ImageFilter.MinFilter(2 * radius + 1))
                    alpha = Image.blend(alpha, eroded, 1 / (radius + 1))
                alpha.save(normalized_mask)
        output = Path(temp) / "clean.mp4"
        video_only = Path(temp) / "video.mp4"
        # Expand grayscale into all RGB planes. A YUV mask's neutral chroma
        # would blend color outside the white area, even when luma is black.
        graph = (
            "[0:v:0]format=gbrp[base];[1:v:0]format=gbrp[repair];[2:v:0]format=gbrp[mask];"
            f"[base][repair][mask]maskedmerge=planes=7:enable='{enable}',format=yuv420p[out]"
        )
        subprocess.run(
            [
                media_executable("ffmpeg"),
                "-nostdin",
                "-v",
                "error",
                "-n",
                "-i",
                str(source),
                "-i",
                str(repaired),
                "-loop",
                "1",
                "-framerate",
                original["fps"],
                "-i",
                str(normalized_mask),
                "-filter_complex",
                graph,
                "-map",
                "[out]",
                "-an",
                "-c:v",
                "libx264",
                "-crf",
                "16",
                "-preset",
                "medium",
                "-fps_mode",
                "passthrough",
                "-frames:v",
                str(original["frames"]),
                str(video_only),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=900,
        )
        # Frame-limited encoding can stop audio demux early. Remux separately,
        # without -shortest or -t, to preserve even the final AAC packet.
        subprocess.run(
            [
                media_executable("ffmpeg"),
                "-nostdin",
                "-v",
                "error",
                "-n",
                "-i",
                str(video_only),
                "-i",
                str(source),
                "-map",
                "0:v:0",
                "-map",
                "1:a?",
                "-c",
                "copy",
                "-map_metadata",
                "1",
                "-map_chapters",
                "1",
                "-movflags",
                "+faststart",
                str(output),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=300,
        )
        if inspect_video(output) != original:
            raise ValueError("合成视频的尺寸或时间轴验证失败，未发布输出")
        before, after = audio_packets(source), audio_packets(output)
        if len(before) != len(after) or any(
            len(a) != len(b)
            or any(
                x[0] != y[0] or abs(x[1] - y[1]) > 0.001 or abs(x[2] - y[2]) > 0.001
                for x, y in zip(a, b)
            )
            for a, b in zip(before, after)
        ):
            raise ValueError("原音频数据或时间戳验证失败，未发布输出")
        os.link(output, destination)
    return {
        "output": str(destination),
        **original,
        "mask": mask_report,
        "audio_tracks_preserved": len(before),
        "active_frame_ranges": ranges,
        "feather_pixels": feather_pixels,
        "visual_review_required": True,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="仅合成字幕蒙版区域，保留原音频并检查模型结果时间轴"
    )
    for name in ("source", "repaired", "mask", "destination"):
        parser.add_argument(name, type=Path)
    parser.add_argument(
        "--ranges",
        type=Path,
        help="已核对的字幕帧区间JSON，例如[[0,120],[200,300]]，结束帧不包含",
    )
    parser.add_argument(
        "--feather",
        type=int,
        default=0,
        help="向内融合像素0到8；蒙版必须为字幕保留足够边距",
    )
    args = parser.parse_args()
    try:
        ranges = json.loads(args.ranges.read_text()) if args.ranges else None
        result = finalize_subtitle_repair(
            args.source,
            args.repaired,
            args.mask,
            args.destination,
            active_frame_ranges=ranges,
            feather_pixels=args.feather,
        )
    except (OSError, ValueError, subprocess.SubprocessError, BusinessException) as exc:
        parser.exit(1, f"合成失败：{exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
