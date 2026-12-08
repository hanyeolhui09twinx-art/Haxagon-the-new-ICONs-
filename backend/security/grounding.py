"""Claim grounding — does a sentence's content really appear in its source?

The old check asked only whether a sentence *carried* a ``[출처 N]`` marker.
A marker is a promise, not a fact: ``"1인 창업자 92%가 AI를 쓴다 [출처 1]"``
passed even when source 1 never mentioned 92%. That is the worst kind of pass,
because the audit record then says "checked" about something nobody checked.

This module answers the smaller question that can actually be verified against
the material at hand: **does the sentence's content occur in the cited source's
excerpt?**

* every number in the sentence must occur in the excerpt, after normalising the
  ways Korean writes numbers (``3만 원`` = ``30,000원``, ``1시간`` = ``60분``,
  ``한 번`` = ``1회``, ``30퍼센트`` = ``30%``);
* a phrase presented as a quotation must occur in the excerpt verbatim;
* a sentence with neither a figure nor a quotation must share enough of its
  content words with the excerpt — a screen, and reported as one.

The rules are hard, not scored: a number that is not in the excerpt is not
"mostly fine", it is ungrounded, because the number is the part a reader will
remember and the part an advertiser is tempted to invent.

Honest limits, stated here rather than discovered later:

* The excerpt is what the author supplied. This proves a claim is **not** in the
  excerpt; it cannot prove the excerpt matches the live page.
* Nothing here calls a model. A verifier that asks the generator whether it was
  right is not a verifier.
* Korean morphology is handled by suffix stripping, not a dictionary, so a claim
  written with an unusual word form can be reported as ungrounded even when a
  person would call it fair. That direction of error is the safe one: it asks
  the author for a quotation instead of letting an unsupported sentence through.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Iterable, Literal, Sequence

#: Bumped whenever a rule below changes meaning, so a stored verdict is visibly
#: old instead of quietly measured against rules that no longer exist.
GROUNDING_VERSION = "grounding/1"

#: How much of a sentence's content vocabulary must appear in the excerpt.
MIN_COVERAGE = 0.5
#: Below this many content words a coverage ratio is noise, so one shared word
#: is enough (``"3편 판매 [출처 2]"``).
MIN_TOKENS_FOR_RATIO = 3

GroundingStatus = Literal[
    "grounded", "no_excerpt", "number_missing", "low_overlap", "quote_missing", "empty_claim"
]

# --- numbers ---------------------------------------------------------------
_SCALE = {"조": Decimal(10) ** 12, "억": Decimal(10) ** 8, "만": Decimal(10) ** 4, "천": Decimal(10) ** 3}

#: Every unit the checker recognises, with what it measures. A unit missing here
#: is simply not treated as a numeric claim, so the list errs towards "no unit,
#: no rule" rather than inventing a match.
_UNITS: dict[str, tuple[str, Decimal]] = {
    "원": ("money", Decimal(1)),
    "%": ("percent", Decimal(1)),
    "퍼센트": ("percent", Decimal(1)),
    "개": ("count", Decimal(1)),
    "건": ("count", Decimal(1)),
    "명": ("count", Decimal(1)),
    "회": ("count", Decimal(1)),
    "번": ("count", Decimal(1)),
    "편": ("count", Decimal(1)),
    "종": ("count", Decimal(1)),
    "곳": ("count", Decimal(1)),
    "대": ("count", Decimal(1)),
    "권": ("count", Decimal(1)),
    "장": ("count", Decimal(1)),
    "배": ("multiple", Decimal(1)),
    "초": ("duration", Decimal(1)),
    "분": ("duration", Decimal(60)),
    "시간": ("duration", Decimal(3600)),
    "일": ("duration", Decimal(86400)),
    "주": ("duration", Decimal(604800)),
    "개월": ("duration", Decimal(2592000)),
    "년": ("duration", Decimal(31536000)),
}

_UNIT_PATTERN = "|".join(sorted((re.escape(unit) for unit in _UNITS), key=len, reverse=True))

#: ``1``, ``1,234``, ``3.5`` — optionally followed by scale words, then one unit.
_VALUE_RE = re.compile(
    r"(?P<body>(?:\d[\d,]*(?:\.\d+)?\s*(?:조|억|만|천)?\s*)+)(?P<unit>" + _UNIT_PATTERN + r")"
)

#: Small Korean numerals, so ``한 번`` and ``1회`` are the same claim.
_HANGUL_NUMERALS = {
    "한": 1,
    "두": 2,
    "세": 3,
    "네": 4,
    "다섯": 5,
    "여섯": 6,
    "일곱": 7,
    "여덟": 8,
    "아홉": 9,
    "열": 10,
}
_HANGUL_VALUE_RE = re.compile(
    r"(?P<num>" + "|".join(sorted(_HANGUL_NUMERALS, key=len, reverse=True)) + r")\s*(?P<unit>"
    + _UNIT_PATTERN
    + r")"
)

# --- words -----------------------------------------------------------------
_STOPWORDS = frozenset(
    {
        "그리고",
        "하지만",
        "그러나",
        "또는",
        "그래서",
        "왜냐하면",
        "이렇게",
        "그렇게",
        "저렇게",
        "정말",
        "매우",
        "아주",
        "너무",
        "다시",
        "먼저",
        "위해",
        "대해",
        "대한",
        "통해",
        "있는",
        "없는",
        "이런",
        "그런",
        "저런",
        "여기",
        "거기",
        "우리",
        "저희",
        "여러분",
        "합니다",
        "입니다",
        "습니다",
    }
)

#: Particle endings, longest first so ``에서는`` is removed before ``는``.
_JOSA = (
    "으로서",
    "으로써",
    "에서는",
    "에게서",
    "이라고",
    "이라는",
    "에서",
    "에게",
    "으로",
    "부터",
    "까지",
    "처럼",
    "보다",
    "이며",
    "이고",
    "이나",
    "든지",
    "만큼",
    "조차",
    "마저",
    "밖에",
    "라고",
    "이라",
    "은",
    "는",
    "이",
    "가",
    "을",
    "를",
    "의",
    "에",
    "로",
    "와",
    "과",
    "도",
    "만",
    "랑",
    "께",
)
_VERB_ENDINGS = ("습니다", "합니다", "됩니다", "입니다", "냅니다", "겁니다", "했다", "한다", "된다", "하며", "하고", "지만", "는데", "으면")
_SUFFIXES = tuple(sorted(_JOSA + _VERB_ENDINGS, key=len, reverse=True))

_TOKEN_RE = re.compile(r"[0-9A-Za-z가-힣]+")
_QUOTE_RE = re.compile(
    r"[\"“”‘’']([^\"“”‘’']{4,200})[\"“”‘’']"
    r"|「([^」]{2,200})」"
    r"|『([^』]{2,200})』"
)


def normalize_text(text: str) -> str:
    """NFKC + collapsed whitespace: full-width digits and odd spacing compare equal."""
    return " ".join(unicodedata.normalize("NFKC", str(text or "")).split())


@dataclass(frozen=True)
class NumericValue:
    """One number written in the text, with what it measures."""

    amount: Decimal
    kind: str
    raw: str
    digits: int

    def matches(self, other: "NumericValue") -> bool:
        if self.kind != other.kind:
            return False
        if self.amount == other.amount:
            return True
        # ``33%`` grounds ``33.3%`` (and ``3만 원`` grounds ``30,000원``): compare at
        # the precision the claim itself stated, never more precisely than that.
        try:
            return other.amount.quantize(Decimal(1).scaleb(-self.digits)) == self.amount
        except InvalidOperation:
            return False


def _parse_body(body: str) -> Decimal:
    total = Decimal(0)
    for number, scale in re.findall(r"(\d[\d,]*(?:\.\d+)?)\s*(조|억|만|천)?", body):
        try:
            value = Decimal(number.replace(",", ""))
        except InvalidOperation:  # pragma: no cover - the regex only emits digits
            continue
        total += value * _SCALE.get(scale or "", Decimal(1))
    return total


def extract_values(text: str) -> tuple[NumericValue, ...]:
    """Every numeric claim in ``text``, normalised. Dates are deliberately absent.

    A four-digit ``2026년`` is a date, not a quantity; comparing it as a number
    would make "지난 2024년에 쓴 글" need an excerpt that contains 2024, which
    says nothing about whether the sentence is grounded.
    """
    cleaned = normalize_text(text)
    values: list[NumericValue] = []
    for match in _VALUE_RE.finditer(cleaned):
        raw = match.group(0).strip()
        unit = match.group("unit")
        kind, factor = _UNITS[unit]
        written = _parse_body(match.group("body"))
        amount = written * factor
        decimal_part = re.search(r"\d[\d,]*\.(\d+)", match.group("body"))
        digits = len(decimal_part.group(1)) if decimal_part else 0
        # ``2026년`` is a date. The test is on the number as written, before the
        # duration table turns years into seconds (which would make 3년 huge).
        if kind == "duration" and unit == "년" and decimal_part is None and written >= 1000:
            continue
        values.append(NumericValue(amount=amount, kind=kind, raw=raw, digits=digits))
    for match in _HANGUL_VALUE_RE.finditer(cleaned):
        unit = match.group("unit")
        kind, factor = _UNITS[unit]
        amount = Decimal(_HANGUL_NUMERALS[match.group("num")]) * factor
        values.append(NumericValue(amount=amount, kind=kind, raw=match.group(0).strip(), digits=0))
    return tuple(values)


def _stem(token: str) -> str:
    """Strip a particle, or a verb ending, without eating a one-syllable word.

    A particle leaves at least two syllables (``동작도`` -> ``동작``); a verb
    ending may leave one (``한 번입니다`` -> ``번``), which is what makes a
    number word in ``-입니다`` form match the same number in a list.
    """
    for suffix in _SUFFIXES:
        if not token.endswith(suffix):
            continue
        rest = token[: -len(suffix)]
        if len(rest) >= 2 or (len(rest) >= 1 and suffix in _VERB_ENDINGS):
            return rest
    return token


def content_tokens(text: str) -> tuple[str, ...]:
    """Content words with Korean particles/endings stripped, in order, de-duplicated.

    Suffix stripping is a heuristic, and the heuristic is chosen to fail towards
    "ungrounded": a word whose stem is not recognised simply does not count as
    shared evidence.
    """
    tokens: list[str] = []
    seen: set[str] = set()
    for raw in _TOKEN_RE.findall(normalize_text(text).lower()):
        if len(raw) < 2 or raw.isdigit():
            continue
        if raw in _STOPWORDS:
            continue
        stem = _stem(raw)
        if len(stem) < 2 or stem in _STOPWORDS or stem in seen:
            continue
        seen.add(stem)
        tokens.append(stem)
    return tuple(tokens)


def shared_tokens(claim: str, excerpt: str) -> tuple[str, ...]:
    excerpt_tokens = set(content_tokens(excerpt))
    return tuple(token for token in content_tokens(claim) if token in excerpt_tokens)


def token_coverage(claim: str, excerpt: str) -> float:
    """Share of the claim's content words that occur in the excerpt."""
    claim_tokens = content_tokens(claim)
    if not claim_tokens:
        return 0.0
    return len(shared_tokens(claim, excerpt)) / len(claim_tokens)


