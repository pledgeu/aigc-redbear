import os
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, Tuple

import alibabacloud_oss_v2 as oss


# Use credentials explicitly supplied for the current deployment.
ALIYUN_OSS_ACCESS_KEY_ID = os.getenv("ALIYUN_OSS_ACCESS_KEY_ID", "")
ALIYUN_OSS_ACCESS_KEY_SECRET = os.getenv("ALIYUN_OSS_ACCESS_KEY_SECRET", "")
ALIYUN_OSS_REGION = os.getenv("ALIYUN_OSS_REGION", "")
ALIYUN_OSS_BUCKET = os.getenv("ALIYUN_OSS_BUCKET", "")
ALIYUN_OSS_ENDPOINT = os.getenv("ALIYUN_OSS_ENDPOINT", "")

MAX_WORKERS = 5

# ==================================================


def normalize_prefix(prefix: str) -> str:
    """标准化 OSS 目录。"""
    prefix = prefix.replace("\\", "/").strip().lstrip("/")

    if prefix and not prefix.endswith("/"):
        prefix += "/"

    return prefix


def choose_local_directory() -> Path:
    """弹出窗口，让用户选择本地保存目录。"""
    selected_directory = ""

    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)

        selected_directory = filedialog.askdirectory(
            title="请选择 OSS 文件的本地保存目录"
        )

        root.destroy()

    except Exception as error:
        print(f"无法打开目录选择窗口：{error}")

    if not selected_directory:
        selected_directory = input("请输入本地保存目录：").strip()

    if not selected_directory:
        raise RuntimeError("没有选择本地保存目录")

    local_root = Path(selected_directory).expanduser().resolve()

    local_root.mkdir(
        parents=True,
        exist_ok=True,
    )

    return local_root


def create_client() -> oss.Client:
    """使用当前环境变量创建 OSS 客户端。"""
    if not ALIYUN_OSS_ACCESS_KEY_ID or ALIYUN_OSS_ACCESS_KEY_ID.startswith("请填写"):
        raise ValueError("尚未填写新的 AccessKey ID")

    if not ALIYUN_OSS_ACCESS_KEY_SECRET or ALIYUN_OSS_ACCESS_KEY_SECRET.startswith(
        "请填写"
    ):
        raise ValueError("尚未填写新的 AccessKey Secret")

    if not (ALIYUN_OSS_REGION and ALIYUN_OSS_BUCKET and ALIYUN_OSS_ENDPOINT):
        raise ValueError("请配置 ALIYUN_OSS_REGION、ALIYUN_OSS_BUCKET 和 ALIYUN_OSS_ENDPOINT")

    credentials_provider = oss.credentials.StaticCredentialsProvider(
        access_key_id=ALIYUN_OSS_ACCESS_KEY_ID,
        access_key_secret=ALIYUN_OSS_ACCESS_KEY_SECRET,
    )

    config = oss.config.load_default()
    config.credentials_provider = credentials_provider
    config.region = ALIYUN_OSS_REGION
    config.endpoint = ALIYUN_OSS_ENDPOINT

    return oss.Client(config)


def safe_local_path(
    local_root: Path,
    relative_key: str,
) -> Path:
    """安全生成本地文件路径。"""
    normalized_key = relative_key.replace("\\", "/").lstrip("/")

    parts = [part for part in normalized_key.split("/") if part not in ("", ".")]

    if not parts:
        raise ValueError(f"无效文件路径：{relative_key}")

    if ".." in parts:
        raise ValueError(f"不安全的文件路径：{relative_key}")

    for part in parts:
        if part == "..":
            raise ValueError(f"路径中不能包含 ..：{relative_key}")

        if ":" in part:
            raise ValueError(f"路径中包含非法冒号：{relative_key}")

    return local_root.joinpath(*parts)


