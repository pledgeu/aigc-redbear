"""Prove concurrent generation slots without using any service credentials.

Run from the standalone root, or mount this file read-only into the application
image and run its venv Python with --root /app --expect 20 and --network none.
Use --expect 2 for a baseline image without a configurable slot count.

The real launcher's Celery worker arguments drive the pool. A temporary file
broker and a probe-only app replace the business queue and task registry.
This checks simultaneous execution, not model throughput or database capacity.
"""
import argparse
import inspect
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time


def run_pool(count, command):
    # Started with a clean environment in an empty, private temporary directory.
    if sys.platform == "darwin":
        # Match the Linux prefork pool inside this single-threaded probe only.
        import billiard
        billiard.set_start_method("fork", force=True)
    from celery import Celery

    folder = Path.cwd()
    queue = command[command.index("-Q") + 1]
    if queue != folder.name or not queue.startswith("hs-slots-") or "CELERY_BROKER_URL" in os.environ:
        raise RuntimeError("Use the isolated probe launcher")
    # Kombu consumes files by moving them out of the queue into TMPDIR.
    inbox = folder / "inbox"
    inbox.mkdir()
    app = Celery("slot_probe", broker="filesystem://")
    app.conf.update(
        broker_transport_options={
            "data_folder_in": str(inbox), "data_folder_out": str(inbox),
            "control_folder": str(folder / "control"), "polling_interval": 0.1,
        },
        task_default_queue=queue, task_ignore_result=True, task_acks_late=True,
        worker_prefetch_multiplier=1, worker_enable_remote_control=False,
    )

    @app.task(name="slot_probe.barrier")
    def barrier(number):
        marker = f"{number}-{os.getpid()}"
        (folder / f"ready-{marker}").touch(exist_ok=False)
        until = time.monotonic() + 30
        while not (folder / "release").exists():
            if time.monotonic() >= until:
                raise TimeoutError("Slot barrier timed out")
            time.sleep(0.02)
        (folder / f"done-{marker}").touch(exist_ok=False)

    for i in range(count):
        barrier.delay(i)
    app.worker_main(command + ["--without-gossip", "--without-mingle", "--without-heartbeat"])


def wait_for(worker, folder, prefix, count, deadline):
    while time.monotonic() < deadline:
        if worker.poll() is not None:
            raise RuntimeError(f"Probe worker exited early with code {worker.returncode}")
        markers = {p.name.removeprefix(prefix) for p in folder.glob(prefix + "*")}
        if len(markers) == count:
            return markers
        time.sleep(0.04)
    raise TimeoutError(f"Expected {count} {prefix} markers; found {len(markers)}")


def verify(root, count):
    sys.path.insert(0, str(root.resolve()))
    from scripts.hispeed import command_service

    kwargs = {"concurrency": count} if "concurrency" in inspect.signature(command_service).parameters else {}
    argv = command_service("worker", docker=True, **kwargs)
    command = argv[argv.index("worker"):]
    target = command.index("-Q") + 1
    if command[target] != "generation" or f"--concurrency={count}" not in command:
        raise RuntimeError("Launcher queue or concurrency did not match the expected worker")
    with tempfile.TemporaryDirectory(prefix="hs-slots-") as tmp:
        folder = Path(tmp)
        command[target] = folder.name
        start = time.monotonic()
        worker = subprocess.Popen(
            [argv[0], str(Path(__file__).resolve()), "_pool", str(count), *command],
            cwd=folder, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            env={"PATH": os.defpath, "HOME": tmp, "TMPDIR": tmp, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        try:
            markers = wait_for(worker, folder, "ready-", count, start + 25)
            pairs = [tuple(map(int, marker.split("-"))) for marker in markers]
            if {i for i, _ in pairs} != set(range(count)) or len({pid for _, pid in pairs}) != count:
                raise RuntimeError("The probe did not occupy distinct processes")
            (folder / "release").touch()
            if wait_for(worker, folder, "done-", count, time.monotonic() + 10) != markers:
                raise RuntimeError("Not all processes completed the barrier")
        finally:
            (folder / "release").touch()
            worker.terminate()
            try:
                worker.wait(timeout=15)
            except subprocess.TimeoutExpired:
                os.killpg(worker.pid, signal.SIGKILL)
                worker.wait()
                raise
        if worker.returncode:
            raise RuntimeError(f"Probe shutdown failed with code {worker.returncode}")
        print(json.dumps({"broker": "filesystem", "expected": count, "simultaneous_pids": len(markers),
                          "completed": len(markers), "seconds": round(time.monotonic() - start, 2)}))


if __name__ == "__main__":
    if sys.argv[1:2] == ["_pool"]:
        run_pool(int(sys.argv[2]), sys.argv[3:])
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--root", type=Path, default=Path.cwd())
        parser.add_argument("--expect", type=int, default=20)
        args = parser.parse_args()
        if args.expect < 1:
            parser.error("--expect must be positive")
        verify(args.root, args.expect)
