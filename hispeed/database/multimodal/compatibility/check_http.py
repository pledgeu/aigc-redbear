"""Run with .dev/venv/bin/python from the repository root. No changes to working sources."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def main():
    base = Path("hispeed").resolve()
    check = base / "database/multimodal/compatibility"
    if check != Path(__file__).resolve().parent:
        raise SystemExit("run from the repository root")
    sys.path.insert(0, str(base))
    from scripts.test import env
    with tempfile.TemporaryDirectory(prefix="hsmm-http-") as tmp:
        isolated = Path(tmp)
        for relative in ("conftest.py", "pytest.ini"):
            shutil.copyfile(base / relative, isolated / relative)
        shutil.copytree(base / "applications", isolated / "applications",
                        ignore=shutil.ignore_patterns("*.env", ".env*", "__pycache__", "*.log"))
        tests = isolated / "applications/hidata_backend/hidata_common_backend/tests"
        shutil.copyfile(check / "candidate_http.py", tests / "candidate_http.py")
        subprocess.run(["git", "apply", "--no-index", check / "media-only.patch"], cwd=isolated, check=True)
        clean = {k: v for k, v in env.items() if not k.startswith(("PG", "GIT_"))}
        clean.update(PYTHONPATH=tmp, PYTHONDONTWRITEBYTECODE="1", PYTHON_DOTENV_DISABLED="1",
                     HISPEED_MEDIA_PILOT_UIDS="all")
        cases = [
            "candidate_http.py", "test_open_platform_api.py", "test_open_compat.py",
            "test_hispeed_submission_prepare.py",
            "test_open_chat.py::test_chat_authentication_and_parameter_errors_create_no_task",
            "test_hispeed_bug_regressions.py::test_h04_native_public_file_contract_and_real_submission",
            "test_hispeed_bug_regressions.py::test_h04_text_model_without_implemented_image_forwarding_does_not_advertise_it",
            "test_hispeed_media_scope.py::test_previously_accepted_text_task_can_replay_without_creating_a_new_job",
            "test_hispeed_bug_regressions.py::test_h05_compat_historical_results_keep_text_and_structured_content_and_charge",
            "test_hispeed_bug_regressions.py::test_h07_cold_catalog_query_count_is_bounded_for_162_models_and_acl_is_live",
            *[f"test_hispeed_supplier_runtime.py::test_customer_runtime_original_price_and_owned_download[{family}]"
              for family in ("image", "audio", "video", "embedding", "rerank")],
        ]
        return subprocess.call([".dev/venv/bin/pytest", "-c", str(isolated / "pytest.ini"), "-p", "no:cacheprovider",
            "-o", "pythonpath=" + tmp, "--confcutdir=" + tmp, "--tb=short", "-q", *[str(tests / case) for case in cases]],
            env=clean)


if __name__ == "__main__":
    raise SystemExit(main())
