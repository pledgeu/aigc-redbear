"""Lossless removal of subtitle streams from local videos; no AI required.

This deliberately does not claim to detect or remove burned-in text. A video
can contain both subtitle streams and burned-in subtitles.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

from applications.hidata_backend.shared.media.runtime import media_executable


def remove_soft_subtitles(source: Path, destination: Path) -> Path:
    source = Path(source).resolve(strict=True)
    destination = Path(destination).absolute()
    if not source.is_file():
        raise ValueError("输入必须是本地视频文件")
    if destination.exists() or destination.is_symlink():
        raise FileExistsError("输出文件已存在，请选择新的文件名")
    if not destination.suffix:
        raise ValueError("输出文件需要视频容器扩展名，例如.mp4或.mkv")
    probe = subprocess.run(
        [
            media_executable("ffprobe"),
            "-v",
            "error",
            "-show_streams",
            "-of",
            "json",
            str(source),
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    streams = json.loads(probe.stdout).get("streams", [])
    if not any(stream.get("codec_type") == "video" for stream in streams):
        raise ValueError("输入文件不包含视频流")
    if not any(stream.get("codec_type") == "subtitle" for stream in streams):
        raise ValueError("未发现可移除的软字幕轨；如果画面仍有字幕，请使用视频修复模型")
    # Encode nothing: keep original video/audio packets, metadata and chapters.
    # Publish only a complete result, without ever overwriting an existing file.
    with tempfile.TemporaryDirectory(
        prefix=".subtitle-", dir=destination.parent
    ) as temp:
        output = Path(temp) / f"clean{destination.suffix}"
        subprocess.run(
            [
                media_executable("ffmpeg"),
                "-nostdin",
                "-v",
                "error",
                "-n",
                "-i",
                str(source),
                "-map",
                "0",
                "-map",
                "-0:s",
                "-c",
                "copy",
                "-map_metadata",
                "0",
                "-map_chapters",
                "0",
                str(output),
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=300,
        )
        os.link(output, destination)
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(
        description="移除视频软字幕轨，保留原始视频和音频编码；不处理画面内硬字幕"
    )
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        output = remove_soft_subtitles(args.source, args.destination)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"处理失败：{exc}\n")
    print(f"已移除软字幕轨：{output}（画面内嵌文字不受影响）")


if __name__ == "__main__":
    main()
