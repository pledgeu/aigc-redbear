"""Normalize legacy display prefixes while preserving provider and task IDs."""

import re


def model_display_name(value: str) -> str:
    name = (value or "").strip()
    if name.startswith("HiSpeed"):
        return name
    return re.sub(r"^(?:Hi(?=\s|[A-Z0-9\u4e00-\u9fff])\s*)+", "", name)
