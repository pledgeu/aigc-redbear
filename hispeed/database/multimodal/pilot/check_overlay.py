"""Run from repository root. Apply the candidate to temporary files only."""

import argparse
import pathlib
import shutil
import subprocess
import sys
import tempfile


def check(media, canary):
    base = pathlib.Path("hispeed").resolve()
    here = base / "database/multimodal/pilot"
    if here != pathlib.Path(__file__).resolve().parent:
        raise SystemExit("Run at the application repository root")
    sys.path.insert(0, str(base))
    from scripts.test import env

    with tempfile.TemporaryDirectory(prefix="hsmm-overlay-") as tmp:
        root = pathlib.Path(tmp)
        for name in ("conftest.py", "pytest.ini", "backend.py"):
            shutil.copyfile(base / name, root / name)
        for name in ("applications", "scripts", "sdks", "lab"):
            shutil.copytree(
                base / name,
                root / name,
                ignore=shutil.ignore_patterns(
                    "*.env", ".env*", "__pycache__", "*.log", "node_modules", "*.pem", "*.key"
                ),
            )
        for sample in (base / "applications").glob("**/.env.example"):
            shutil.copyfile(sample, root / sample.relative_to(base))
        patches = [here / "legacy.patch", here / "fixture.patch"]
        if media or canary:
            patches.append(here.parent / "compatibility/media-only.patch")
        if canary:
            patches.append(here.parent / "canary/entry.patch")
        for path in patches:
            subprocess.run(["git", "apply", "--no-index", path], check=True, cwd=root)
        clean = {k: v for k, v in env.items() if not k.startswith(("PG", "GIT_"))}
        clean.update(PYTHONPATH=tmp, PYTHONDONTWRITEBYTECODE="1", PYTHON_DOTENV_DISABLED="1")
        clean.pop("HISPEED_MEDIA_PILOT_UIDS", None)
        clean.pop("HISPEED_MM_ACCOUNT", None)
        if media:
            clean["HISPEED_MEDIA_PILOT_UIDS"] = "all"
        elif canary:
            # The pre-existing client test accounts are outside this cohort.
            clean["HISPEED_MEDIA_PILOT_UIDS"] = "9223372036854775807"
            clean["HISPEED_MM_ACCOUNT"] = clean["HISPEED_MEDIA_PILOT_UIDS"]
        tests = [
            root / "applications" / name / "tests"
            for name in (
                "hidata_aiend",
                "hidata_backend/hidata_common_backend",
                "hidata_backend/hidata_manage_backend",
            )
        ]
        return subprocess.call(
            [
                ".dev/venv/bin/pytest",
                "-c",
                root / "pytest.ini",
                "-p",
                "no:cacheprovider",
                "-o",
                "pythonpath=" + tmp,
                "--confcutdir=" + tmp,
                "--tb=short",
                "-q",
                *tests,
            ],
            env=clean,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--media", action="store_true", help="Apply new media restrictions to every account")
    mode.add_argument(
        "--canary", action="store_true", help="Test the old client contract outside the trial cohort"
    )
    args = parser.parse_args()
    raise SystemExit(check(args.media, args.canary))
