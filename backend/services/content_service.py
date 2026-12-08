"""Content generation, the policy checker, publishing, and the funnel.

The rules this module keeps, in the same spirit as the rest of HAXAGON:

* **The generator never invents a source.** Sources come from the request and
  nowhere else. With no sources the draft is still returned — with an empty
  body and ``sources_verified: false`` — because silently filling the gap would
  be exactly the hallucination the checker exists to catch.
* **The checker is the gate.** ``policy_passed`` is true only when *every*
  check passed. There is no score threshold that lets a PII leak or a missing
  0.5 s hook through.
* **A citation is compared, not counted.** ``[출처 N]`` is accepted only when the
  sentence it marks is supported by that source's ``excerpt`` — numbers present
  after normalisation, enough vocabulary shared, quotations verbatim. A source
  without an excerpt cannot back a citation, and the verdict says so.
* **Publishing authorizes the artifact, not a description of it.** The gate
  receives ``content_id`` + ``content_digest`` + a title + channel names (well
  under the 16 KiB parameter cap). The body is read from the row, re-digested,
  and re-checked, so a row edited after approval fails instead of publishing.
* **Nothing here publishes to a social network.** The package is a file a person
  reviews; the gate holds no tool credentials, and the response says so.
"""

from __future__ import annotations

import hashlib
import re
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import settings
from ..models.audit import CustosApproval
from ..models.content import (
    FUNNEL_STAGE_LABELS,
    FUNNEL_STAGE_ORDER,
    ContentArtifact,
    FunnelMetric,
    FunnelStage,
)
from ..models.task import _utcnow
from ..schemas.content import (
    ApprovalRefOut,
    ContentArtifactResponse,
    ContentGenerateRequest,
    ContentSource,
    FunnelEventRequest,
    PolicyCheckResult,
)
from ..security.custos_gate import (
    MAX_PARAMETERS_BYTES,
    CustosActionRequest,
    CustosApprovalConflict,
    CustosApprovalNotFound,
    CustosBlocked,
    CustosDecision,
    CustosEvidence,
    CustosEvidenceRejected,
    CustosEvidenceRequired,
    CustosGate,
    CustosGateError,
    CustosGrant,
    CustosGrantConsumed,
    CustosGrantExpired,
    CustosGrantInvalid,
    canonical_json,
)
from ..security.redaction import scan as scan_pii
from . import content_policy
from .content_policy import STRUCTURE_RE
from .llm_provider import llm_provider

#: Bumped when a check changes meaning, so an old verdict is visibly old.
#: v2 adds ``citations_grounded``: a ``[출처 N]`` marker now has to be supported by
#: the excerpt it names, not merely point inside the list.
POLICY_VERSION = "content-policy/2"
ARTIFACT_SCHEMA = "haxagon.content.artifact.v1"
PACKAGE_SCHEMA = "haxagon.publish.package.v1"

#: Platform limits the checker enforces. Values are the documented caption,
#: title, description and hashtag ceilings of each short-form surface.
CHANNEL_LIMITS: dict[str, dict[str, int]] = {
    "instagram": {"caption": 2200, "hashtags": 30},
    "youtube_shorts": {"title": 100, "description": 5000, "hashtags": 15},
    "tiktok": {"caption": 2200, "hashtags": 30},
}
CHANNEL_ORDER: tuple[str, ...] = ("instagram", "youtube_shorts", "tiktok")
CHANNEL_LABELS = {
    "instagram": "인스타그램 릴스",
    "youtube_shorts": "유튜브 쇼츠",
    "tiktok": "틱톡",
}

MIN_HOOK_CHARS = 4
MAX_HOOK_CHARS = 80
MIN_BODY_CHARS = 40

#: Copy that Korean advertising review treats as an unsubstantiated claim.
#: Matching is intent-level: the checker names the phrase it found and the
#: author rewrites it, rather than the checker trying to rewrite for them.
FORBIDDEN_CLAIMS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("수익 보장", re.compile(r"(수익|월\s*\d+\s*만\s*원|고수익)\s*(?:을\s*)?보장")),
    ("원금 보장", re.compile(r"원금\s*보장")),
    ("100% 보장", re.compile(r"100\s*%\s*(?:보장|성공|효과)")),
    ("무조건", re.compile(r"무조건\s*(?:됩니다|성공|가능|오릅니다|팔립니다)")),
    ("완치", re.compile(r"완치|치료\s*보장")),
    ("부작용 없음", re.compile(r"부작용\s*(?:이\s*)?(?:전혀\s*)?없")),
    ("최저가 보장", re.compile(r"최저가\s*보장|업계\s*1위")),
    ("부자 되기", re.compile(r"부자\s*되(?:기|는\s*법)")),
)

PLACEHOLDERS: tuple[str, ...] = ("TODO", "lorem ipsum", "{{", "}}", "XXX", "여기에 입력")

#: A number followed by a unit is a factual claim: it needs a citation in the
#: same sentence. Prices in the template CTA are configuration, not a claim, and
#: are excluded by scanning only hook/retention/body.
NUMERIC_CLAIM_RE = re.compile(
    r"\d[\d,]*(?:\.\d+)?\s*(?:%|퍼센트|배|만\s*원|억\s*원|원|명|개|건|일|주|개월|년|시간|분)"
)
CITATION_RE = re.compile(r"\[(?:출처|S)\s*(\d{1,2})\]")
#: The artifact's own timing language ("0.5초", "3초 지점", "1)" list numbers) is
#: structure, not a claim, so it is removed before the numeric scan.

SENTENCE_RE = re.compile(r"(?<=[.!?。！])\s+|\n+")

AI_DISCLOSURE_TEMPLATE = (
    "이 콘텐츠는 AI의 도움을 받아 작성되었습니다. "
    "사실과 수치는 아래 출처에서 확인했고, 최종 문구는 사람이 검토했습니다."
)


