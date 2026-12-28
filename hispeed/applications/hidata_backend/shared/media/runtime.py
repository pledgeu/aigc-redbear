"""Resolve media executables without depending on a developer machine path."""

import os
import shutil
from pathlib import Path


def media_executable(name: str) -> str:
    if name not in {"ffmpeg", "ffprobe"}:
        raise ValueError("Unsupported media executable")
    configured = os.getenv(f"MEDIA_{name.upper()}_PATH", "").strip()
    if configured:
        path = Path(configured).expanduser()
        if not path.is_absolute() or not path.is_file():
            raise ValueError(f"MEDIA_{name.upper()}_PATH 必须指向有效的绝对文件路径")
        return str(path)
    resolved = shutil.which(name)
    if not resolved:
        raise ValueError(
            f"媒体服务缺少 {name}，请配置 MEDIA_{name.upper()}_PATH 或 PATH"
        )
    return resolved
