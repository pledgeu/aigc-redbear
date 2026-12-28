import os
from pathlib import Path

from dotenv import load_dotenv

# 当前文件：
# hidata_canvas_backend/src/config/env.py
#
# parents[0] = config
# parents[1] = src
# parents[2] = hidata_canvas_backend
BACKEND_ROOT = Path(__file__).resolve().parents[2]

ENV_FILE = BACKEND_ROOT / ".env"

# 优先使用操作系统或部署平台提供的环境变量。
# 本地开发时再从 hidata_canvas_backend/.env 加载。
load_dotenv(
    dotenv_path=ENV_FILE,
    override=False,
)


def get_env(
    key: str,
    default: str | None = None,
) -> str | None:
    """
    读取环境变量。

    优先级：
    1. 操作系统或部署平台环境变量；
    2. hidata_canvas_backend/.env；
    3. 调用方提供的默认值。
    """
    return os.getenv(
        key,
        default,
    )
