"""Contracts for the content workflow, its policy verdict, and the funnel."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..models.content import (
    FUNNEL_STAGE_LABELS,
    FUNNEL_STAGE_ORDER,
    FUNNEL_STAGES,
    FunnelStage,
)

Platform = Literal["instagram", "youtube_shorts", "tiktok"]


class ContentSource(BaseModel):
    """One source the draft cites. Only what the user supplied, never invented.

    ``url`` must be http(s): a draft that cites ``javascript:`` or a local file
    path is not a citation, and rendering it as a link would be a hole in the
    page rather than a source.

    ``excerpt`` is the passage a claim is checked against. Without it a
    ``[출처 N]`` marker is only a promise, so a cited source that has no excerpt
    fails the grounding check — the draft is asked for the quotation instead of
    being published on the strength of a URL.
    """

    title: str = Field(min_length=2, max_length=200)
    url: str = Field(min_length=8, max_length=500)
    publisher: str = Field(default="", max_length=120)
    excerpt: str = Field(
        default="",
        max_length=2000,
        description="출처에서 그대로 옮긴 문장. 인용 [출처 N]은 이 발췌와 대조됩니다.",
    )

    @field_validator("url")
    @classmethod
    def _http_url(cls, value: str) -> str:
        parsed = urlsplit(value.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("출처 URL은 http(s) 주소여야 합니다.")
        return value.strip()

    @field_validator("title")
    @classmethod
    def _title_shape(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 2:
            raise ValueError("출처 제목을 2자 이상 적어 주세요.")
        return cleaned

    @field_validator("excerpt")
    @classmethod
    def _excerpt_shape(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if cleaned and len(cleaned) < 20:
            raise ValueError("발췌는 20자 이상이어야 대조에 쓸 수 있습니다. 비워 두려면 비워 두세요.")
        return cleaned


class ContentGenerateRequest(BaseModel):
    """What a person gives the generator: a topic, and the facts it may use."""

    topic: str = Field(min_length=2, max_length=240, examples=["AI로 콘텐츠 만들어 첫 판매까지"])
    audience: str = Field(default="", max_length=160, examples=["퇴근 후 1인 사업을 준비하는 사람"])
    platform: Platform = Field(default="instagram", examples=["instagram"])
    goal: str = Field(default="템플릿 판매 퍼널", max_length=240)
    tone: str = Field(default="정보형", max_length=40)
    key_points: list[str] = Field(default_factory=list, max_length=8)
    sources: list[ContentSource] = Field(default_factory=list, max_length=8)

    @field_validator("key_points")
    @classmethod
    def _clean_points(cls, value: list[str]) -> list[str]:
        points: list[str] = []
        for raw in value:
            cleaned = " ".join(str(raw).split())
            if not cleaned:
                continue
            if len(cleaned) > 300:
                raise ValueError("핵심 포인트는 하나당 300자 이하여야 합니다.")
            points.append(cleaned)
        return points

    @field_validator("topic")
    @classmethod
    def _topic_shape(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if len(cleaned) < 2:
            raise ValueError("주제를 2자 이상 적어 주세요.")
        return cleaned


class PolicyCheckItem(BaseModel):
    id: str
    label: str
    passed: bool
    detail: str
    weight: float


class PolicyCheckResult(BaseModel):
    """The checker's verdict. ``passed`` is what the gate reads, nothing else."""

    passed: bool
    verdict: Literal["pass", "review", "fail"]
    score: float
    checks: list[PolicyCheckItem]
    notes: str = ""
    sources_verified: bool = False
    checked_at: datetime | None = None

    @property
    def failed_ids(self) -> list[str]:
        return [item.id for item in self.checks if not item.passed]


class ContentArtifactResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    topic: str
    audience: str
    platform: str
    goal: str
    tone: str

    hook_0_5s: str
    retention_3s: str
    body: str
    cta: str
    cta_url: str
    ai_disclosure: str

    sources: list[dict[str, Any]] = Field(default_factory=list)
    sources_verified: bool
    channels: list[dict[str, Any]] = Field(default_factory=list)
    hashtags: list[str] = Field(default_factory=list)

    artifact_digest: str
    policy: PolicyCheckResult
    status: str
    approval_id: str | None = None
    approved_by: str | None = None
    approved_at: datetime | None = None
    publish_package: dict[str, Any] | None = None

    engine: str
    model: str | None = None
    created_at: datetime
    updated_at: datetime


class ContentListResponse(BaseModel):
    ok: bool = True
    total: int
    artifacts: list[ContentArtifactResponse]


class AuditRefOut(BaseModel):
    seq: int | None = None
    hash: str = ""


class ApprovalRefOut(BaseModel):
    id: str
    action: str
    resource: str
    status: str
    request_digest: str
    expires_at: datetime
    parameters_preview: str = ""
    reviewer: str | None = None


class PublishPackageResponse(BaseModel):
    """202 (approval pending) and 200 (package ready) share this body."""

    ok: bool
    status: Literal["awaiting_approval", "publish_ready"]
    message: str
    artifact: ContentArtifactResponse
    approval: ApprovalRefOut | None = None
    audit: AuditRefOut = Field(default_factory=AuditRefOut)
    package: dict[str, Any] | None = None
    reused: bool = False


class FunnelEventRequest(BaseModel):
    stage: FunnelStage
    content_id: str | None = Field(default=None, max_length=40)
    channel: str | None = Field(default=None, max_length=32)
    session_id: str | None = Field(default=None, max_length=64)
    meta: dict[str, Any] = Field(default_factory=dict)

    @field_validator("meta")
    @classmethod
    def _meta_size(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(json.dumps(value, ensure_ascii=False)) > 2_000:
            raise ValueError("meta는 2KB 이하여야 합니다.")
        return value


class FunnelEventResponse(BaseModel):
    ok: bool = True
    id: str
    stage: str
    content_id: str | None = None
    created_at: datetime


class FunnelStageCount(BaseModel):
    stage: str
    label: str
    count: int
    share_of_views: float


class FunnelSummaryResponse(BaseModel):
    ok: bool = True
    total: int
    views: int
    stage_order: list[str] = Field(default_factory=lambda: list(FUNNEL_STAGES))
    stages: list[FunnelStageCount]
    conversion: dict[str, float] = Field(default_factory=dict)
    window_days: int | None = None
    content_id: str | None = None


#: Re-exported so a router can offer the label of any stage it just wrote.
__all__ = [
    "ApprovalRefOut",
    "AuditRefOut",
    "ContentArtifactResponse",
    "ContentGenerateRequest",
    "ContentListResponse",
    "ContentSource",
    "FUNNEL_STAGE_LABELS",
    "FUNNEL_STAGE_ORDER",
    "FunnelEventRequest",
    "FunnelEventResponse",
    "FunnelStage",
    "FunnelStageCount",
    "FunnelSummaryResponse",
    "Platform",
    "PolicyCheckItem",
    "PolicyCheckResult",
    "PublishPackageResponse",
]
