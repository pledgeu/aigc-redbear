"""Internal waits must outlast providers which return finished images inline."""

SYNC_IMAGE_READ_TIMEOUT = 1900
JOB_SUBMIT_READ_TIMEOUT = 75


def job_poll_read_timeout(model: str | None) -> int:
    provider, separator, code = (model or "").strip().lower().partition("/")
    if not separator:
        code = provider
        provider = ("huoshanfangzhou" if code.startswith("doubao-") else code.split("-", 1)[0])
    # Xiaojuzi can transfer authenticated MP4 content in the completed poll.
    if provider == "xiaojuzi" or provider.startswith("xiaojuzi-"):
        return 180
    if provider in {"jinchuan", "rayix", "huoshanfangzhou"} and "seedance" in code:
        return 30
    return 300 if (code or provider) == "video-subtitle-erase" else 75


def job_poll_delay(job: dict) -> float:
    import math
    try:
        delay = float(job.get("poll_after_seconds") or 5)
    except (TypeError, ValueError, OverflowError):
        return 5
    return min(60, max(2, delay)) if math.isfinite(delay) else 5


def job_submit_read_timeout(model: str | None) -> int:
    qualified = (model or "").strip().lower()
    provider, separator, code = qualified.partition("/")
    if not separator:
        provider, code = "", qualified

    if code == "hispeed-seedance-2-5":
        return 150  # HiSpeed imports references before acknowledging the job.

    # FullCup's submit transport waits 120s for an accepted task ID. Keep the
    # caller alive beyond that deadline so it can checkpoint the paid job.
    if provider == "jinchuan" or (not provider and code.startswith("jinchuan-")):
        return 150

    # APIYI /jobs/submit performs reference downloads and a synchronous 600s
    # generation request. Its qualified Nano codes must not take the 75s path.
    if provider == "apiyi":
        return SYNC_IMAGE_READ_TIMEOUT
    if provider == "azure_openai" or code.startswith("azure-gpt-image-"):
        return SYNC_IMAGE_READ_TIMEOUT
    if not provider and code in {
        "gpt-image-2-text-to-image", "gpt-image-2-image-edit",
        "gpt-image-2-6-text-to-image", "gpt-image-2-6-image-edit",
        "gpt-image-2-5-text-to-image", "gpt-image-2-5-image-edit",
    }:
        return SYNC_IMAGE_READ_TIMEOUT
    if code in {
        "hy-image-3-0", "hy-image-3-5-preview",
        "doubao-seedream-5-5",
        "doubao-seedream-5-0-lite", "doubao-seedream-5-0-pro",
    }:
        return 630
    # These asynchronous adapters allow a 120 s read after up to 15 s
    # connecting. Give AIEND time to return the accepted ID, not another POST.
    if provider in {"moma", "minimax", "osprey", "keling", "tencent_tokenhub"}:
        return 150
    if (provider == "rayix" and code == "rayix-minimax-h3") or (not provider and code in {
        "moma-seedance-2-0", "minimax-h3", "osprey-minimax-h3", "rayix-minimax-h3",
        "kling-3-0", "kling-4-0", "kling-image-3-0", "hy-video-1-5", "tencent-minimax-h3-max",
    }):
        return 150
    if code == "video-subtitle-erase":
        return 600
    return JOB_SUBMIT_READ_TIMEOUT


def job_completion_timeout(model_code: str, configured_seconds: int) -> int:
    code = (model_code or "").strip().lower().rsplit("/", 1)[-1]
    if code in {"magi-2", "magi-2-special", "suno-music"} or code.startswith("token6688-"):
        return max(configured_seconds, 7200)
    # C3 publicly reports ~38-minute average latency; allow its longer queue.
    if code == "xiaojuzi-seedance-2-5-c3":
        return max(configured_seconds, 7200)
    # FullCup Seedance 2.5 is asynchronous, and its 30-second image-to-video
    # jobs can remain in the provider queue for more than the generic 45-minute
    # platform deadline. Keep polling the durable provider task instead of
    # refunding a job that the provider may still complete.
    if code in {"jinchuan-seedance-2-5", "hispeed-seedance-2-5"}:
        return max(configured_seconds, 7200)
    return configured_seconds
