#!/usr/bin/env python3
"""Exercise HiSpeed's public media API with a customer API key. See sdks/media-probe.md."""
import argparse
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import tempfile
from uuid import uuid4

# Use the bundled customer SDK, never import the server or read its environment files.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sdks/python/src"))
from hidata import ApiError, Client, GenerationError, WaitTimeout  # noqa: E402


PRESETS = {
    "image": {
        "model": "doubao-seedream-5-5",
        "prompt": "金色晨光照亮蓝绿色海湾，一只朱红色折纸帆船在涟漪中向右航行，白色三角帆，远山虚化，水面低机位微距摄影，无字无人。",
        "parameters": {"mode": "text-to-image", "size": "16:9", "count": 1,
                       "resolution": "2k", "output_format": "jpeg"},
    },
    "video": {
        "model": "muse-video",
        "prompt": "朱红色折纸帆船在清澈海湾中缓缓向右漂动，倒影随微风破碎，阳光闪烁，镜头低位平稳跟拍，一镜到底，不出现文字或人物。",
        "parameters": {"mode": "text-to-video", "count": 1, "duration": "4", "mute_voice": True,
                       "resolution": "720p", "aspect_ratio": "16:9", "skill_preset": ["rack_focus_mood"],
                       "style_preset": "cinematic_realistic"},
    },
    "music": {
        "model": "music",
        "prompt": "用清亮女声唱一段原创的海边晨曲，木吉他轻扫，手鼓和钟琴在副歌加入。",
        "parameters": {"operation": "generate", "mode": "song", "version": "chirp-v6",
                       "title": "海湾的纸船", "style": "acoustic folk, glockenspiel, soft percussion, 96 bpm",
                       "lyrics": "晨风叠起一片帆\n轻轻推开一湾蓝\n海鸟捎来一封信\n邀我去看岸那边",
                       "vocal_gender": "f", "negative_tags": "distortion, heavy metal",
                       "duration": 30, "bitrate": "256000", "sample_rate": "44100"},
    },
}
KINDS = {"image": "image", "video": "video", "music": "audio"}


class ProbeError(Exception):
    """Only static diagnostics or known job names, never raw API responses."""


def arguments(argv):
    parser = argparse.ArgumentParser(description="HiSpeed 媒体接口测试。默认只报价。")
    parser.add_argument("--jobs", default="image,video,music", help="逗号分隔，image、video 或 music")
    parser.add_argument("--reference", type=Path, help="上传本地图片，用于图片编辑和视频首帧")
    parser.add_argument("--config", type=Path, help="JSON 参数覆盖文件")
    parser.add_argument("--out", type=Path, required=True, help="本次输出目录，重试时使用同一目录")
    parser.add_argument("--submit", action="store_true", help="按报价提交真实任务，可能产生费用")
    parser.add_argument("--max-points", type=int, help="所有所选任务合计报价上限")
    parser.add_argument("--timeout", type=float, default=1200, help="每个任务等待秒数，默认 1200")
    args = parser.parse_args(argv)
    args.jobs = [name.strip() for name in args.jobs.split(",")]
    if set(args.jobs) - PRESETS.keys() or len(set(args.jobs)) != len(args.jobs):
        parser.error("任务类型无效或重复")
    if args.submit and args.max_points is None:
        parser.error("真实提交需要 --max-points 总上限")
    if args.max_points is not None and args.max_points < 0:
        parser.error("积分上限不能为负")
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("等待时长必须为正数")
    if args.reference and args.jobs == ["music"]:
        parser.error("音乐测试不需要参考图")
    return args


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def save(path, value):
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as fp:
        temp = Path(fp.name)
        json.dump(value, fp, ensure_ascii=False, indent=2, allow_nan=False)
        fp.flush()
        os.fsync(fp.fileno())
    temp.replace(path)


