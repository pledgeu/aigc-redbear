from collections.abc import Callable
from typing import Any


def readiness_report(registry: Any, required_models: str, get_env: Callable) -> dict:
    """Local configuration readiness only: never create a paid provider request."""
    missing: list[str] = []
    references = list(dict.fromkeys(item.strip() for item in required_models.split(",") if item.strip()))
    for reference in references:
        # Explicit modality avoids ambiguous model names across capabilities.
        parts = reference.split(":", 1)
        if len(parts) != 2:
            missing.append(reference)
            continue
        modality, model = parts
        try:
            resolved = registry.resolve(modality, model)
            configured = get_env(resolved.model_env)
            if not isinstance(configured, str) or not configured.strip():
                missing.append(reference)
        except Exception:
            missing.append(reference)
    return {
        "status": "ready" if not missing else "not_ready",
        "scope": "local_model_configuration",
        "provider_connectivity_checked": False,
        "required_model_count": len(references),
        "unavailable_models": missing,
    }