def quoted_phrases(text: str) -> tuple[str, ...]:
    """Phrases the sentence presents as verbatim quotation."""
    phrases: list[str] = []
    for match in _QUOTE_RE.finditer(normalize_text(text)):
        phrase = next((group for group in match.groups() if group), "")
        if phrase and phrase not in phrases:
            phrases.append(phrase)
    return tuple(phrases)


@dataclass(frozen=True)
class Grounding:
    """The verdict for one claim against one excerpt."""

    status: GroundingStatus
    grounded: bool
    detail: str
    coverage: float = 0.0
    missing_numbers: tuple[str, ...] = ()
    shared: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "grounded": self.grounded,
            "detail": self.detail,
            "coverage": round(self.coverage, 3),
            "shared": list(self.shared),
            "missing_numbers": list(self.missing_numbers),
        }


def ground(claim: str, excerpt: str) -> Grounding:
    """Is ``claim`` supported by ``excerpt``?

    The checks run in the order of how much they can prove:

    1. a missing excerpt: there is nothing to compare;
    2. numbers: a figure is either in the excerpt or it is not, so a miss is a
       hard refusal;
    3. quotations: a phrase presented as verbatim must occur verbatim. When a
       sentence carries one, that quotation is the claim — the words wrapped
       around it ("첫 화면 문구는 …이고") are the author's framing, not a fact
       about the source;
    4. otherwise vocabulary: prose with no quotation and no figure is checked by
       how much of its content vocabulary the excerpt shares. That is a screen,
       not proof, and the verdict reports the ratio so nobody reads it as more.
    """
    claim_text = normalize_text(claim)
    excerpt_text = normalize_text(excerpt)
    if not claim_text:
        return Grounding("empty_claim", False, "확인할 문장이 없습니다.")
    if len(excerpt_text) < 20:
        return Grounding("no_excerpt", False, "출처 발췌가 없어 대조할 수 없습니다.")

    excerpt_values = extract_values(excerpt_text)
    missing = [
        value.raw
        for value in extract_values(claim_text)
        if not any(value.matches(candidate) for candidate in excerpt_values)
    ]
    if missing:
        return Grounding(
            "number_missing",
            False,
            "출처 발췌에 없는 수치: " + ", ".join(dict.fromkeys(missing)),
            missing_numbers=tuple(dict.fromkeys(missing)),
        )

    quotes = quoted_phrases(claim_text)
    for phrase in quotes:
        if normalize_text(phrase) not in excerpt_text:
            return Grounding(
                "quote_missing",
                False,
                "발췌에 그대로 없는 인용문: " + phrase[:40],
            )
    if quotes:
        return Grounding(
            "grounded",
            True,
            f"인용문 {len(quotes)}건이 발췌에 그대로 있음",
        )

    claim_tokens = content_tokens(claim_text)
    shared = shared_tokens(claim_text, excerpt_text)
    coverage = len(shared) / len(claim_tokens) if claim_tokens else 0.0
    required = (
        1
        if len(claim_tokens) < MIN_TOKENS_FOR_RATIO
        else max(2, int(len(claim_tokens) * MIN_COVERAGE + 0.999))
    )
    if claim_tokens and len(shared) < required:
        return Grounding(
            "low_overlap",
            False,
            f"출처 발췌와 겹치는 어휘가 부족합니다 ({len(shared)}/{len(claim_tokens)}).",
            coverage=coverage,
            shared=shared,
        )

    return Grounding("grounded", True, f"발췌와 어휘 {coverage:.0%} 일치", coverage=coverage, shared=shared)


