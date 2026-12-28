from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID

from applications.hidata_backend.hidata_common_backend.src.schema.showcase_schema import (
    ShowcaseProjectType,
)


def _snapshot_json_default(value: Any) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, UUID):
        return str(value)
    raise TypeError(f"快照包含不可序列化的数据类型：{type(value).__name__}")


def detach_snapshot_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a JSON-only deep copy detached from a live source project.

    Adapters must normalize dates, decimals and other domain objects before
    calling this function. Rejecting non-standard JSON prevents a snapshot
    digest from changing across Python or PostgreSQL representations.
    """

    serialized = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
        default=_snapshot_json_default,
    )
    detached = json.loads(serialized)
    if not isinstance(detached, dict):
        raise TypeError("作品项目快照必须是JSON对象")
    return detached


def snapshot_sha256(payload: dict[str, Any]) -> str:
    """Build the stable digest persisted with an immutable snapshot."""

    serialized = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
        default=_snapshot_json_default,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ShowcaseOwnedProject:
    """A project summary returned only after an ownership-scoped lookup."""

    project_type: ShowcaseProjectType
    source_project_key: str
    title: str
    updated_at: datetime | None = None
    preview_url: str | None = None
    preview_media_type: str | None = None


@dataclass(frozen=True, slots=True)
class ShowcaseOwnedProjectPage:
    items: tuple[ShowcaseOwnedProject, ...]
    total: int


@dataclass(frozen=True, slots=True)
class ShowcaseSnapshotResourceSpec:
    """A source resource that must be copied into snapshot-owned storage."""

    logical_key: str
    resource_role: str
    source_file_id: int | None = None
    source_url: str | None = None
    media_type: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class ShowcaseCapturedSnapshot:
    """A server-captured project graph before resources are materialized."""

    project_type: ShowcaseProjectType
    source_project_key: str
    title: str
    source_updated_at: datetime | None
    schema_version: int
    payload: dict[str, Any]
    resources: tuple[ShowcaseSnapshotResourceSpec, ...] = ()
    cover_logical_key: str | None = None


@dataclass(frozen=True, slots=True)
class ShowcaseCloneResult:
    """A newly created project owned exclusively by the remixing user."""

    project_type: ShowcaseProjectType
    target_project_key: str
    target_path: str


class ShowcaseProjectAdapter(Protocol):
    """Project snapshot boundary for Canvas."""

    project_type: ShowcaseProjectType

    def list_owned_projects(
        self,
        user_id: int,
        offset: int,
        limit: int,
    ) -> ShowcaseOwnedProjectPage:
        """List only source projects owned by ``user_id``."""

    def capture_owned_project(
        self,
        user_id: int,
        source_project_key: str,
    ) -> ShowcaseCapturedSnapshot:
        """Load an owned project and capture a detached point-in-time graph."""

    def clone_snapshot(
        self,
        target_user_id: int,
        snapshot_payload: dict[str, Any],
        resource_file_ids: dict[str, int],
        title: str | None,
    ) -> ShowcaseCloneResult:
        """Create a new project and resources owned by ``target_user_id``."""