def requests_for(args):
    config = json.loads(args.config.read_text(encoding="utf-8")) if args.config else {}
    if not isinstance(config, dict) or config.keys() - PRESETS.keys():
        raise ProbeError("配置顶层仅支持 image、video 和 music")
    jobs = {}
    for name in args.jobs:
        preset, overrides = PRESETS[name], config.get(name, {})
        if not isinstance(overrides, dict) or overrides.keys() - {"prompt", "parameters"}:
            raise ProbeError(f"{name} 仅支持覆盖 prompt、parameters")
        params = preset["parameters"].copy()
        if args.reference and name != "music":
            params["mode"] = "image-edit" if name == "image" else "first-frame"
        patch = overrides.get("parameters", {})
        if not isinstance(patch, dict) or patch.keys() - params.keys():
            raise ProbeError(f"{name} 包含不适用的参数")
        params.update(patch)
        params = {k: v for k, v in params.items() if v is not None}
        if name == "music" and params.get("operation") != "generate":
            raise ProbeError("Suno 测试仅支持生成新歌")
        prompt = overrides.get("prompt", preset["prompt"])
        if not isinstance(prompt, str) or not prompt.strip():
            raise ProbeError(f"{name} 提示词不能为空")
        jobs[name] = dict(model=preset["model"], prompt=prompt, parameters=params)
    return jobs


def extension(path, kind):
    with path.open("rb") as stream:
        head = stream.read(16)
    signatures = {"image": [(b"\xff\xd8\xff", "jpg"), (b"\x89PNG\r\n\x1a\n", "png")],
                  "audio": [(b"ID3", "mp3"), (b"fLaC", "flac"), (b"OggS", "ogg")],
                  "video": [(b"\x1aE\xdf\xa3", "webm")]}
    for magic, ext in signatures[kind]:
        if head.startswith(magic):
            return ext
    if head[4:8] == b"ftyp" and kind in {"audio", "video"}:
        return "mp4" if kind == "video" else "m4a"
    if kind == "audio" and head.startswith(b"RIFF") and head[8:12] == b"WAVE":
        return "wav"
    if kind == "audio" and len(head) >= 2 and head[0] == 255 and head[1] & 0xE0 == 0xE0:
        return "aac" if head[1] & 0x06 == 0 else "mp3"
    raise ProbeError("返回文件与预期媒体格式不符，请检查下载内容")


def download(client, name, task, folder):
    files = []
    for index, output in enumerate(task["outputs"], 1):
        if output["type"] != KINDS[name]:
            raise ProbeError(f"{name} 输出类型不匹配")
        path = client.download_output(output, folder / f"{name}-{index}.part")
        final = path.with_suffix("." + extension(path, output["type"]))
        path.replace(final)
        files.append({"name": final.name, "file_id": output["file_id"],
                      "bytes": final.stat().st_size, "sha256": digest(final)})
    if not files:
        raise ProbeError(f"{name} 缺少输出")
    return files


