"""Verify mask-guided provider output before publishing a generated video."""

import base64
import hashlib

from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from applications.hidata_backend.shared.media.subtitle_mask_service import (
    download_public_media,
)
from applications.hidata_backend.shared.media.subtitle_output_service import (
    finalize_subtitle_repair,
)


@contextmanager
def verified_subtitle_media(task, provider_video_url: str):
    videos = [
        item
        for item in task.input_files
        if item.get("role") in {"input_video", "reference_video"}
    ]
    masks = [item for item in task.input_files if item.get("role") == "reference_image"]
    automatic = ((getattr(task, "params", None) or {}).get("provider_options") or {}).get("auto_detect") is True
    state = (((getattr(task, "result_summary", None) or {}).get("_provider_job") or {}).get("provider_state") or {}).get("automatic_repair")
    if automatic and (not isinstance(state, dict) or state.get("version") != 1):
        raise ValueError("自动字幕修复缺少持久化的精确蒙版，不能发布未验证结果")
    if len(videos) != 1 or len(masks) != (0 if automatic else 1):
        raise ValueError("字幕修复必须保留一个原视频和一个精准蒙版的持久文件引用")
    with TemporaryDirectory(prefix="hidata-subtitle-final-") as temporary:
        directory = Path(temporary)
        source, repaired, mask, output = [
            directory / name
            for name in ("source.mp4", "repaired.mp4", "mask.png", "verified.mp4")
        ]
        # Prefer fresh signed input URLs over the potentially expired provider checkpoint.
        private_video = videos[0].get("private_open_object_key") or videos[0].get("private_showcase_remix")
        downloads = [
            (state["source_url"] if automatic and not private_video else videos[0]["public_url"], source, 256 * 1024 * 1024),
            (provider_video_url, repaired, 256 * 1024 * 1024),
        ]
        if automatic:
            encoded_mask = state.get("mask_base64", "")
            if not isinstance(encoded_mask, str) or len(encoded_mask) > 12 * 1024 * 1024:
                raise ValueError("持久化字幕蒙版无效")
            mask.write_bytes(base64.b64decode(encoded_mask, validate=True))
        else:
            downloads.append((masks[0]["public_url"], mask, 8 * 1024 * 1024))
        for url, path, maximum in downloads:
            with path.open("xb") as stream:
                download_public_media(
                    url,
                    destination=stream,
                    max_bytes=maximum,
                    timeout_seconds=60,
                    label="字幕修复素材",
                )
        if automatic and hashlib.sha256(source.read_bytes()).hexdigest() != state["source_sha256"]:
            raise ValueError("字幕修复原视频内容发生变化，已停止合成")
        report = finalize_subtitle_repair(source, repaired, mask, output)
        report.pop("output", None)
        yield output, report