def ground_any(claim: str, excerpts: Sequence[str]) -> Grounding:
    """Grounded if *any* supplied excerpt supports the claim; reports the best try."""
    attempts = [ground(claim, excerpt) for excerpt in excerpts]
    if not attempts:
        return Grounding("no_excerpt", False, "출처 발췌가 없어 대조할 수 없습니다.")
    for attempt in attempts:
        if attempt.grounded:
            return attempt
    return max(attempts, key=lambda item: item.coverage)


def coverage_report(claims: Iterable[str], excerpt: str) -> dict:
    """Compact, JSON-friendly summary for an artifact or an API response."""
    items = []
    for claim in claims:
        if not claim.strip():
            continue
        verdict = ground(claim, excerpt).as_dict()
        items.append({"claim": claim[:160], **verdict})
    return {
        "version": GROUNDING_VERSION,
        "excerpt_chars": len(normalize_text(excerpt)),
        "claims": items,
        "grounded": sum(1 for item in items if item["grounded"]),
        "total": len(items),
    }


__all__ = [
    "GROUNDING_VERSION",
    "MIN_COVERAGE",
    "Grounding",
    "GroundingStatus",
    "NumericValue",
    "content_tokens",
    "coverage_report",
    "extract_values",
    "ground",
    "ground_any",
    "normalize_text",
    "quoted_phrases",
    "shared_tokens",
    "token_coverage",
]
