from datetime import datetime, timezone
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, HttpUrl


def _as_utc(value: datetime) -> datetime:
    """Timestamps are stored in UTC, but SQLite drops the offset; put it back.

    Without an offset in the JSON, browsers would read the value as local time.
    """
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


UtcDatetime = Annotated[datetime, AfterValidator(_as_utc)]


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class VersionSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    label: str
    title: str
    openapi: str
    operation_count: int
    created_at: UtcDatetime


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    created_at: UtcDatetime
    versions: list[VersionSummary] = []


class VersionCreate(BaseModel):
    label: str = Field(min_length=1, max_length=100, description="e.g. v1, 2.0.0, main")
    content: str = Field(min_length=1, description="OpenAPI 3.x document as JSON or YAML text")


class OperationOut(BaseModel):
    key: str
    operation_id: str
    summary: str
    tags: list[str]
    deprecated: bool


class VersionDetail(VersionSummary):
    project_id: int
    servers: list[str]
    operations: list[OperationOut]


class DocsOut(BaseModel):
    format: Literal["markdown"] = "markdown"
    content: str


class RunCreate(BaseModel):
    base_url: HttpUrl
    categories: list[Literal["positive", "negative", "edge"]] | None = None


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    spec_version_id: int
    base_url: str
    categories: list[str] | None = None
    status: Literal["queued", "running", "succeeded", "failed"]
    attempts: int
    error: str | None = None
    total: int
    passed: int
    created_at: UtcDatetime
    started_at: UtcDatetime | None = None
    finished_at: UtcDatetime | None = None
    results: list[dict[str, Any]]


class DiffRequest(BaseModel):
    old: str = Field(min_length=1)
    new: str = Field(min_length=1)


class LintRequest(BaseModel):
    content: str = Field(min_length=1, description="OpenAPI 3.x document as JSON or YAML text")


class ScanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    spec_version_id: int
    files_scanned: int
    in_sync: bool
    created_at: UtcDatetime
    report: dict[str, Any]


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    k: int = Field(default=4, ge=1, le=20, description="How many chunks to retrieve")
    use_llm: bool = True
    # Default chosen from the retrieval evaluation (backend/evaluation): vector search had the
    # best recall and MRR overall, and plain RRF hybrid did not beat it.
    retrieval: Literal["bm25", "vector", "hybrid"] = Field(
        default="vector", description="Keyword (BM25), semantic (embeddings) or both fused with RRF")


class AskSource(BaseModel):
    id: str
    title: str
    source: Literal["operation", "code"]
    score: float


class AskOut(BaseModel):
    answer: str
    mode: Literal["llm", "extractive", "none"]
    retrieval: Literal["bm25", "vector", "hybrid"] = Field(description="Retrieval mode actually used")
    note: str | None = Field(default=None, description="Why the requested mode was not used, if it wasn't")
    sources: list[AskSource]