# ---------------------------------------------------------------------------
# Errors — the router turns each one into an exact status code
# ---------------------------------------------------------------------------
class ContentError(Exception):
    """Base error for the content workflow."""


class ContentNotFound(ContentError):
    pass


class ContentDigestMismatch(ContentError):
    """The stored row no longer hashes to the digest it was checked with."""


class ContentPolicyBlocked(ContentError):
    """At least one policy check failed; publishing stays refused."""

    def __init__(self, verdict: dict[str, Any]) -> None:
        self.verdict = verdict
        failed = ", ".join(item["label"] for item in verdict.get("checks", []) if not item["passed"])
        super().__init__(f"정책 검사를 통과하지 못했습니다: {failed}")


class ContentPublishBlocked(ContentError):
    """The gate refused the publish request itself."""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _clip(text: str, limit: int) -> str:
    cleaned = " ".join(str(text).split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(0, limit - 1)].rstrip() + "…"


def content_digest(artifact: dict[str, Any]) -> str:
    """sha256 of the canonical artifact — the value the gate binds an approval to."""
    return hashlib.sha256(canonical_json(artifact).encode("utf-8")).hexdigest()


def template_block() -> dict[str, Any]:
    """The 19,000원(VAT 포함) offer, read from configuration on every call."""
    label = settings.template_price_label
    url = settings.template_cta_url
    return {
        "name": settings.template_name,
        "label": label,
        "price_krw": int(settings.template_price_krw),
        "currency": "KRW",
        "vat_included": True,
        "url": url,
        "enabled": bool(url),
        "note": (
            ""
            if url
            else "판매 페이지 URL(HAXAGON_TEMPLATE_CTA_URL)이 설정되지 않아 CTA 링크는 숨김 상태입니다."
        ),
    }


#: The one example the public ``/template`` preview renders. It is a constant,
#: never request input: an anonymous caller cannot make this endpoint draft
#: arbitrary copy, and the same bytes come back to every visitor.
#: The only source is the repository itself — a URL a visitor can open and
#: check — because a preview that cited something unverifiable would undercut
#: the whole point of the policy check it is demonstrating.
PREVIEW_REQUEST = ContentGenerateRequest(
    topic="AI로 콘텐츠 만들어 첫 판매까지",
    audience="퇴근 후 1인 사업을 준비하는 사람",
    platform="instagram",
    goal="템플릿 판매 퍼널",
    tone="정보형",
    key_points=[
        "승인 전에는 어떤 부작용 있는 동작도 실행되지 않습니다 [출처 1]",
        "같은 과업은 같은 결과를 냅니다. 외부 API 없이 도는 오프라인 엔진입니다 [출처 1]",
        "시나리오는 반드시 실재하는 근거 ID를 인용합니다 [출처 1]",
    ],
    sources=[
        ContentSource(
            title="HAXAGON — 저장소 README",
            url="https://github.com/hanyeolhui09twinx-art/Haxagon-the-new-ICONs-",
            publisher="GitHub",
            # Verbatim from the repository's README. The preview is the page's own
            # demonstration that a citation is compared against a quotation — a
            # URL alone would show nothing.
            excerpt=(
                "승인 게이트: 승인/거절/수정 요청이 모두 기록됩니다. "
                "승인 전에는 어떤 부작용 있는 동작도 실행되지 않습니다."
                "오프라인 엔진: 외부 API 없이 동작하는 결정론적 분석 엔진. 같은 과업은 같은 결과를 냅니다."
                "엄격한 근거 사슬: 시나리오는 반드시 실재하는 근거 ID를 인용하고, 추천은 반드시 시나리오를 인용합니다."
            ),
        )
    ],
)


def _hashtags(topic: str, platform: str) -> list[str]:
    words = re.findall(r"[0-9A-Za-z가-힣]{2,}", topic)
    tags: list[str] = []
    for word in words[:4]:
        tag = "#" + word
        if tag not in tags:
            tags.append(tag)
    for fixed in ("#HAXAGON", "#콘텐츠제작"):
        if fixed not in tags:
            tags.append(fixed)
    if platform == "youtube_shorts":
        return tags[:15]
    return tags[:30]


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in SENTENCE_RE.split(text or "") if part and part.strip()]


def _texts(artifact: dict[str, Any]) -> list[str]:
    """Every human-readable string the checker scans for PII and claims."""
    values = [
        artifact.get("topic", ""),
        artifact.get("audience", ""),
        artifact.get("hook_0_5s", ""),
        artifact.get("retention_3s", ""),
        artifact.get("body", ""),
        artifact.get("ai_disclosure", ""),
    ]
    cta = artifact.get("cta") or {}
    values.append(str(cta.get("text", "")))
    for source in artifact.get("sources") or []:
        values.extend(
            [
                str(source.get("title", "")),
                str(source.get("url", "")),
                str(source.get("publisher", "")),
                # The excerpt travels into the publish package, so it is published
                # copy as far as this scan is concerned.
                str(source.get("excerpt", "")),
            ]
        )
    for channel in artifact.get("channels") or []:
        values.extend(
            [
                str(channel.get("title", "")),
                str(channel.get("caption", "")),
                str(channel.get("description", "")),
                " ".join(str(tag) for tag in channel.get("hashtags") or []),
            ]
        )
    return [value for value in values if value]


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------
def _local_hook(payload: ContentGenerateRequest) -> str:
    # No numerals in the generated hook: an uncited number in the first half
    # second is exactly the claim the checker refuses, and the hook is framing
    # rather than a fact.
    if payload.audience:
        return f"{_clip(payload.topic, 34)} — {_clip(payload.audience, 24)}, 이 순서만 보세요."
    return f"{_clip(payload.topic, 46)} — 잠깐 멈추고 이유를 확인하세요."


