from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, get_args
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    PositiveInt,
)


class StrictRequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


ShowcaseProjectType = Literal["canvas"]
SHOWCASE_PROJECT_TYPES = get_args(ShowcaseProjectType)
ShowcaseProjectStatus = Literal[
    "pending",
    "published",
    "rejected",
    "offline",
]
ShowcaseRemixStatus = Literal[
    "pending",
    "processing",
    "succeeded",
    "failed",
]
ShowcaseModerationAction = Literal[
    "approve",
    "reject",
    "offline",
    "feature",
    "unfeature",
]


class ShowcasePublishRequest(StrictRequestModel):
    """Publish one project owned by the authenticated user.

    Snapshot data and owner ids are deliberately absent. The server must load
    the source project through its type adapter and capture the snapshot.
    """

    project_type: ShowcaseProjectType
    source_project_key: str = Field(max_length=128)
    description: str | None = Field(default=None, max_length=5000)
    category: str | None = Field(default=None, max_length=50)
    tags: list[str] = Field(default_factory=list, max_length=20)
    idempotency_key: str = Field(
        min_length=8,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$",
    )

    @field_validator("source_project_key")
    @classmethod
    def normalize_source_project_key(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("源项目ID不能为空")
        return normalized

    @field_validator("description", "category")
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, value: list[str]) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        for item in value:
            normalized = item.strip()
            if not normalized:
                continue
            if len(normalized) > 50:
                raise ValueError("单个标签不能超过50个字符")
            folded = normalized.casefold()
            if folded in seen:
                continue
            seen.add(folded)
            result.append(normalized)
        return result


class CanvasShareRequest(ShowcasePublishRequest):
    project_type: Literal["canvas"] = "canvas"
    node_id: str | None = Field(default=None, min_length=1, max_length=128)


class ShowcaseRemixRequest(StrictRequestModel):
    """Clone the published snapshot into the authenticated user's workspace."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    idempotency_key: str = Field(
        min_length=8,
        max_length=128,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$",
    )


class ShowcaseModerationRequest(StrictRequestModel):
    action: ShowcaseModerationAction
    snapshot_version: int | None = Field(default=None, ge=1)
    submission_key: str | None = Field(default=None, max_length=128)
    destination: Literal["square", "library", "users"] | None = None
    recipient_user_ids: list[PositiveInt] | None = Field(default=None, max_length=100)
    library_name: str | None = Field(default=None, min_length=1, max_length=50)
    review_note: str | None = Field(default=None, max_length=2000)
    sort_weight: int | None = Field(default=None, ge=-100_000, le=100_000)

    @field_validator("review_note")
    @classmethod
    def normalize_review_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class ShowcaseProjectSelectionItem(BaseModel):
    """A project owned by the caller and eligible for publication."""

    model_config = ConfigDict(extra="forbid")

    project_type: ShowcaseProjectType
    source_project_key: str
    title: str
    preview_url: str | None = None
    preview_media_type: str | None = None
    updated_at: datetime | None = None
    showcase_public_id: UUID | None = None
    showcase_status: ShowcaseProjectStatus | None = None


class ShowcaseProjectSelectionPage(BaseModel):
    items: list[ShowcaseProjectSelectionItem]
    total: int
    offset: int
    limit: int


class ShowcaseAuthorResponse(BaseModel):
    id: int
    username: str | None = None
    avatar_url: str | None = None


class ShowcaseProjectListItemResponse(BaseModel):
    public_id: UUID
    project_type: ShowcaseProjectType
    title: str
    description: str | None = None
    category: str | None = None
    tags: list[str] = Field(default_factory=list)
    cover_url: str | None = None
    cover_media_type: str | None = None
    status: ShowcaseProjectStatus
    is_featured: bool
    view_count: int
    like_count: int
    favorite_count: int
    remix_count: int
    published_at: datetime | None = None
    author: ShowcaseAuthorResponse
    share_scope: str | None = None
    destination: str = "square"
    library_name: str | None = None


class ShowcaseProjectPageResponse(BaseModel):
    items: list[ShowcaseProjectListItemResponse]
    total: int
    offset: int
    limit: int


class ShowcaseAdminProjectResponse(ShowcaseProjectListItemResponse):
    recipient_user_ids: list[int] = Field(default_factory=list)
    submission_key: str | None = None
    snapshot_version: int | None = None
    review_note: str | None = None
    reviewed_by: int | None = None
    reviewed_at: datetime | None = None
    sort_weight: int
    quality_score: float | None = None
    publication_stage: str | None = None


class ShowcaseAdminProjectPageResponse(BaseModel):
    items: list[ShowcaseAdminProjectResponse]
    total: int
    offset: int
    limit: int


class ShowcaseRecoveryResponse(BaseModel):
    recovered_remixes: int


class ShowcaseProjectDetailResponse(ShowcaseProjectListItemResponse):
    snapshot_version: int
    snapshot_schema_version: int
    created_at: datetime
    updated_at: datetime


class ShowcaseResourceResponse(BaseModel):
    logical_key: str
    resource_role: str
    media_type: str | None = None
    mime_type: str | None = None
    access_url: str


class ShowcaseReplayResponse(BaseModel):
    """Read-only published data; no source project key or mutation token."""

    public_id: UUID
    project_type: ShowcaseProjectType
    snapshot_version: int
    snapshot_schema_version: int
    snapshot_payload: dict[str, Any]
    resources: list[ShowcaseResourceResponse]
    published_at: datetime | None = None
    readonly: Literal[True] = True


class ShowcaseRemixResponse(BaseModel):
    request_id: UUID
    status: ShowcaseRemixStatus
    project_type: ShowcaseProjectType
    target_project_key: str | None = None
    target_path: str | None = None
