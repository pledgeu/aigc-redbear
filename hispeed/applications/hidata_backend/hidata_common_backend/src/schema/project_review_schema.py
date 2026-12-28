from pydantic import BaseModel, ConfigDict, Field


class ProjectReviewReadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner_id: int = Field(gt=0)
    project_id: str | None = Field(default=None, min_length=1, max_length=100)
    offset: int = Field(default=0, ge=0, le=100_000)
    limit: int = Field(default=30, ge=1, le=100)
    search: str = Field(default="", max_length=100)
