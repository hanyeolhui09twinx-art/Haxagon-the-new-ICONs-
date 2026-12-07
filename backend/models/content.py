"""Content workflow records: a policy-checked artifact, and the funnel it feeds.

Two tables, deliberately separate from the ``tasks`` aggregate:

``content_artifacts``
    One generated short-form content package (0.5 s hook, 3 s retention beat,
    body, sources, AI disclosure, per-channel metadata, template CTA) together
    with the verdict of the policy checker that ran over it and the sha256
    digest of exactly the bytes that were checked. Publishing reads the row —
    never a request body — so the gate authorizes the artifact that was checked,
    not a description of it.

``funnel_metrics``
    Append-only stage events (``stage_view`` → ``hook_view`` → ``retention_3s``
    → ``cta_click`` → ``template_lead``). Writes happen only through
    :mod:`backend.services.content_service`; there is no update path because a
    funnel event that happened cannot un-happen.

Neither table stores a price decision or a payment: the 19,000원 template CTA is
configuration (``backend/config.py``), displayed and counted, never charged.
"""

from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Enum as SAEnum, Float, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..database import Base
from .task import _utcnow, new_id

#: Lifecycle of one artifact.
#:
#: ``draft``             generated, policy not run yet (transient)
#: ``checked``           policy passed, ready for a publish request
#: ``policy_failed``     at least one check failed; publish is refused
#: ``awaiting_approval`` a human approval row exists for this exact request
#: ``publish_ready``     a person approved, and the package is built
#: ``rejected``          a person refused the publish request
CONTENT_STATUSES = (
    "draft",
    "checked",
    "policy_failed",
    "awaiting_approval",
    "publish_ready",
    "rejected",
)


class FunnelStage(str, enum.Enum):
    """The five measurable steps from a view to a template lead."""

    STAGE_VIEW = "stage_view"
    HOOK_VIEW = "hook_view"
    RETENTION_3S = "retention_3s"
    CTA_CLICK = "cta_click"
    TEMPLATE_LEAD = "template_lead"


#: The five stage values, for schema validation and the UI's fixed order.
FUNNEL_STAGES: tuple[str, ...] = (
    "stage_view",
    "hook_view",
    "retention_3s",
    "cta_click",
    "template_lead",
)

#: Display order. The summary always returns all five, zero-filled, in this
#: order, so a chart never silently loses a stage that has no events yet.
FUNNEL_STAGE_ORDER: tuple[FunnelStage, ...] = (
    FunnelStage.STAGE_VIEW,
    FunnelStage.HOOK_VIEW,
    FunnelStage.RETENTION_3S,
    FunnelStage.CTA_CLICK,
    FunnelStage.TEMPLATE_LEAD,
)

FUNNEL_STAGE_LABELS: dict[str, str] = {
    FunnelStage.STAGE_VIEW.value: "노출",
    FunnelStage.HOOK_VIEW.value: "0.5초 훅 시청",
    FunnelStage.RETENTION_3S.value: "3초 리텐션",
    FunnelStage.CTA_CLICK.value: "CTA 클릭",
    FunnelStage.TEMPLATE_LEAD.value: "템플릿 리드",
}


class ContentArtifact(Base):
    """One generated, policy-checked content package."""

    __tablename__ = "content_artifacts"

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("cnt_"))

    topic: Mapped[str] = mapped_column(String(240), nullable=False)
    audience: Mapped[str] = mapped_column(String(160), default="", nullable=False)
    platform: Mapped[str] = mapped_column(String(24), default="instagram", nullable=False)
    goal: Mapped[str] = mapped_column(String(240), default="", nullable=False)
    tone: Mapped[str] = mapped_column(String(40), default="정보형", nullable=False)

    # The required fields. Stored as columns so they can be read (and audited)
    # without parsing the JSON blob, and repeated inside ``artifact`` so the
    # digest covers exactly what a reviewer saw.
    hook_0_5s: Mapped[str] = mapped_column(Text, default="", nullable=False)
    retention_3s: Mapped[str] = mapped_column(Text, default="", nullable=False)
    body: Mapped[str] = mapped_column(Text, default="", nullable=False)
    cta: Mapped[str] = mapped_column(Text, default="", nullable=False)
    cta_url: Mapped[str] = mapped_column(String(500), default="", nullable=False)
    ai_disclosure: Mapped[str] = mapped_column(Text, default="", nullable=False)

    sources: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    sources_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    channels: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    hashtags: Mapped[list] = mapped_column(JSON, default=list, nullable=False)

    artifact: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    artifact_digest: Mapped[str] = mapped_column(String(64), default="", nullable=False)

    policy_passed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    policy_verdict: Mapped[str] = mapped_column(String(16), default="", nullable=False)
    policy_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    policy_checks: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    policy_notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    policy_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    status: Mapped[str] = mapped_column(String(24), default="draft", nullable=False)
    approval_id: Mapped[str | None] = mapped_column(String(48), nullable=True)
    approved_by: Mapped[str | None] = mapped_column(String(80), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    publish_package: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    engine: Mapped[str] = mapped_column(String(24), default="local", nullable=False)
    model: Mapped[str | None] = mapped_column(String(120), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=_utcnow, onupdate=_utcnow, nullable=False
    )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<ContentArtifact {self.id} {self.status} policy={self.policy_verdict}>"


class FunnelMetric(Base):
    """One observed funnel step. Insert-only."""

    __tablename__ = "funnel_metrics"
    __table_args__ = (
        # The summary groups by stage over a time window; this is the only query
        # shape it has, so one composite index covers it.
        Index("ix_funnel_metrics_stage_created", "stage", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: new_id("fne_"))
    content_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    stage: Mapped[FunnelStage] = mapped_column(
        SAEnum(
            FunnelStage,
            native_enum=False,
            length=32,
            values_callable=lambda e: [m.value for m in e],
        ),
        nullable=False,
    )
    channel: Mapped[str | None] = mapped_column(String(32), nullable=True)
    session_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    meta: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_utcnow, nullable=False)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"<FunnelMetric {self.id} {self.stage.value}>"