def list_objects(
    client: oss.Client,
    prefix: str,
) -> Dict[str, int]:
    """列出 OSS 指定目录中的全部文件。"""
    objects: Dict[str, int] = {}
    continuation_token = None

    print(f"\n正在扫描：oss://{ALIYUN_OSS_BUCKET}/{prefix}")

    while True:
        request = oss.ListObjectsV2Request(
            bucket=ALIYUN_OSS_BUCKET,
            prefix=prefix,
            max_keys=1000,
            continuation_token=continuation_token,
        )

        result = client.list_objects_v2(request)

        for item in result.contents or []:
            # 跳过 OSS 的空文件夹标记
            if item.key.endswith("/") and item.size == 0:
                continue

            objects[item.key] = item.size

        continuation_token = result.next_continuation_token

        if not continuation_token:
            break

    return objects


def download_one(
    client: oss.Client,
    prefix: str,
    object_key: str,
    object_size: int,
    local_root: Path,
) -> Tuple[str, str]:
    """下载单个文件。"""
    if prefix and object_key.startswith(prefix):
        relative_key = object_key[len(prefix) :]
    else:
        relative_key = object_key

    local_path = safe_local_path(
        local_root,
        relative_key,
    )

    if (
        local_path.exists()
        and local_path.is_file()
        and local_path.stat().st_size == object_size
    ):
        return object_key, "skipped"

    local_path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temp_path = local_path.with_name(local_path.name + ".part")

    try:
        request = oss.GetObjectRequest(
            bucket=ALIYUN_OSS_BUCKET,
            key=object_key,
        )

        client.get_object_to_file(
            request,
            str(temp_path),
        )

        downloaded_size = temp_path.stat().st_size

        if downloaded_size != object_size:
            raise IOError(
                f"文件大小不一致：OSS={object_size} 字节，本地={downloaded_size} 字节"
            )

        os.replace(temp_path, local_path)

        return object_key, "downloaded"

    except Exception:
        if temp_path.exists():
            try:
                temp_path.unlink()
            except OSError:
                pass

        raise


def main() -> int:
    print("============= OSS 批量下载 =============")

    prefix_input = input("请输入 OSS 目录，例如 project/data/images/：").strip()

    if not prefix_input:
        print("OSS 目录不能为空。", file=sys.stderr)
        return 1

    prefix = normalize_prefix(prefix_input)
    local_root = choose_local_directory()

    print("\n============= 下载配置 =============")
    print(f"Region：{ALIYUN_OSS_REGION}")
    print(f"Bucket：{ALIYUN_OSS_BUCKET}")
    print(f"OSS 目录：oss://{ALIYUN_OSS_BUCKET}/{prefix}")
    print(f"本地目录：{local_root}")
    print(f"并发数量：{MAX_WORKERS}")
    print("====================================")

    client = create_client()

    objects = list_objects(
        client,
        prefix,
    )

    if not objects:
        print("\n指定的 OSS 目录中没有找到文件。")
        return 0

    total = len(objects)

    print(f"\n共找到 {total} 个文件，开始下载。\n")

    downloaded = 0
    skipped = 0
    failed = 0
    completed = 0

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {
            executor.submit(
                download_one,
                client,
                prefix,
                object_key,
                object_size,
                local_root,
            ): object_key
            for object_key, object_size in objects.items()
        }

        for future in as_completed(futures):
            completed += 1
            object_key = futures[future]

            try:
                _, status = future.result()

                if status == "skipped":
                    skipped += 1
                    print(f"[{completed}/{total}] 已经存在：{object_key}")
                else:
                    downloaded += 1
                    print(f"[{completed}/{total}] 下载完成：{object_key}")

            except Exception as error:
                failed += 1
                print(
                    f"[{completed}/{total}] 下载失败：{object_key}\n    原因：{error}",
                    file=sys.stderr,
                )

    print("\n============= 下载结果 =============")
    print(f"成功下载：{downloaded}")
    print(f"已经存在：{skipped}")
    print(f"下载失败：{failed}")
    print(f"保存目录：{local_root}")
    print("====================================")

    return 1 if failed else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())

    except KeyboardInterrupt:
        print("\n用户取消运行。")
        raise SystemExit(130)

    except Exception as error:
        print(
            f"\n程序运行失败：{error}",
            file=sys.stderr,
        )
        raise SystemExit(1)

# OSS 目录示例：project/data/images/
