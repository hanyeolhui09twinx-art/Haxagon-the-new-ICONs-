"""Clarify before building.

An agent that starts on an underspecified request spends the user's time and,
worse, produces something confident about a question they never asked. This
module is the cheap stop before that: it reads the task as written and returns
the specific questions a careful colleague would ask *before* touching anything.

It is deliberately narrow:

* it only speaks when the request would otherwise **start executing** (``auto_run``);
* it only asks about things that change the work — where something is published,
  what a budget is, what a deletion covers, what "done" means;
* every question says why it is being asked and offers the choices that usually
  settle it, because "be more specific" is not a question;
* it decides nothing. The caller either has the answers or it does not, and no
  default is invented on the user's behalf.

The rules are plain text patterns rather than a model call: a pre-flight that
needs a network round trip is a pre-flight people turn off.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Sequence

from ..schemas.task import TaskCreate

#: Wording that means the task will change something outside the user's head.
SIDE_EFFECT_WORDS = (
    "배포",
    "발행",
    "업로드",
    "게시",
    "결제",
    "구매",
    "주문",
    "송금",
    "이체",
    "전송",
    "삭제",
    "해지",
    "탈퇴",
    "계약",
    "예약",
)

#: A named destination answers "where" without asking.
DESTINATION_WORDS = (
    "인스타그램",
    "인스타",
    "유튜브",
    "틱톡",
    "블로그",
    "스레드",
    "링크드인",
    "엑스",
    "트위터",
    "스토어",
    "앱스토어",
    "플레이스토어",
    "서버",
    "홈페이지",
    "사이트",
    "웹사이트",
    "도메인",
    "채널",
    "계좌",
    "카드",
    "이메일",
    "메일",
    "슬랙",
    "노션",
    "깃허브",
    "aws",
    "render",
    "vercel",
    "docker",
    "로컬",
)

MONEY_WORDS = ("결제", "구매", "구독", "예산", "가격", "비용", "환불", "결제수단")

VAGUE_SCOPE_WORDS = ("아무거나", "알아서", "전부", "모두", "다 해", "전체적으로")

IRREVERSIBLE_WORDS = ("삭제", "해지", "탈퇴", "초기화", "덮어쓰기")

_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")

MIN_USEFUL_BRIEF = 15


@dataclass(frozen=True)
class ClarifyingQuestion:
    """One thing worth settling before the agent starts."""

    id: str
    question: str
    why: str
    field: str = "description"
    options: tuple[str, ...] = ()
    required: bool = True

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "field": self.field,
            "question": self.question,
            "why": self.why,
            "options": list(self.options),
            "required": self.required,
        }


@dataclass(frozen=True)
class Clarification:
    """The questions, if any, and a one-line reason the caller can show."""

    needed: bool
    questions: tuple[ClarifyingQuestion, ...]
    reason: str

    def as_dict(self) -> dict:
        return {
            "needed": self.needed,
            "reason": self.reason,
            "questions": [question.as_dict() for question in self.questions],
        }


def _has(text: str, words: Sequence[str]) -> bool:
    return any(word in text for word in words)


def _mentions_number(text: str) -> bool:
    return bool(_NUMBER_RE.search(text))


def check(payload: TaskCreate) -> Clarification:
    """Read the task as written and return what a careful colleague would ask."""
    if not payload.auto_run:
        # Nothing executes now: the operator is still editing, so there is
        # nothing to interrupt.
        return Clarification(False, (), "")

    text = " ".join([payload.title, payload.description, *payload.constraints]).strip()
    lowered = text.lower()
    questions: list[ClarifyingQuestion] = []

    if (
        len(payload.description.strip()) < MIN_USEFUL_BRIEF
        and not payload.success_criteria
    ):
        questions.append(
            ClarifyingQuestion(
                id="brief",
                question="무엇을 어디에 만들면 끝인지 한 문장으로 적어 주세요.",
                why="지금 설명으로는 결과물의 모양이 정해지지 않아, 만든 것이 맞는지 판단할 수 없습니다.",
                options=(
                    "웹사이트·앱을 만든다",
                    "문서·자료를 조사해 정리한다",
                    "글·영상을 기획해 초안을 만든다",
                    "코드를 고치거나 자동화한다",
                ),
            )
        )

    if _has(lowered, SIDE_EFFECT_WORDS) and not _has(lowered, DESTINATION_WORDS):
        questions.append(
            ClarifyingQuestion(
                id="destination",
                question="어디에 하면 되는지 알려 주세요. (예: 인스타그램 릴스, 회사 서버, 개인 노션)",
                why="발행·배포·전송은 되돌리기 어려운 단계라, 대상이 정해져야 준비만 하고 멈출 수 있습니다.",
                options=("인스타그램", "유튜브 쇼츠", "틱톡", "개인 서버", "아직 정하지 않음"),
            )
        )

    if _has(lowered, MONEY_WORDS) and not _mentions_number(lowered):
        questions.append(
            ClarifyingQuestion(
                id="budget",
                question="써도 되는 금액의 상한이 있나요?",
                why="돈이 나가는 일은 상한이 없으면 멈출 지점을 정할 수 없습니다. 0원이면 무료 방법만 찾습니다.",
                options=("0원 (무료만)", "3만 원 이하", "10만 원 이하", "정하지 않음"),
            )
        )

    if _has(lowered, IRREVERSIBLE_WORDS) and len(payload.description.strip()) < 40:
        questions.append(
            ClarifyingQuestion(
                id="deletion_scope",
                question="지우거나 바꿀 대상의 범위를 알려 주세요. (예: 지난달 임시 파일만)",
                why="삭제·해지는 되돌릴 수 없어서, 범위가 확인되기 전에는 실행하지 않습니다.",
                options=("일부만 (목록을 지정)", "전체", "백업 후 진행"),
            )
        )

    if _has(lowered, VAGUE_SCOPE_WORDS) and not payload.constraints:
        questions.append(
            ClarifyingQuestion(
                id="scope",
                question="제가 정해도 되는 부분과, 꼭 지켜야 할 기준을 나눠 주세요.",
                why="‘알아서’에는 취향이 들어갑니다. 기준이 있으면 제가 임의로 정하지 않습니다.",
                options=("전부 맡김 (결과만 확인)", "하고 싶은 것 금지 사항을 적겠음"),
            )
        )

    unique: list[ClarifyingQuestion] = []
    seen: set[str] = set()
    for question in questions:
        if question.id in seen:
            continue
        seen.add(question.id)
        unique.append(question)

    capped = tuple(unique[:4])
    if not capped:
        return Clarification(False, (), "")
    return Clarification(
        True,
        capped,
        f"시작하기 전에 {len(capped)}가지만 확인하면 됩니다.",
    )


__all__ = [
    "Clarification",
    "ClarifyingQuestion",
    "check",
    "DESTINATION_WORDS",
    "IRREVERSIBLE_WORDS",
    "MONEY_WORDS",
    "SIDE_EFFECT_WORDS",
    "VAGUE_SCOPE_WORDS",
]