def run(client, args, base, key):
    jobs = requests_for(args)
    binding = [base.rstrip("/"), key, jobs, digest(args.reference) if args.reference else None]
    fingerprint = hashlib.sha256(json.dumps(binding, sort_keys=True, allow_nan=False).encode()).hexdigest()
    statefile = args.out / ".resume.json"
    public = args.out / "report.json"
    state = {"fingerprint": fingerprint, "jobs": {}}
    if statefile.exists():
        state = json.loads(statefile.read_text(encoding="utf-8"))
        if state["fingerprint"] != fingerprint:
            raise ProbeError("此目录已绑定其他参数、地址、图片或 Key，请核对参数或使用新目录")
    elif public.exists():
        raise ProbeError("恢复记录缺失，请先核对已有任务，避免重复提交")
    rows = state["jobs"]

    def checkpoint():
        save(statefile, state)
        summary = {name: {k: v for k, v in row.items() if k != "idempotency_key"}
                   for name, row in rows.items()}
        save(public, {"jobs": summary, "quoted_points": sum(x["quoted_points"] for x in rows.values()),
                      "charged_points": sum(x.get("charged_points", 0) for x in rows.values())})

    if args.reference:
        if "reference" not in state:
            upload = client.upload_file(args.reference)
            if upload["type"] != "image":
                raise ProbeError("参考文件类型必须是图片")
            state["reference"] = upload["file_id"]
            checkpoint()
        for name, body in jobs.items():
            if name != "music":
                body["input_files"] = [{"file_id": state["reference"], "role": "supplier_images"}]

    # Obtain the entire budget before the first paid request. Once submitted, retain the
    # exact original max_points as the server includes that field in the request hash.
    for name, body in jobs.items():
        if "idempotency_key" not in rows.get(name, {}):
            quote = client.quote(**body)["quoted_points"]
            if type(quote) is not int or quote < 0:
                raise ProbeError(f"{name} 报价无效")
            rows[name] = dict(model=body["model"], parameter_names=sorted(body["parameters"]),
                              input_roles=[item["role"] for item in body.get("input_files", [])],
                              quoted_points=quote, status="quoted")
            checkpoint()
        print(name, body["model"], "预计积分", rows[name]["quoted_points"], flush=True)
    total = sum(r["quoted_points"] for r in rows.values())
    print("合计预计积分", total, flush=True)
    if args.max_points is not None and total > args.max_points:
        raise ProbeError("报价超过总上限，本次未提交新任务")
    if not args.submit:
        return

    for name, body in jobs.items():
        row = rows[name]
        row.setdefault("idempotency_key", str(uuid4()))
        checkpoint()
        if "task_id" in row:
            task = client.get_generation(row["task_id"])
        else:
            task = client.generate(**body, max_points=row["quoted_points"], idempotency_key=row["idempotency_key"])
            row.update(task_id=task["task_id"], status=task["status"])
            checkpoint()
        print(name, task["task_id"], task["status"], flush=True)
        try:
            task = client.wait(task, timeout=args.timeout, poll_interval=4)
        except GenerationError as exc:
            row.update(status=exc.task["status"], charged_points=exc.task.get("charged_points", 0))
            checkpoint()
            raise ProbeError(f"{name} 任务未成功，请在控制台查看任务和退款状态") from None
        charged = task["charged_points"]
        if (task["model"] != body["model"] or task["task_id"] != row["task_id"] or
                not 0 <= charged <= task["quoted_points"] <= row["quoted_points"] or
                task.get("reconciliation_required") or task.get("reconciliation_manual_required")):
            raise ProbeError(f"{name} 任务或结算信息需要复核")
        row.update(status=task["status"], charged_points=charged, settled_quote=task["quoted_points"])
        checkpoint()
        row["files"] = download(client, name, task, args.out)
        checkpoint()
        print(name, "实扣积分", charged, "输出文件数", len(row["files"]), flush=True)


def credentials():
    """Never mix the secret of one deployment with the address of another."""
    pairs = []
    for prefix in ("HISPEED", "HIDATA"):
        key, base = os.getenv(prefix + "_API_KEY"), os.getenv(prefix + "_BASE_URL")
        if key is None and base is None:
            continue
        if not key or not base:
            raise ProbeError(f"请成对设置 {prefix}_API_KEY 和 {prefix}_BASE_URL，或同时移除这两个变量")
        pairs.append((key, base))
    if not pairs:
        raise ProbeError("请成对设置 HISPEED_API_KEY 和 HISPEED_BASE_URL，或 HIDATA_API_KEY 和 HIDATA_BASE_URL")
    if len(pairs) > 1 and pairs[0] != pairs[1]:
        raise ProbeError("HISPEED 和 HIDATA 两组连接配置不一致，请只保留希望使用的一组")
    return pairs[0]


def main(argv=None):
    args = arguments(argv)
    try:
        key, base = credentials()
    except ProbeError as exc:
        print(exc, file=sys.stderr)
        return 2
    try:
        args.out.mkdir(parents=True, exist_ok=True, mode=0o700)
        with (args.out / ".lock").open("a") as lock, Client(key, base, timeout=120) as client:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run(client, args, base, key)
        return 0
    except ProbeError as exc:
        print(exc, file=sys.stderr)
    except ApiError as exc:
        print(f"HiSpeed HTTP {exc.status_code}，请检查模型、请求参数、Key 权限及余额", file=sys.stderr)
    except WaitTimeout:
        print("等待超时。使用原目录和原命令继续查询，勿新建目录重新提交。", file=sys.stderr)
    except BlockingIOError:
        print("该输出目录正在使用", file=sys.stderr)
    except Exception as exc:
        # SDK errors can include server text. Never echo a raw response or headers.
        print(f"检查失败（{type(exc).__name__}），请核对配置或用原命令续跑。", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