def _local_retention(payload: ContentGenerateRequest) -> str:
    """The 3-second beat: the method line, then the exact line on screen.

    The second line is the key point itself, on its own line, because that is
    what the view shows at 3 seconds — and because a checker that has to guess
    which half of a sentence is the fact is a checker that can be talked past.
    """
    lead = payload.key_points[0] if payload.key_points else "출처의 원문을 화면에 함께 띄웁니다."
    return "3초 지점에서 주장보다 근거를 먼저 보여 줍니다.\n" + _clip(lead, 70)


def _local_body(payload: ContentGenerateRequest) -> str:
    """Facts only from what the person typed. No key points means no body."""
    if not payload.key_points:
        return ""
    lines = [f"{index}) {point}" for index, point in enumerate(payload.key_points, start=1)]
    return "정리하면 이 순서입니다.\n" + "\n".join(lines)


def _channel_caption(
    payload: ContentGenerateRequest,
    hook: str,
    body: str,
    disclosure: str,
    cta_text: str,
    hashtags: list[str],
) -> str:
    return "\n\n".join(part for part in (hook, body, disclosure, cta_text, " ".join(hashtags)) if part)


def _build_channels(
    payload: ContentGenerateRequest,
    hook: str,
    body: str,
    disclosure: str,
    cta_text: str,
    hashtags: list[str],
    sources: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Metadata for all three surfaces; the requested one is listed first."""
    source_lines = "\n".join(
        f"- {source.get('title', '')} ({source.get('url', '')})" for source in sources
    )
    primary = payload.platform
    order = [primary] + [name for name in CHANNEL_ORDER if name != primary]
    channels: list[dict[str, Any]] = []
    for name in order:
        limits = CHANNEL_LIMITS[name]
        if name == "youtube_shorts":
            channels.append(
                {
                    "platform": name,
                    "label": CHANNEL_LABELS[name],
                    "primary": name == primary,
                    "title": _clip(hook, limits["title"]),
                    "description": "\n\n".join(
                        part for part in (body, disclosure, source_lines, cta_text) if part
                    ),
                    "hashtags": hashtags,
                    "limits": limits,
                }
            )
        else:
            channels.append(
                {
                    "platform": name,
                    "label": CHANNEL_LABELS[name],
                    "primary": name == primary,
                    "title": "",
                    "caption": _channel_caption(payload, hook, body, disclosure, cta_text, hashtags),
                    "hashtags": hashtags,
                    "limits": limits,
                }
            )
    return channels


def assemble_artifact(
    payload: ContentGenerateRequest,
    *,
    hook: str,
    retention: str,
    body: str,
) -> dict[str, Any]:
    """Build the artifact exactly as it will be digested and checked."""
    sources = [source.model_dump() for source in payload.sources]
    template = template_block()
    cta_text = f"{template['label']} · 이 콘텐츠에 쓴 템플릿을 그대로 받아 보세요."
    hashtags = _hashtags(payload.topic, payload.platform)
    disclosure = AI_DISCLOSURE_TEMPLATE
    channels = _build_channels(payload, hook, body, disclosure, cta_text, hashtags, sources)

    return {
        "schema": ARTIFACT_SCHEMA,
        "policy_version": POLICY_VERSION,
        "topic": payload.topic,
        "audience": payload.audience,
        "platform": payload.platform,
        "goal": payload.goal,
        "tone": payload.tone,
        "hook_0_5s": hook,
        "retention_3s": retention,
        "body": body,
        "sources": sources,
        "sources_verified": bool(sources) and all(
            str(source.get("title", "")).strip() and str(source.get("url", "")).startswith(("http://", "https://"))
            for source in sources
        ),
        "sources_note": (
            "출처 발췌와 본문을 값·어휘 수준으로 대조했습니다. 발췌는 작성자가 붙인 인용문이며, "
            "HAXAGON은 그 발췌와 본문의 일치만 확인합니다 — 발췌가 원문 페이지와 같은지는 확인하지 않습니다."
        ),
        "ai_disclosure": disclosure,
        "cta": {"text": cta_text, "template": template},
        "channels": channels,
        "hashtags": hashtags,
    }


def _polished_body(payload: ContentGenerateRequest, hook: str) -> str | None:
    """Ask the configured LLM for a body rewrite. ``None`` keeps the local text.

    The prompt forbids new numbers, new sources and marketing superlatives, but
    the result is not trusted: :func:`generate_content` scores the candidate and
    keeps it only when it is at least as clean as the local draft.
    """
    if not llm_provider.enabled:
        return None
    system = (
        "You write short-form Korean video scripts for an operator who sells a paid template. "
        "Use ONLY the facts given. Never invent statistics, sources, testimonials or prices. "
        "Never use superlatives such as 최고, 무조건, 100% 보장. Keep every [출처 n] marker exactly "
        "where it was. Return the body text only, 3 to 6 short lines, no headings."
    )
    points = "\n".join(f"- {point}" for point in payload.key_points)
    user = (
        f"주제: {payload.topic}\n대상: {payload.audience or '일반 시청자'}\n"
        f"목표: {payload.goal}\n0.5초 훅: {hook}\n사실 목록:\n{points}\n\n본문만 써 주세요."
    )
    text = llm_provider.complete(system, user)
    if not text:
        return None
    cleaned = text.strip()
    if not (MIN_BODY_CHARS <= len(cleaned) <= 2400):
        return None
    if any(len(line) > 600 for line in cleaned.splitlines()):
        return None
    return cleaned


def authorize_generation(db: Session, payload: ContentGenerateRequest) -> None:
    """Ask the gate before drafting. Drafting is allowed, but never unrecorded.

    ``generate_content`` is an ALLOW action for the personal agent, so this is
    not a prompt for a person. It is what puts "a draft was created from these
    facts, at this time" on the same hash chain as the approval that later
    allows publishing it.
    """
    request = CustosActionRequest(
        agent_id="personal-agent",
        action="generate_content",
        resource="content:draft",
        parameters={
            "topic": payload.topic,
            "platform": payload.platform,
            "source_count": len(payload.sources),
            "key_point_count": len(payload.key_points),
        },
    )
    outcome = CustosGate(db).submit(request, actor="personal-agent")
    if outcome.decision is not CustosDecision.ALLOW:
        raise ContentPublishBlocked(f"초안 생성이 허가되지 않았습니다: {outcome.reason}")


def generate_content(db: Session, payload: ContentGenerateRequest) -> ContentArtifact:
    """Generate a draft, check it, and store it with its verdict and digest."""
    authorize_generation(db, payload)
    hook = _local_hook(payload)
    retention = _local_retention(payload)
    body = _local_body(payload)
    artifact = assemble_artifact(payload, hook=hook, retention=retention, body=body)
    engine = "local"
    model: str | None = None

    polished = _polished_body(payload, hook)
    if polished:
        candidate = assemble_artifact(payload, hook=hook, retention=retention, body=polished)
        local_score = check_policy(artifact)["score"]
        candidate_verdict = check_policy(candidate)
        # Only a candidate that is at least as clean replaces the deterministic
        # text; an LLM that adds a wild claim can never lower the draft quality.
        if candidate_verdict["score"] >= local_score and candidate_verdict["passed"]:
            artifact = candidate
            engine = "hybrid"
            model = llm_provider.model

    verdict = check_policy(artifact)
    digest = content_digest(artifact)
    template = artifact["cta"]["template"]

    row = ContentArtifact(
        topic=payload.topic,
        audience=payload.audience,
        platform=payload.platform,
        goal=payload.goal,
        tone=payload.tone,
        hook_0_5s=artifact["hook_0_5s"],
        retention_3s=artifact["retention_3s"],
        body=artifact["body"],
        cta=artifact["cta"]["text"],
        cta_url=template["url"],
        ai_disclosure=artifact["ai_disclosure"],
        sources=artifact["sources"],
        sources_verified=artifact["sources_verified"],
        channels=artifact["channels"],
        hashtags=artifact["hashtags"],
        artifact=artifact,
        artifact_digest=digest,
        policy_passed=verdict["passed"],
        policy_verdict=verdict["verdict"],
        policy_score=verdict["score"],
        policy_checks=verdict["checks"],
        policy_notes=verdict["notes"],
        policy_checked_at=verdict["checked_at"],
        status="checked" if verdict["passed"] else "policy_failed",
        engine=engine,
        model=model,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def preview_artifact(payload: ContentGenerateRequest) -> dict[str, Any]:
    """Assemble and check one artifact in memory — no row, no gate, no LLM.

    The public ``/template`` preview shows what the engine produces *now*, so
    it runs the real generator and the real checker rather than a stored
    sample that could drift from the code. It deliberately writes nothing:

    * no ``content_artifacts`` row (the response says ``stored: false``),
    * no Custos gate record (nothing is being authorized),
    * no funnel event (a preview is not a measured stage).

    The LLM rewrite is skipped on purpose. A preview must answer on a server
    with no provider configured, must cost nothing, and must be reproducible
    byte for byte, which a model call is not.
    """
    hook = _local_hook(payload)
    retention = _local_retention(payload)
    body = _local_body(payload)
    artifact = assemble_artifact(payload, hook=hook, retention=retention, body=body)
    verdict = check_policy(artifact)
    return {
        "artifact": artifact,
        "verdict": verdict,
        "digest": content_digest(artifact),
    }


# ---------------------------------------------------------------------------
# Policy checker
# ---------------------------------------------------------------------------
def _check(check_id: str, label: str, passed: bool, detail: str, weight: float = 1.0) -> dict[str, Any]:
    return {
        "id": check_id,
        "label": label,
        "passed": bool(passed),
        "detail": detail,
        "weight": float(weight),
    }


def _unsourced_claims(text: str) -> list[str]:
    problems: list[str] = []
    for sentence in _sentences(text):
        if CITATION_RE.search(sentence):
            continue
        stripped = STRUCTURE_RE.sub(" ", CITATION_RE.sub(" ", sentence))
        for match in NUMERIC_CLAIM_RE.finditer(stripped):
            claim = match.group(0).strip()
            if claim and claim not in problems:
                problems.append(claim)
    return problems


def _citation_problems(text: str, source_count: int) -> list[str]:
    problems: list[str] = []
    for match in CITATION_RE.finditer(text or ""):
        index = int(match.group(1))
        if index < 1 or index > source_count:
            problems.append(match.group(0))
    return problems


def _claim_texts(artifact: dict[str, Any]) -> str:
    """The fields a factual claim can live in. CTA and disclosure are excluded."""
    return "\n".join(
        part
        for part in (
            str(artifact.get("hook_0_5s", "")).strip(),
            str(artifact.get("retention_3s", "")).strip(),
            str(artifact.get("body", "")).strip(),
        )
        if part
    )


def citation_report(artifact: dict[str, Any]) -> dict[str, Any]:
    """Where each ``[출처 N]`` stands after comparison with its excerpt.

    Public so the preview endpoint and the UI can show the same findings the
    checker used; a verdict that cannot be inspected is just a badge.
    """
    return content_policy.verify_citations(
        _claim_texts(artifact), artifact.get("sources") or []
    ).as_dict()


def _channel_violations(channels: list[dict[str, Any]]) -> list[str]:
    problems: list[str] = []
    for channel in channels or []:
        name = str(channel.get("platform", "?"))
        limits = channel.get("limits") or {}
        for field, limit in limits.items():
            if field == "hashtags":
                value = len(channel.get("hashtags") or [])
            else:
                value = len(str(channel.get(field, "")))
            if value > int(limit):
                problems.append(f"{CHANNEL_LABELS.get(name, name)} {field} {value}/{limit}자")
    return problems


def check_policy(artifact: dict[str, Any]) -> dict[str, Any]:
    """Run every content check and return a verdict the gate can trust.

    ``passed`` means *all* checks passed. A numeric score is included for
    display only; it is never the condition for publishing.
    """
    hook = str(artifact.get("hook_0_5s", "")).strip()
    retention = str(artifact.get("retention_3s", "")).strip()
    body = str(artifact.get("body", "")).strip()
    disclosure = str(artifact.get("ai_disclosure", "")).strip()
    sources = artifact.get("sources") or []
    cta = artifact.get("cta") or {}
    cta_text = str(cta.get("text", "")).strip()
    template = cta.get("template") or {}
    hashtags = artifact.get("hashtags") or []
    channels = artifact.get("channels") or []

    source_count = len(sources)
    source_details: list[str] = []
    sources_ok = source_count > 0
    for source in sources:
        title = str(source.get("title", "")).strip()
        url = str(source.get("url", "")).strip()
        if len(title) < 2 or not url.startswith(("http://", "https://")) or "://" not in url:
            sources_ok = False
            source_details.append(title or url or "(빈 출처)")

    claim_texts = "\n".join(part for part in (hook, retention, body) if part)
    unsourced = _unsourced_claims(claim_texts)
    bad_citations = _citation_problems(claim_texts, source_count)
    citation_count = len(CITATION_RE.findall(claim_texts))
    citations = content_policy.verify_citations(claim_texts, sources)

    pii_hits: dict[str, int] = {}
    for value in _texts(artifact):
        for label, count in scan_pii(value).items():
            pii_hits[label] = pii_hits.get(label, 0) + count

    forbidden_hits: list[str] = []
    for label, pattern in FORBIDDEN_CLAIMS:
        if pattern.search(claim_texts):
            forbidden_hits.append(label)

    placeholder_hits = [item for item in PLACEHOLDERS if item in claim_texts]
    channel_problems = _channel_violations(channels)

    disclosure_ok = len(disclosure) >= 10 and ("AI" in disclosure or "인공지능" in disclosure)
    label = str(template.get("label", "")).strip()
    cta_ok = bool(cta_text) and (not label or label in cta_text)

    checks = [
        _check(
            "hook_0_5s",
            "0.5초 훅 존재",
            MIN_HOOK_CHARS <= len(hook) <= MAX_HOOK_CHARS,
            f"{len(hook)}자 (허용 {MIN_HOOK_CHARS}-{MAX_HOOK_CHARS}자)" if hook else "훅이 비어 있습니다.",
            weight=2.0,
        ),
        _check(
            "retention_3s",
            "3초 리텐션 비트 존재",
            len(retention) >= 10,
            f"{len(retention)}자" if retention else "리텐션 비트가 비어 있습니다.",
            weight=1.5,
        ),
        _check(
            "body_present",
            "본문 존재",
            len(body) >= MIN_BODY_CHARS,
            f"{len(body)}자 (최소 {MIN_BODY_CHARS}자)" if body else "본문이 비어 있습니다. 핵심 포인트를 넣어 주세요.",
            weight=2.0,
        ),
        _check(
            "sources_present",
            "출처 1건 이상",
            source_count >= 1,
            f"출처 {source_count}건" if source_count else "출처가 없습니다. 근거 없이 발행할 수 없습니다.",
            weight=2.0,
        ),
        _check(
            "sources_valid",
            "출처 형식 유효 (제목·http URL)",
            sources_ok,
            f"출처 {source_count}건 · 제목·URL 형식 확인 · 인용은 발췌와 대조"
            if sources_ok
            else "형식이 잘못된 출처: " + ", ".join(source_details[:3]),
            weight=1.5,
        ),
        _check(
            "citations_exist",
            "인용 표기가 실제 출처를 가리킴",
            not bad_citations,
            (
                f"인용 {citation_count}건이 출처 {source_count}건 안에 있음"
                if not bad_citations
                else "목록에 없는 출처를 가리킴: " + ", ".join(bad_citations[:3])
            ),
            weight=1.5,
        ),
        _check(
            "citations_grounded",
            "인용이 그 출처의 발췌로 뒷받침됨",
            citations.passed,
            citations.detail,
            weight=2.5,
        ),
        _check(
            "no_unsourced_numbers",
            "수치 주장에 출처 표기",
            not unsourced,
            "수치 주장 없음" if not unsourced else "출처 표기가 없는 수치: " + ", ".join(unsourced[:3]),
            weight=2.0,
        ),
        _check(
            "ai_disclosure",
            "AI 작성 고지 포함",
            disclosure_ok,
            "고지 확인" if disclosure_ok else "‘AI’ 또는 ‘인공지능’이 들어간 고지가 필요합니다.",
            weight=1.5,
        ),
        _check(
            "cta_template",
            "템플릿 CTA와 가격 표기",
            cta_ok,
            f"CTA에 '{label}' 표기" if cta_ok else "CTA가 비어 있거나 가격 표기와 다릅니다.",
            weight=1.0,
        ),
        _check(
            "hashtags",
            "해시태그 1개 이상",
            bool(hashtags),
            f"{len(hashtags)}개",
            weight=0.5,
        ),
        _check(
            "channel_limits",
            "채널별 길이·해시태그 제한",
            not channel_problems,
            "모든 채널 한도 이내" if not channel_problems else ", ".join(channel_problems[:3]),
            weight=1.2,
        ),
        _check(
            "no_pii_or_secrets",
            "개인정보·비밀값 없음 (14패턴)",
            not pii_hits,
            "탐지 0건" if not pii_hits else "탐지: " + ", ".join(f"{k} {v}건" for k, v in sorted(pii_hits.items())),
            weight=3.0,
        ),
        _check(
            "no_forbidden_claims",
            "과장·보장 표현 없음",
            not forbidden_hits,
            "해당 없음" if not forbidden_hits else "표현 교체 필요: " + ", ".join(forbidden_hits[:3]),
            weight=1.5,
        ),
        _check(
            "no_placeholder",
            "자리표시자 문구 없음",
            not placeholder_hits,
            "해당 없음" if not placeholder_hits else "남아 있는 자리표시자: " + ", ".join(placeholder_hits[:3]),
            weight=1.0,
        ),
    ]

    total = sum(item["weight"] for item in checks)
    earned = sum(item["weight"] for item in checks if item["passed"])
    score = round(earned / total, 3) if total else 0.0
    passed = all(item["passed"] for item in checks)
    verdict = "pass" if passed else ("review" if score >= 0.7 else "fail")
    failed = [item["label"] for item in checks if not item["passed"]]
    notes = (
        "모든 검사를 통과했습니다."
        if not failed
        else f"미통과 {len(failed)}건: " + ", ".join(failed)
    )
    return {
        "passed": passed,
        "verdict": verdict,
        "score": score,
        "checks": checks,
        "notes": notes,
        "sources_verified": bool(artifact.get("sources_verified")) and sources_ok,
        "checked_at": _utcnow(),
    }


# ---------------------------------------------------------------------------
# Reading rows
# ---------------------------------------------------------------------------
def get_artifact(db: Session, artifact_id: str) -> ContentArtifact | None:
    return db.get(ContentArtifact, artifact_id)


def list_artifacts(
    db: Session,
    *,
    status_filter: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[int, list[ContentArtifact]]:
    statement = select(ContentArtifact)
    counting = select(func.count()).select_from(ContentArtifact)
    if status_filter:
        statement = statement.where(ContentArtifact.status == status_filter)
        counting = counting.where(ContentArtifact.status == status_filter)
    total = int(db.execute(counting).scalar_one())
    rows = list(
        db.execute(
            statement.order_by(ContentArtifact.created_at.desc(), ContentArtifact.id.desc())
            .limit(limit)
            .offset(offset)
        ).scalars()
    )
    return total, rows


def to_response(row: ContentArtifact) -> ContentArtifactResponse:
    """Serialize a row. The policy block is read back from what was stored."""
    return ContentArtifactResponse(
        id=row.id,
        topic=row.topic,
        audience=row.audience,
        platform=row.platform,
        goal=row.goal,
        tone=row.tone,
        hook_0_5s=row.hook_0_5s,
        retention_3s=row.retention_3s,
        body=row.body,
        cta=row.cta,
        cta_url=row.cta_url,
        ai_disclosure=row.ai_disclosure,
        sources=row.sources or [],
        sources_verified=row.sources_verified,
        channels=row.channels or [],
        hashtags=row.hashtags or [],
        artifact_digest=row.artifact_digest,
        policy=PolicyCheckResult(
            passed=row.policy_passed,
            verdict=row.policy_verdict or "fail",
            score=row.policy_score,
            checks=row.policy_checks or [],
            notes=row.policy_notes,
            sources_verified=row.sources_verified,
            checked_at=row.policy_checked_at,
        ),
        status=row.status,
        approval_id=row.approval_id,
        approved_by=row.approved_by,
        approved_at=row.approved_at,
        publish_package=row.publish_package,
        engine=row.engine,
        model=row.model,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


# ---------------------------------------------------------------------------
# Publishing through the Custos gate
# ---------------------------------------------------------------------------
def verify_artifact_integrity(row: ContentArtifact) -> str:
    """Re-digest the stored artifact and cross-check the columns shown in the UI.

    An artifact edited after it was checked (in the JSON, or in a column the API
    returns) is refused: the approval a person gave was for the digest, and the
    digest no longer describes what would be published.
    """
    if not row.artifact:
        raise ContentDigestMismatch("저장된 산출물이 비어 있습니다.")
    recomputed = content_digest(row.artifact)
    if not row.artifact_digest or recomputed != row.artifact_digest:
        raise ContentDigestMismatch("산출물 digest가 저장된 값과 다릅니다. 다시 생성해 주세요.")
    cross_check = (
        ("hook_0_5s", row.artifact.get("hook_0_5s")),
        ("retention_3s", row.artifact.get("retention_3s")),
        ("body", row.artifact.get("body")),
        ("ai_disclosure", row.artifact.get("ai_disclosure")),
        ("cta", (row.artifact.get("cta") or {}).get("text")),
    )
    for column, value in cross_check:
        if getattr(row, column) != value:
            raise ContentDigestMismatch(f"표시된 {column} 값이 검사된 산출물과 다릅니다.")
    return recomputed


def publish_parameters(row: ContentArtifact, digest: str) -> dict[str, Any]:
    """Everything the gate sees. Small on purpose: the artifact stays in the row."""
    parameters = {
        "content_id": row.id,
        "content_digest": digest,
        "title": row.topic,
        "channels": [str(channel.get("platform")) for channel in row.channels or []],
    }
    size = len(canonical_json(parameters).encode("utf-8"))
    if size > MAX_PARAMETERS_BYTES:  # pragma: no cover - guarded by the column widths
        raise ContentError("게이트 파라미터가 16KiB를 넘습니다.")
    return parameters


def _approved_approval(db: Session, digest: str) -> CustosApproval | None:
    return db.execute(
        select(CustosApproval)
        .where(
            CustosApproval.action == "publish_content",
            CustosApproval.status == "approved",
            CustosApproval.request_digest == digest,
        )
        .order_by(CustosApproval.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def publish_evidence(artifact: dict[str, Any]) -> tuple[CustosEvidence, ...]:
    """The evidence a publish execution must present: the cited source excerpts.

    Only grounded excerpts become evidence. Each item also carries the sentence
    that cited it, so the gate re-runs the claim/excerpt comparison at execution
    time instead of trusting the policy verdict from when the draft was made.
    """
    sources = artifact.get("sources") or []
    report = content_policy.verify_citations(_claim_texts(artifact), sources)
    claim_by_index: dict[int, str] = {}
    for finding in report.findings:
        if finding.passed:
            claim_by_index.setdefault(
                finding.source_index,
                content_policy.CITATION_RE.sub(" ", finding.sentence).strip()[:500],
            )
    evidence: list[CustosEvidence] = []
    for index, source in enumerate(sources, start=1):
        excerpt = str(source.get("excerpt", "")).strip()
        if not excerpt:
            continue
        evidence.append(
            CustosEvidence(
                source=str(source.get("url", "")).strip(),
                excerpt=excerpt,
                claim=claim_by_index.get(index, ""),
                observed_at=str(source.get("observed_at", "")).strip(),
                primary=index == 1,
            )
        )
    return tuple(evidence)


def build_publish_package(
    row: ContentArtifact,
    digest: str,
    *,
    approval: CustosApproval,
    grant: CustosGrant | None = None,
) -> dict[str, Any]:
    """The reviewed file. Nothing is uploaded; the note says so in the package."""
    artifact = row.artifact or {}
    template = (artifact.get("cta") or {}).get("template", {})
    return {
        "schema": PACKAGE_SCHEMA,
        "status": "publish_ready",
        "content_id": row.id,
        "content_digest": digest,
        "topic": row.topic,
        "approval": {
            "id": approval.id,
            "action": approval.action,
            "resource": approval.resource,
            "request_digest": approval.request_digest,
            "reviewer": approval.reviewer,
            "reviewed_at": approval.reviewed_at.isoformat() if approval.reviewed_at else None,
        },
        "policy": {
            "version": POLICY_VERSION,
            "verdict": row.policy_verdict,
            "score": row.policy_score,
            "passed_checks": [item["id"] for item in row.policy_checks or [] if item.get("passed")],
            "checked_at": row.policy_checked_at.isoformat() if row.policy_checked_at else None,
        },
        "channels": artifact.get("channels") or [],
        "sources": artifact.get("sources") or [],
        "ai_disclosure": artifact.get("ai_disclosure", ""),
        "cta": {
            "text": (artifact.get("cta") or {}).get("text", ""),
            "template": template,
        },
        "grant": (
            {
                "id": grant.id,
                "action": grant.action,
                "resource": grant.resource,
                "request_digest": grant.request_digest,
                "evidence_digest": grant.evidence_digest,
                "issued_at": grant.created_at.isoformat(timespec="seconds"),
                "expires_at": grant.expires_at.isoformat(timespec="seconds"),
                "consumed_at": grant.consumed_at.isoformat(timespec="seconds") if grant.consumed_at else None,
                "status": grant.status,
                "single_use": True,
            }
            if grant is not None
            else None
        ),
        "note": (
            "이 패키지는 발행 준비물입니다. 실제 SNS 업로드는 검토한 사람이 직접 합니다. "
            "HAXAGON의 게이트는 도구 자격 증명을 갖지 않으므로 대신 업로드하지 않습니다."
        ),
        "built_at": _utcnow().isoformat(timespec="seconds"),
    }


def publish_content(db: Session, artifact_id: str, actor: str = "personal-agent") -> dict[str, Any]:
    """Run the publish request through the gate and return its outcome.

    202-shaped outcome: ``{"status": "awaiting_approval", "approval": ...}``.
    200-shaped outcome: ``{"status": "publish_ready", "package": ...}``.
    """
    row = get_artifact(db, artifact_id)
    if row is None:
        raise ContentNotFound("콘텐츠를 찾을 수 없습니다.")

    digest = verify_artifact_integrity(row)

    # Re-check at publish time: the row may be old, and the checker may have
    # learned a pattern since. The stored verdict is replaced, never trusted.
    verdict = check_policy(row.artifact)
    row.policy_passed = bool(verdict["passed"])
    row.policy_verdict = str(verdict["verdict"])
    row.policy_score = float(verdict["score"])
    row.policy_checks = verdict["checks"]
    row.policy_notes = str(verdict["notes"])
    row.policy_checked_at = verdict["checked_at"]
    row.sources_verified = bool(verdict["sources_verified"])
    if not verdict["passed"]:
        row.status = "policy_failed"
        row.publish_package = None
        db.commit()
        raise ContentPolicyBlocked(verdict)

    if row.status == "publish_ready" and row.publish_package:
        approval = None
        if row.approval_id:
            approval = db.get(CustosApproval, row.approval_id)
        return {
            "status": "publish_ready",
            "approval": approval,
            "package": row.publish_package,
            "audit": None,
            "reused": True,
        }

    parameters = publish_parameters(row, digest)
    evidence = publish_evidence(row.artifact)
    request = CustosActionRequest(
        agent_id="personal-agent",
        action="publish_content",
        resource=f"content:{row.id}",
        parameters=parameters,
        evidence=evidence,
    )

    approved = _approved_approval(db, request.digest)
    try:
        if approved is not None:
            # `evidence` is not optional here: publishing is a side effect, and
            # the gate refuses to execute one on a decision without evidence.
            outcome = CustosGate(db).execute_approved(request, approved.id, actor=actor)
        else:
            outcome = CustosGate(db).submit(request, actor=actor)
    except (CustosEvidenceRequired, CustosEvidenceRejected) as exc:
        raise ContentPublishBlocked(
            "발행 근거가 없습니다. 출처마다 발췌를 붙여야 발행 준비물을 만들 수 있습니다. "
            f"({exc})"
        ) from exc
    except (CustosBlocked, CustosApprovalConflict, CustosApprovalNotFound, CustosGateError) as exc:
        raise ContentPublishBlocked(str(exc)) from exc

    if outcome.decision is CustosDecision.HUMAN_APPROVAL:
        row.status = "awaiting_approval"
        row.approval_id = outcome.approval.id if outcome.approval else None
        row.publish_package = None
        db.commit()
        return {
            "status": "awaiting_approval",
            "approval": outcome.approval,
            "package": None,
            "audit": {"seq": outcome.audit_seq, "hash": outcome.audit_hash},
            "reused": False,
        }

    if outcome.decision is not CustosDecision.ALLOW:
        raise ContentPublishBlocked(outcome.reason)

    approval = outcome.approval or approved
    if approval is None:  # pragma: no cover - ALLOW without an approval is a policy bug
        raise ContentPublishBlocked("승인 기록을 찾지 못해 발행 준비물을 만들지 않았습니다.")
    if outcome.grant is None:  # pragma: no cover - an ALLOW always issues one
        raise ContentPublishBlocked("실행 증표(grant)가 발급되지 않았습니다.")
    # The grant is spent here, once, on this exact request and evidence set.
    # Building the package IS the effect worth binding: a second call with the
    # same token cannot produce a second package.
    try:
        grant = CustosGate(db).consume_grant(outcome.grant.token, request, actor=actor)
    except (CustosGrantInvalid, CustosGrantExpired, CustosGrantConsumed) as exc:
        raise ContentPublishBlocked(f"실행 증표를 사용할 수 없습니다: {exc}") from exc
    package = build_publish_package(row, digest, approval=approval, grant=grant)
    row.status = "publish_ready"
    row.approval_id = approval.id
    row.approved_by = approval.reviewer
    row.approved_at = approval.reviewed_at
    row.publish_package = package
    db.commit()
    db.refresh(row)
    return {
        "status": "publish_ready",
        "approval": approval,
        "package": package,
        "audit": {"seq": outcome.audit_seq, "hash": outcome.audit_hash},
        "reused": False,
    }


def approval_ref(approval: CustosApproval | None) -> ApprovalRefOut | None:
    if approval is None:
        return None
    return ApprovalRefOut(
        id=approval.id,
        action=approval.action,
        resource=approval.resource,
        status=approval.status,
        request_digest=approval.request_digest,
        expires_at=approval.expires_at,
        parameters_preview=approval.parameters_preview,
        reviewer=approval.reviewer,
    )


# ---------------------------------------------------------------------------
# Funnel
# ---------------------------------------------------------------------------
def record_funnel_event(db: Session, payload: FunnelEventRequest) -> FunnelMetric:
    """Append one observed step. The content id must name a real artifact."""
    if payload.content_id and get_artifact(db, payload.content_id) is None:
        raise ContentNotFound("퍼널 이벤트가 가리키는 콘텐츠를 찾을 수 없습니다.")
    event = FunnelMetric(
        content_id=payload.content_id,
        stage=payload.stage,
        channel=payload.channel,
        session_id=payload.session_id,
        meta=payload.meta,
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    return event


def funnel_summary(
    db: Session,
    *,
    content_id: str | None = None,
    days: int | None = None,
) -> dict[str, Any]:
    """Zero-filled counts for all five stages, in order, plus conversion rates."""
    filters = []
    if content_id:
        filters.append(FunnelMetric.content_id == content_id)
    if days:
        filters.append(FunnelMetric.created_at >= _utcnow() - timedelta(days=days))

    statement = select(FunnelMetric.stage, func.count()).select_from(FunnelMetric)
    for condition in filters:
        statement = statement.where(condition)
    statement = statement.group_by(FunnelMetric.stage)
    counts = {
        str(stage.value if isinstance(stage, FunnelStage) else stage): int(total)
        for stage, total in db.execute(statement).all()
    }

    views = counts.get(FunnelStage.STAGE_VIEW.value, 0)
    stages = []
    for stage in FUNNEL_STAGE_ORDER:
        count = counts.get(stage.value, 0)
        stages.append(
            {
                "stage": stage.value,
                "label": FUNNEL_STAGE_LABELS[stage.value],
                "count": count,
                "share_of_views": round(count / views, 4) if views else 0.0,
            }
        )

    def rate(stage: FunnelStage) -> float:
        return round(counts.get(stage.value, 0) / views, 4) if views else 0.0

    return {
        "total": sum(counts.values()),
        "views": views,
        "stages": stages,
        "conversion": {
            "hook_view_rate": rate(FunnelStage.HOOK_VIEW),
            "retention_3s_rate": rate(FunnelStage.RETENTION_3S),
            "cta_click_rate": rate(FunnelStage.CTA_CLICK),
            "template_lead_rate": rate(FunnelStage.TEMPLATE_LEAD),
        },
        "window_days": days,
        "content_id": content_id,
    }


__all__ = [
    "AI_DISCLOSURE_TEMPLATE",
    "ARTIFACT_SCHEMA",
    "CHANNEL_LIMITS",
    "ContentDigestMismatch",
    "ContentError",
    "ContentNotFound",
    "ContentPolicyBlocked",
    "ContentPublishBlocked",
    "POLICY_VERSION",
    "PREVIEW_REQUEST",
    "approval_ref",
    "assemble_artifact",
    "authorize_generation",
    "build_publish_package",
    "check_policy",
    "citation_report",
    "content_digest",
    "funnel_summary",
    "generate_content",
    "get_artifact",
    "list_artifacts",
    "publish_content",
    "publish_evidence",
    "preview_artifact",
    "publish_parameters",
    "record_funnel_event",
    "template_block",
    "to_response",
    "verify_artifact_integrity",
]
