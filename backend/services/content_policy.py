"""Citation grounding for the content checker (T-007 Part 1).

``content_service.check_policy`` already refuses an uncited number and a
citation that points past the end of the source list. Both of those are *shape*
checks. The gap they leave is the one that matters: a sentence can carry
``[출처 1]`` and still say something source 1 never said, and the stored verdict
then reports it as checked.

This module closes that gap for the material the author actually supplied. A
citation is accepted only when the sentence it marks is grounded in that
source's ``excerpt`` — every number present, enough of the vocabulary shared,
quoted phrases verbatim. The comparison itself lives in
:mod:`backend.security.grounding` and calls no model.

What a verdict means, exactly:

``grounded``        the excerpt supports the sentence; the citation is evidence
``no_excerpt``      the source has no excerpt, so the citation is only a promise
``unknown_source``  the index is outside the list (also caught by citations_exist)
``number_missing``  a number in the sentence does not occur in the excerpt
``low_overlap``     the excerpt shares too little of the sentence's vocabulary
``quote_missing``   a quoted phrase does not occur verbatim in the excerpt

A draft with no citation at all passes this check (there is no claim to verify)
and is reported as such, rather than pretending something was cross-checked.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from ..security.grounding import GROUNDING_VERSION, ground

#: Same grammar the checker and the artifact use, so one marker has one meaning.
CITATION_RE = re.compile(r"\[(?:출처|S)\s*(\d{1,2})\]")
SENTENCE_RE = re.compile(r"(?<=[.!?。！])\s+|\n+")
#: The artifact's own scaffolding — the 0.5 s hook, the 3 s retention beat, list
#: numbering — is structure, not a claim about the source. The numeric-claim scan
#: and the grounding comparison both strip it, so "3초 지점에서" cannot fail a
#: source comparison for lacking a "3초".
STRUCTURE_RE = re.compile(r"(?:0\.5초|3초|^\s*\d{1,2}\)|\b\d{1,2}\)\s)", re.MULTILINE)

CITATION_POLICY_VERSION = "citation-policy/1"

_STATUS_LABELS = {
    "grounded": "발췌로 뒷받침됨",
    "no_excerpt": "출처에 발췌가 없음",
    "unknown_source": "목록에 없는 출처",
    "number_missing": "발췌에 없는 수치",
    "low_overlap": "발췌와 겹치는 어휘 부족",
    "quote_missing": "발췌에 없는 인용문",
    "empty_claim": "확인할 문장 없음",
}


@dataclass(frozen=True)
class CitationFinding:
    """One ``[출처 N]`` marker and what the excerpt did with its sentence."""

    sentence: str
    citation: str
    source_index: int
    status: str
    detail: str

    @property
    def passed(self) -> bool:
        return self.status == "grounded"

    def as_dict(self) -> dict[str, Any]:
        return {
            "citation": self.citation,
            "source_index": self.source_index,
            "status": self.status,
            "label": _STATUS_LABELS.get(self.status, self.status),
            "detail": self.detail,
            "sentence": self.sentence[:200],
        }


@dataclass(frozen=True)
class CitationReport:
    """Every marker in a draft, and whether it survived the excerpt comparison."""

    version: str
    checked: int
    grounded: int
    findings: tuple[CitationFinding, ...]
    passed: bool
    detail: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "grounding_version": GROUNDING_VERSION,
            "checked": self.checked,
            "grounded": self.grounded,
            "passed": self.passed,
            "detail": self.detail,
            "findings": [finding.as_dict() for finding in self.findings],
        }


def sentences(text: str) -> list[str]:
    return [part.strip() for part in SENTENCE_RE.split(text or "") if part and part.strip()]


def _excerpt_of(source: Mapping[str, Any]) -> str:
    """The quoted passage of one source, or ``""`` when the author supplied none."""
    for key in ("excerpt", "snippet", "quote"):
        value = source.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def verify_citations(text: str, sources: Sequence[Mapping[str, Any]]) -> CitationReport:
    """Cross-check every ``[출처 N]`` against the excerpt it names.

    A sentence that cites two sources is grounded when *either* excerpt supports
    it; the finding still lists each marker separately, so a decorative second
    citation is visible in the verdict rather than hidden behind a pass.
    """
    findings: list[CitationFinding] = []
    checked = 0
    ungrounded: list[str] = []
    for sentence in sentences(text):
        markers = list(CITATION_RE.finditer(sentence))
        if not markers:
            continue
        checked += 1
        without_markers = STRUCTURE_RE.sub(" ", CITATION_RE.sub(" ", sentence)).strip()
        sentence_passed = False
        for marker in markers:
            index = int(marker.group(1))
            if index < 1 or index > len(sources):
                findings.append(
                    CitationFinding(
                        sentence=sentence,
                        citation=marker.group(0),
                        source_index=index,
                        status="unknown_source",
                        detail=f"출처가 {len(sources)}건뿐입니다.",
                    )
                )
                continue
            source = sources[index - 1]
            verdict = ground(without_markers, _excerpt_of(source))
            if verdict.grounded:
                sentence_passed = True
                findings.append(
                    CitationFinding(
                        sentence=sentence,
                        citation=marker.group(0),
                        source_index=index,
                        status="grounded",
                        detail=f"어휘 일치 {verdict.coverage:.0%} · 수치 대조 통과",
                    )
                )
            else:
                findings.append(
                    CitationFinding(
                        sentence=sentence,
                        citation=marker.group(0),
                        source_index=index,
                        status=verdict.status,
                        detail=verdict.detail,
                    )
                )
        if not sentence_passed:
            ungrounded.append(sentence)

    grounded = sum(1 for finding in findings if finding.passed)
    if checked == 0:
        detail = "인용 표기 없음 — 대조할 주장이 없습니다."
    elif not ungrounded:
        detail = f"인용 {checked}문장 · 표기 {len(findings)}건 모두 발췌로 대조됨"
    else:
        failed_findings = [
            finding for finding in findings if not finding.passed and finding.sentence in ungrounded
        ]
        sample = ", ".join(
            f"{finding.citation} {finding.detail}" for finding in failed_findings[:3]
        )
        detail = f"인용 {checked}문장 중 {len(ungrounded)}문장 미확인 — {sample}"
    return CitationReport(
        version=CITATION_POLICY_VERSION,
        checked=checked,
        grounded=grounded,
        findings=tuple(findings),
        passed=not ungrounded,
        detail=detail,
    )


__all__ = [
    "CITATION_POLICY_VERSION",
    "CITATION_RE",
    "STRUCTURE_RE",
    "CitationFinding",
    "CitationReport",
    "SENTENCE_RE",
    "sentences",
    "verify_citations",
]
