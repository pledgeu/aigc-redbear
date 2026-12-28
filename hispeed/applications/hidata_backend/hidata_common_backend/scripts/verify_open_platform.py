"""Verify published media using a customer Key and the shipping Python SDK.

Read HIDATA_BASE_URL and HIDATA_API_KEY from the environment. A JSON manifest
contains cases with model, prompt, max_points and a durable idempotency_key.
Default operation only discovers and quotes. --execute also generates, downloads
and probes media. Reports contain timings and identifiers, never Key or prompts.
"""
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time


def load_cases(path):
    manifest = json.loads(path.read_text())
    cases = manifest.get("cases") if isinstance(manifest, dict) else None
    if not isinstance(cases, list) or not cases:
        raise ValueError("Manifest requires a nonempty cases list")
    names = set()
    for case in cases:
        if not isinstance(case, dict) or not isinstance(case.get("name"), str):
            raise ValueError("Every case requires a name")
        if not case["name"] or case["name"] in names:
            raise ValueError("Case names must be nonempty and unique")
        names.add(case["name"])
        for field in ("model", "prompt", "idempotency_key"):
            if not isinstance(case.get(field), str) or not case[field]:
                raise ValueError(f"Every case requires {field}")
        if type(case.get("max_points")) is not int or case["max_points"] < 0:
            raise ValueError("Every case requires an integer max_points budget")
        if not isinstance(case.get("parameters", {}), dict) or not isinstance(case.get("input_files", []), list):
            raise ValueError("Invalid parameters or input_files")
    keys = [case["idempotency_key"] for case in cases]
    if len(keys) != len(set(keys)):
        raise ValueError("Cases require distinct durable idempotency keys")
    return cases


def write_report(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def probe_media(path, kind):
    if kind == "image":
        from PIL import Image
        with Image.open(path) as image:
            image.verify()
        return {"format_check": "passed"}
    # Inspect only the downloaded local file, with remote protocols disabled.
    result = subprocess.run([shutil.which("ffprobe"), "-v", "error", "-protocol_whitelist", "file,pipe",
        "-show_entries", "stream=codec_type,codec_name", "-of", "json", str(path)],
        capture_output=True, timeout=60, check=True)
    streams = json.loads(result.stdout).get("streams", [])
    if not any(stream.get("codec_type") == kind for stream in streams):
        raise ValueError("Downloaded media has no expected stream")
    return {"format_check": "passed", "streams": streams}


def run_case(client, case, models, report, save, output_dir, execute, timeout):
    model = models.get(case["model"])
    if not model or model.get("modality") not in {"image", "audio", "video"}:
        raise ValueError("Configured model is absent or not a published media model")
    report.update(model=case["model"], modality=model["modality"], status="quoting")
    options = {"parameters": case.get("parameters", {}), "input_files": case.get("input_files", []),
               "max_points": case["max_points"]}
    started = time.monotonic()
    quote = client.quote(case["model"], case["prompt"], **options)
    report.update(quote_ms=round((time.monotonic() - started) * 1000, 2), quoted_points=quote["quoted_points"])
    if quote["quoted_points"] > case["max_points"]:
        raise ValueError("Quote exceeds case budget")
    report["status"] = "quoted"
    save()
    if not execute:
        return
    report["status"] = "submitting"
    save()
    started = time.monotonic()
    task = client.generate(case["model"], case["prompt"], **options, idempotency_key=case["idempotency_key"])
    report.update(task_id=task["task_id"], accepted_ms=round((time.monotonic() - started) * 1000, 2), status="accepted")
    save()
    task = client.wait(task, timeout=timeout)
    report.update(terminal_ms=round((time.monotonic() - started) * 1000, 2), charged_points=task["charged_points"], status=task["status"])
    save()
    if not task["outputs"]:
        raise ValueError("Successful task has no outputs")
    report["outputs"] = []
    for index, output in enumerate(task["outputs"]):
        if output["type"] != model["modality"]:
            raise ValueError("Unexpected output media type")
        destination = output_dir / f"{task['task_id']}-{index}.media"
        download_start = time.monotonic()
        client.download_output(output, destination)
        report["outputs"].append({"file_id": output["file_id"], "bytes": destination.stat().st_size,
            "download_ms": round((time.monotonic() - download_start) * 1000, 2), **probe_media(destination, output["type"])})
        save()
    report["status"] = "verified"
    save()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--execute", action="store_true", help="Submit billable tasks within the manifest budgets")
    parser.add_argument("--timeout", type=float, default=600)
    args = parser.parse_args()
    if not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("timeout must be finite and positive")
    if args.report.resolve() == args.manifest.resolve():
        parser.error("report must differ from manifest")
    try:
        cases = load_cases(args.manifest)
    except (OSError, ValueError):
        parser.error("Invalid manifest; check names, models, prompts, budgets and durable idempotency keys")
    if not os.environ.get("HIDATA_API_KEY") or not os.environ.get("HIDATA_BASE_URL"):
        parser.error("HIDATA_API_KEY and HIDATA_BASE_URL must be set")
    if args.execute and not shutil.which("ffprobe"):
        parser.error("ffprobe is required to verify audio and video locally")
    sdk = Path(__file__).resolve().parents[4] / "sdks/python/src"
    sys.path.insert(0, str(sdk))
    from hidata import Client

    report = {"mode": "execute" if args.execute else "quote", "cases": [], "status": "running"}
    save = lambda: write_report(args.report, report)
    output_dir = args.report.parent / (args.report.stem + "-media")
    if args.execute:
        output_dir.mkdir(parents=True, exist_ok=True)
    save()
    try:
        with Client(os.environ["HIDATA_API_KEY"], os.environ["HIDATA_BASE_URL"]) as client:
            models = {model["id"]: model for model in client.models()["items"]}
            for case in cases:
                result = {"name": case["name"]}
                report["cases"].append(result)
                try:
                    run_case(client, case, models, result, save, output_dir, args.execute, args.timeout)
                except Exception as error:
                    result.update(status="failed", error_type=type(error).__name__)
                    task = getattr(error, "task", {})
                    if task.get("task_id"):
                        result["task_id"] = task["task_id"]
                    save()
            verified = {case["modality"] for case in report["cases"] if case["status"] == "verified"}
            report["verified_modalities"] = sorted(verified)
            report["three_media_verified"] = {"image", "audio", "video"} <= verified
            report["status"] = "passed" if all(case["status"] in {"quoted", "verified"} for case in report["cases"]) else "failed"
    except Exception as error:
        report.update(status="failed", error_type=type(error).__name__)
    save()
    print(f"{report['status']}: {args.report}")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
