from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class HomeTemplateSource:
    """A server-controlled Canvas source exposed as a Home template."""

    key: str
    owner_account: str
    source_project_key: str
    expected_title: str
    category: str = "视频创作"


def get_home_template_source(template_key: str) -> HomeTemplateSource | None:
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import (
        SystemConfig,
    )

    key = str(template_key or "").strip()
    if not key or len(key) > 64:
        return None
    row = SystemConfig.objects.filter(
        config_key="showcase.home_template." + key, status=1
    ).first()
    if row is None:
        return None
    value = row.config_value
    if not isinstance(value, dict) or not all(
        isinstance(value.get(field), str) and value[field].strip()
        for field in ("owner_account", "source_project_key")
    ):
        return None
    return HomeTemplateSource(
        key=key,
        owner_account=value["owner_account"].strip(),
        source_project_key=value["source_project_key"].strip(),
        expected_title=str(value.get("expected_title") or ""),
    )
