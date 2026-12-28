"""The selected gateway owns the entire model catalogue. Never fall back across providers."""
import os

PROVIDER_CODE = os.environ.get("APP_MODEL_PROVIDER", "redbearhub").strip().lower()
if PROVIDER_CODE not in {"redbearhub", "hispeed"}:
    raise RuntimeError("Unsupported APP_MODEL_PROVIDER")
REDBEARHUB = PROVIDER_CODE == "redbearhub"
DISPLAY_NAME = "RedBear Hub" if REDBEARHUB else "HiSpeed"
INTERNAL_PATH = f"/internal/{PROVIDER_CODE}"
REQUEST_KEY = f"{PROVIDER_CODE}_request"
