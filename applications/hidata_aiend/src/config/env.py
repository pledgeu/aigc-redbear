import os
from pathlib import Path

from dotenv import load_dotenv

# hidata_aiend项目根目录
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# 固定加载hidata_aiend/.env，
# 不依赖程序从哪个目录启动。
ENV_FILE = PROJECT_ROOT / ".env"

# override=False：
# 生产环境真实环境变量优先于.env文件。
load_dotenv(dotenv_path=ENV_FILE, override=False)


def get_env(key: str, default: str | None = None) -> str | None:
    """
    读取环境变量。

    优先读取操作系统或容器注入的环境变量，
    未配置时再使用.env中的值。
    """
    return os.getenv(key, default)
