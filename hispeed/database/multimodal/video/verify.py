"""Exercise in a disposable database, with synthetic media and no remote transports."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

from database.multimodal import stages


def _offline(event, _args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
        raise RuntimeError("Live networking forbidden during offline video test")


def _clip(tmp, env):
    # Generate a moving test pattern. -count_frames and full decode validate real bytes.
    media = tmp / "pattern.mp4"
    ffmpeg = shutil.which("ffmpeg")
    probe = shutil.which("ffprobe")
    if not ffmpeg or not probe:
        raise RuntimeError("Requires ffmpeg with libx264, and ffprobe")

    def run(*cmd):
        return subprocess.run(cmd, check=True, capture_output=True, timeout=30, env=env).stdout

    run(
        ffmpeg,
        "-nostdin",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=854x480:rate=24",
        "-t",
        "4",
        "-an",
        "-c:v",
        "libx264",
        "-threads",
        "2",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        media,
    )
    run(ffmpeg, "-nostdin", "-v", "error", "-xerror", "-i", media, "-f", "null", "-")
    (stream,) = json.loads(
        run(
            probe,
            "-v",
            "error",
            "-count_frames",
            "-show_entries",
            "stream=codec_name,codec_type,width,height,nb_read_frames,duration",
            "-of",
            "json",
            media,
        )
    )["streams"]
    assert (stream["codec_type"], stream["codec_name"]) == ("video", "h264")
    duration = Decimal(stream["duration"]) * 1000
    fields = dict(
        width_px=stream["width"],
        height_px=stream["height"],
        duration_ms=int(duration),
        frame_count=int(stream["nb_read_frames"]),
    )
    assert duration == 4000 and fields == dict(width_px=854, height_px=480, duration_ms=4000, frame_count=96)
    return media, fields


def run(tmp, bindir):
    env = dict(PATH=f"{bindir}:/usr/bin:/bin", HOME=str(tmp), LC_ALL="C", PGPASSFILE="/dev/null")
    movie, fields = _clip(tmp, env)
    stages.DB = "hsmm_canary"
    args = ["-h", tmp, "-U", stages.OWNER, "-p", stages.PORT]
    data = tmp / "db"

    def command(tool, *argv):
        out = subprocess.run([bindir / tool, *argv], capture_output=True, text=True, env=env, timeout=60)
        if out.returncode:
            raise RuntimeError(f"{tool}: {out.stderr}")
        return out.stdout.strip()

    def psql(*argv):
        command(
            "psql",
            "-XqAt",
            *args,
            "-d",
            stages.DB,
            "-v",
            "ON_ERROR_STOP=1",
            "-v",
            f"target_db={stages.DB}",
            *argv,
        )

    print(command("postgres", "--version"))
    command(
        "initdb",
        "-D",
        data,
        "-U",
        stages.OWNER,
        "--no-locale",
        "-E",
        "UTF8",
        "--auth-local=trust",
        "--auth-host=reject",
    )
    try:
        command(
            "pg_ctl",
            "-D",
            data,
            "-w",
            "-l",
            tmp / "server.log",
            "-o",
            f"-h '' -k {tmp} -p {stages.PORT} -c unix_socket_permissions=0700",
            "start",
        )
        command("createdb", *args, stages.DB)
        stages.configure(str(tmp))
        from cryptography.fernet import Fernet
        from django.db import connections

        os.environ.update(
            HIDATA_WEBHOOK_MASTER_KEY=Fernet.generate_key().decode(),
            HISPEED_PUBLIC_ORIGIN="https://origin.invalid",
        )
        stages.create_schema(str(tmp), True)
        for script in (
            "05_preflight",
            "10_catalog",
            "20_metering",
            "21_facts",
            "22_admission",
            "finance/30_wallet",
            "31_settlement",
            "40_async",
            "canary/access/install",
        ):
            psql("-f", stages.HERE / (script + ".sql"))
        for role in ("api", "maintenance", "webhook", "pilot"):
            psql("-c", f"ALTER ROLE hs_login_{role} LOGIN")
        psql("-f", stages.HERE / "canary/access/verify.sql")
        from .scenario import exercise

        exercise(movie, fields)
    finally:
        if "connections" in locals():
            connections.close_all()
        if (data / "postmaster.pid").exists():
            command("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bindir", type=Path, required=True)
    sys.addaudithook(_offline)
    with tempfile.TemporaryDirectory(prefix="hs-mm-video-", dir="/tmp") as root:
        run(Path(root), parser.parse_args().bindir.resolve(strict=True))
