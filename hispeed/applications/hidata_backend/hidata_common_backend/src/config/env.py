import os
from pathlib import Path

from dotenv import load_dotenv

# 当前文件：
# hidata_common_backend/src/config/env.py
#
# parents[0] = config
# parents[1] = src
# parents[2] = hidata_common_backend
BACKEND_ROOT = Path(__file__).resolve().parents[2]

ENV_FILE = BACKEND_ROOT / ".env"

# 明确加载hidata_backend/.env，
# 不依赖程序启动时的工作目录。
#
# override=False表示：
# 如果操作系统或部署平台已经设置环境变量，
# 优先使用外部环境变量，不被.env覆盖。
load_dotenv(dotenv_path=ENV_FILE, override=False)


def get_env(key: str, default: str | None = None) -> str | None:
    """
    读取环境变量。

    优先级：
    1. 操作系统或部署平台环境变量；
    2. hidata_common_backend/.env；
    3. 调用方提供的默认值。
    """
    return os.getenv(key, default)
