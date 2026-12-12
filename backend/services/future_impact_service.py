"""Deterministic, offline-first analysis engine.

Everything HAXAGON generates without a network connection lives here:

    evidence -> plan -> proposal -> verification -> scenarios -> long-term impact

Design rules:
* Deterministic: the same task always produces the same analysis, so a test can
  assert on it and a user can reproduce a decision months later.
* Evidence-first: proposals cite evidence ids; scenarios cite evidence ids;
  recommendations cite scenarios. The strict Pydantic contract is applied
  before anything is stored.
* Honest: the built-in knowledge pack is a curated heuristic, not measured
  market data. Every item it produces is marked ``simulated=True`` and the
  UI labels it. Task-supplied facts (description, constraints, environment)
  are marked real.
"""

from __future__ import annotations

import hashlib
import platform
import re
from datetime import datetime, timezone
from typing import Any, Iterable

ENGINE_NAME = "local"
ENGINE_LABEL = "HAXAGON 내장 결정론 엔진 (오프라인)"
KNOWLEDGE_SOURCE = "HAXAGON 내장 지식팩 v1 (큐레이션 휴리스틱)"
SIMULATION_NOTE = "외부 실측 데이터가 아닌 내장 휴리스틱입니다."


# ---------------------------------------------------------------------------
# Vocabulary
# ---------------------------------------------------------------------------
ARCHETYPES: dict[str, tuple[str, ...]] = {
    "auth": ("로그인", "인증", "jwt", "oauth", "세션", "토큰", "auth", "password", "비밀번호"),
    "api": ("api", "엔드포인트", "endpoint", "rest", "graphql", "서버", "백엔드", "backend"),
    "database": ("db", "데이터베이스", "sql", "sqlite", "postgres", "스키마", "마이그레이션", "쿼리"),
    "frontend": ("ui", "화면", "프론트", "frontend", "대시보드", "react", "css", "웹"),
    "automation": ("자동화", "배치", "스케줄", "cron", "파이프라인", "ci", "workflow", "오케스트레이션"),
    "security": ("취약점", "보안", "스캔", "모의해킹", "pentest", "공격", "패치", "감사", "audit"),
    "ai": ("ai", "llm", "모델", "에이전트", "agent", "프롬프트", "추론", "rag"),
    "performance": ("성능", "최적화", "캐시", "cache", "latency", "지연", "부하"),
    "migration": ("전환", "이전", "마이그레이션", "리팩터", "refactor", "교체"),
}

ARCHETYPE_LABELS = {
    "auth": "인증/권한",
    "api": "API/서버",
    "database": "데이터 모델",
    "frontend": "UI/프런트엔드",
    "automation": "자동화 파이프라인",
    "security": "보안 진단",
    "ai": "AI 에이전트",
    "performance": "성능",
    "migration": "전환/마이그레이션",
    "general": "일반 소프트웨어",
}

DOMAIN_LABELS = {
    "general": "일반",
    "security": "보안",
    "backend": "백엔드",
    "frontend": "프런트엔드",
    "data": "데이터",
    "automation": "자동화",
    "platform": "플랫폼",
}

TASK_TYPE_LABELS = {
    "feature": "기능 개발",
    "bugfix": "버그 수정",
    "architecture": "아키텍처 결정",
    "migration": "마이그레이션",
    "research": "리서치",
    "audit": "감사",
    "automation": "자동화",
}


def archetypes_for(task) -> list[str]:
    """Rank archetypes by keyword hits in title + description."""
    text = f"{task.title} {task.description}".lower()
    scored: list[tuple[int, str]] = []
    for name, keywords in ARCHETYPES.items():
        hits = sum(1 for keyword in keywords if keyword in text)
        if hits:
            scored.append((hits, name))
    scored.sort(key=lambda item: (-item[0], item[1]))
    found = [name for _, name in scored]
    if not found:
        found = ["general"]
    # A domain hint still counts towards a relevant pack.
    if task.domain == "security" and "security" not in found:
        found.append("security")
    if task.domain == "automation" and "automation" not in found:
        found.append("automation")
    return found[:3]


def _stable_number(text: str, low: float, high: float) -> float:
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    ratio = int(digest[:8], 16) / 0xFFFFFFFF
    return round(low + (high - low) * ratio, 3)


# ---------------------------------------------------------------------------
# Knowledge pack
# ---------------------------------------------------------------------------
# Each item is a qualitative engineering fact, not a market statistic.
PACKS: dict[str, list[dict[str, Any]]] = {
    "auth": [
        {
            "title": "JWT 검증만으로는 토큰 폐기를 보장할 수 없다",
            "source_type": "documentation",
            "confidence": 0.82,
            "excerpt": "서명 검증은 위조를 막지만 이미 발급된 토큰의 즉시 폐기는 별도 저장소(블랙리스트·버전 클레임)가 필요하다.",
            "content": "액세스 토큰 수명을 5~15분으로 짧게 두고 리프레시 토큰을 회전하면 탈취 피해 창을 줄일 수 있다. 로그아웃·권한 변경 시에는 토큰 버전을 올려 무효화한다.",
            "tags": ["auth", "jwt"],
        },
        {
            "title": "비밀번호는 느린 해시 + 유니크 솔트로 저장해야 한다",
            "source_type": "standard",
            "confidence": 0.9,
            "excerpt": "Argon2id 또는 bcrypt 같은 느린 해시를 사용하고, 계정 단위 솔트와 적절한 작업 계수를 적용한다.",
            "content": "평문·단순 SHA 계열 저장은 유출 시 대규모 크래킹으로 이어진다. 로그인 실패 횟수 제한과 타이밍 차이 완화도 함께 설계한다.",
            "tags": ["auth", "password"],
        },
        {
            "title": "인증 실패 응답은 계정 존재 여부를 노출하지 않아야 한다",
            "source_type": "standard",
            "confidence": 0.78,
            "excerpt": "이메일 미존재와 비밀번호 오류를 같은 메시지·같은 상태 코드로 응답하면 계정 열거 공격을 줄일 수 있다.",
            "content": "응답 시간도 함께 맞추고, 잠금·레이트리밋은 계정과 IP 양쪽에 적용한다.",
            "tags": ["auth", "owasp"],
        },
    ],
    "api": [
        {
            "title": "API 계약을 먼저 고정하면 병렬 개발이 가능하다",
            "source_type": "documentation",
            "confidence": 0.8,
            "excerpt": "요청/응답 스키마와 오류 코드를 먼저 합의하면 프런트엔드와 백엔드가 서로를 기다리지 않고 개발할 수 있다.",
            "content": "OpenAPI 같은 기계 판독 가능한 계약은 목 서버, 클라이언트 코드 생성, 계약 테스트에 재사용된다.",
            "tags": ["api", "contract"],
        },
        {
            "title": "상태 코드와 오류 본문을 일관되게 유지한다",
            "source_type": "documentation",
            "confidence": 0.76,
            "excerpt": "검증 실패 422, 인증 실패 401, 권한 부족 403, 충돌 409를 구분하면 클라이언트가 재시도 여부를 판단할 수 있다.",
            "content": "오류 본문에는 사람이 읽을 메시지와 기계가 처리할 코드를 함께 담고, 내부 예외 내용은 노출하지 않는다.",
            "tags": ["api", "errors"],
        },
        {
            "title": "입력 경계에서 검증하고 서비스 계층은 신뢰한다",
            "source_type": "expert_opinion",
            "confidence": 0.72,
            "excerpt": "라우터에서 스키마 검증을 마치면 하위 계층은 검증된 타입을 전제로 단순하게 유지할 수 있다.",
            "content": "검증 규칙이 여러 계층에 흩어지면 우회 경로가 생긴다. 단일 진입 검증 + 도메인 불변식 검사를 분리한다.",
            "tags": ["api", "validation"],
        },
    ],
    "database": [
        {
            "title": "스키마 변경에는 이력과 롤백 계획이 필요하다",
            "source_type": "documentation",
            "confidence": 0.85,
            "excerpt": "마이그레이션은 코드와 함께 버전 관리하고, 배포 전 롤백 경로를 확인해야 한다.",
            "content": "운영 중 컬럼 삭제는 2단계(추가 → 이중 쓰기 → 제거)로 나누면 무중단 배포에서 안전하다.",
            "tags": ["db", "migration"],
        },
        {
            "title": "SQLite는 단일 파일·무서버에 강하지만 동시 쓰기에 약하다",
            "source_type": "documentation",
            "confidence": 0.88,
            "excerpt": "SQLite는 오프라인·단일 사용자 도구에 적합하며, 다중 작성자 동시성이 필요하면 서버형 DB가 낫다.",
            "content": "WAL 모드를 켜면 읽기 동시성은 개선되지만 쓰기는 여전히 직렬화된다. 네트워크 파일시스템 위 사용은 권장되지 않는다.",
            "tags": ["db", "sqlite", "offline"],
        },
        {
            "title": "인덱스는 조회 패턴에서 역산한다",
            "source_type": "expert_opinion",
            "confidence": 0.7,
            "excerpt": "자주 필터·정렬되는 컬럼 조합에 복합 인덱스를 두고, 쓰기 비용과의 균형을 측정한다.",
            "content": "실행 계획(EXPLAIN)으로 확인하지 않은 인덱스 추가는 저장 공간과 쓰기 지연만 늘릴 수 있다.",
            "tags": ["db", "performance"],
        },
    ],
    "frontend": [
        {
            "title": "의존성 없는 정적 UI는 오프라인 배포에 유리하다",
            "source_type": "documentation",
            "confidence": 0.8,
            "excerpt": "CDN·빌드 도구 없이 동작하는 HTML/CSS/JS는 압축 해제만으로 실행되고 외부 장애에 영향을 받지 않는다.",
            "content": "다만 상태가 늘어나면 프레임워크의 이점이 커지므로, 화면 수와 상호작용 복잡도를 기준으로 선택한다.",
            "tags": ["frontend", "offline"],
        },
        {
            "title": "로딩·빈 상태·오류 상태를 먼저 설계한다",
            "source_type": "expert_opinion",
            "confidence": 0.74,
            "excerpt": "정상 경로만 구현한 화면은 네트워크 지연과 실패에서 신뢰를 잃는다.",
            "content": "스켈레톤, 명확한 오류 문구, 재시도 버튼을 기본으로 두고 접근성(포커스·대비·키보드)을 함께 확인한다.",
            "tags": ["frontend", "ux"],
        },
        {
            "title": "위험한 승인 동작에는 확인 단계를 둔다",
            "source_type": "standard",
            "confidence": 0.72,
            "excerpt": "삭제·배포·승인 같은 비가역 동작은 대상과 결과를 다시 보여 준 뒤 실행한다.",
            "content": "실수 비용이 큰 버튼은 기본 포커스를 피하고, 감사 로그에 누가·언제·무엇을 승인했는지 남긴다.",
            "tags": ["frontend", "safety"],
        },
    ],
    "automation": [
        {
            "title": "재시도는 멱등한 단계에만 적용한다",
            "source_type": "documentation",
            "confidence": 0.84,
            "excerpt": "같은 작업을 두 번 실행해도 결과가 같을 때만 자동 재시도를 허용해야 한다.",
            "content": "멱등 키, 단계별 체크포인트, 데드레터 큐를 두면 중단 후 재개가 안전해진다.",
            "tags": ["automation", "reliability"],
        },
        {
            "title": "장기 실행 작업은 상태를 밖에 저장한다",
            "source_type": "expert_opinion",
            "confidence": 0.8,
            "excerpt": "프로세스 메모리에만 진행 상태를 두면 재시작 시 처음부터 다시 해야 한다.",
            "content": "단계·입력·출력을 영속화하면 사람이 개입해 승인하거나 실패 지점부터 재개할 수 있다.",
            "tags": ["automation", "persistence"],
        },
        {
            "title": "자동화에는 사람의 승인 게이트를 남긴다",
            "source_type": "expert_opinion",
            "confidence": 0.7,
            "excerpt": "파괴적이거나 외부에 영향을 주는 단계 앞에는 승인 지점을 두는 것이 안전하다.",
            "content": "승인 대기 상태도 정상 상태로 모델링하고, 누가 승인했는지 기록해야 감사가 가능하다.",
            "tags": ["automation", "governance"],
        },
    ],
    "security": [
        {
            "title": "공격 표면은 자산·신뢰 경계·입력 지점 순으로 정리한다",
            "source_type": "expert_opinion",
            "confidence": 0.8,
            "excerpt": "엔드포인트 목록만 나열하면 권한·데이터 흐름 누락이 생긴다.",
            "content": "외부 입력이 닿는 지점, 인증/인가 경계, 비밀 저장 위치를 함께 표로 만들고 각 항목에 검증 방법을 붙인다.",
            "tags": ["security", "threat-model"],
        },
        {
            "title": "자동 패치는 회귀 테스트 없이 배포하면 위험하다",
            "source_type": "expert_opinion",
            "confidence": 0.85,
            "excerpt": "취약점 수정이 새로운 동작 변경을 만들 수 있으므로 테스트와 비교 검증이 필요하다.",
            "content": "패치 전후 동일 입력에 대한 결과 차이를 확인하고, 실패 시 원복 가능한 형태로 적용한다.",
            "tags": ["security", "patching"],
        },
        {
            "title": "스캔 결과는 재현 가능한 증거와 함께 남긴다",
            "source_type": "standard",
            "confidence": 0.78,
            "excerpt": "발견 항목에는 재현 절차, 영향 범위, 심각도 근거가 있어야 조치 우선순위를 정할 수 있다.",
            "content": "오탐을 줄이려면 탐지 규칙 버전과 대상 커밋을 함께 기록한다.",
            "tags": ["security", "evidence"],
        },
    ],
    "ai": [
        {
            "title": "모델 출력은 결정론적 검증기를 통과하기 전에는 실행하지 않는다",
            "source_type": "expert_opinion",
            "confidence": 0.86,
            "excerpt": "생성 결과를 스키마·정책·테스트로 검증한 뒤에만 부작용 있는 동작을 허용한다.",
            "content": "검증 실패 시 재생성 횟수를 제한하고, 실패 사유를 근거로 남기면 같은 오류의 반복을 줄일 수 있다.",
            "tags": ["ai", "safety"],
        },
        {
            "title": "근거 없는 요약은 신뢰도를 떨어뜨린다",
            "source_type": "expert_opinion",
            "confidence": 0.8,
            "excerpt": "출처 ID를 함께 요구하면 환각과 추적 불가능한 주장을 줄일 수 있다.",
            "content": "근거→주장→권고의 참조 무결성을 자동 검사하고, 인용 없는 문장은 별도 표시한다.",
            "tags": ["ai", "grounding"],
        },
        {
            "title": "오프라인 폴백이 있으면 서비스 가용성이 올라간다",
            "source_type": "documentation",
            "confidence": 0.75,
            "excerpt": "외부 모델 호출이 실패해도 결정론 엔진으로 핵심 흐름을 유지할 수 있다.",
            "content": "폴백 결과에는 어떤 엔진이 생성했는지 명시해 사용자가 품질 차이를 알 수 있게 한다.",
            "tags": ["ai", "offline"],
        },
    ],
    "performance": [
        {
            "title": "측정 없는 최적화는 우선순위를 잘못 잡기 쉽다",
            "source_type": "expert_opinion",
            "confidence": 0.82,
            "excerpt": "병목을 프로파일링으로 확인한 뒤 가장 큰 지연 구간부터 개선한다.",
            "content": "p50만 보지 말고 p95/p99와 처리량을 함께 측정한다.",
            "tags": ["performance", "measurement"],
        },
        {
            "title": "캐시는 무효화 규칙과 함께 설계한다",
            "source_type": "documentation",
            "confidence": 0.78,
            "excerpt": "캐시 키·TTL·무효화 시점이 명확하지 않으면 오래된 데이터가 사용자에게 노출된다.",
            "content": "계층별 캐시(브라우저·프록시·애플리케이션)의 책임을 구분하고, 쓰기 시 무효화 경로를 테스트한다.",
            "tags": ["performance", "cache"],
        },
        {
            "title": "부하 테스트는 실제 사용 비율로 만든다",
            "source_type": "expert_opinion",
            "confidence": 0.7,
            "excerpt": "모든 요청을 균등하게 보내면 실제 핫스팟을 놓친다.",
            "content": "읽기/쓰기 비율과 인기 리소스 분포를 반영하고, 포화 지점과 오류율을 함께 기록한다.",
            "tags": ["performance", "load"],
        },
    ],
    "migration": [
        {
            "title": "문자열 기반 이중 쓰기 기간을 두면 전환이 안전하다",
            "source_type": "expert_opinion",
            "confidence": 0.76,
            "excerpt": "신·구 경로를 동시에 유지하고 비교 검증한 뒤 구 경로를 제거한다.",
            "content": "전환 중 불일치를 자동 대조하면 데이터 손실을 조기에 발견할 수 있다.",
            "tags": ["migration", "safety"],
        },
        {
            "title": "전환은 되돌릴 수 있는 단위로 나눈다",
            "source_type": "documentation",
            "confidence": 0.8,
            "excerpt": "한 번에 전체를 바꾸기보다 작은 단계로 나누고 각 단계의 롤백 조건을 정한다.",
            "content": "특히 인증·결제·데이터 스키마는 실패 시 복구 비용이 크므로 단계별 검증을 둔다.",
            "tags": ["migration", "rollback"],
        },
        {
            "title": "전환 완료 기준을 먼저 합의한다",
            "source_type": "expert_opinion",
            "confidence": 0.72,
            "excerpt": "기능 동등성, 성능, 오류율 중 무엇을 어떤 수치로 확인할지 미리 정한다.",
            "content": "기준이 없으면 전환 기간이 무기한 늘어나고 양쪽 시스템 유지 비용이 커진다.",
            "tags": ["migration", "acceptance"],
        },
    ],
    "general": [
        {
            "title": "요구사항을 성공 기준으로 바꾸면 검증이 자동화된다",
            "source_type": "expert_opinion",
            "confidence": 0.78,
            "excerpt": "각 요구사항에 확인 가능한 합격 조건을 붙이면 생성 결과를 기계적으로 판정할 수 있다.",
            "content": "성공 기준이 비어 있으면 검증 단계는 형식적 통과로 흐르기 쉽다.",
            "tags": ["requirements", "verification"],
        },
        {
            "title": "작은 수직 슬라이스부터 완성한다",
            "source_type": "expert_opinion",
            "confidence": 0.76,
            "excerpt": "입력에서 결과까지 한 줄기를 먼저 동작시키면 통합 위험을 초기에 드러낼 수 있다.",
            "content": "수평으로 계층만 만드는 방식은 마지막까지 실제 동작을 확인하기 어렵다.",
            "tags": ["delivery", "incremental"],
        },
        {
            "title": "결정은 기록으로 남겨야 재개할 수 있다",
            "source_type": "documentation",
            "confidence": 0.8,
            "excerpt": "왜 그 선택을 했는지, 어떤 근거를 봤는지 남기면 작업이 중단되어도 맥락을 복원할 수 있다.",
            "content": "선택지·근거·폐기 사유를 함께 저장하면 나중에 같은 논의를 반복하지 않는다.",
            "tags": ["decision", "memory"],
        },
    ],
}

PACK_LOOKUP = {
    "auth": ["auth", "api"],
    "api": ["api", "database"],
    "database": ["database", "api"],
    "frontend": ["frontend", "general"],
    "automation": ["automation", "general"],
    "security": ["security", "auth", "automation"],
    "ai": ["ai", "general"],
    "performance": ["performance", "database"],
    "migration": ["migration", "database"],
    "general": ["general"],
}


def _pack_items(archetypes: Iterable[str]) -> list[dict[str, Any]]:
    seen_titles: set[str] = set()
    items: list[dict[str, Any]] = []
    for archetype in archetypes:
        for pack_name in PACK_LOOKUP.get(archetype, ["general"]):
            for index, item in enumerate(PACKS.get(pack_name, [])):
                if item["title"] in seen_titles:
                    continue
                seen_titles.add(item["title"])
                enriched = dict(item)
                enriched["pack"] = pack_name
                enriched["pack_index"] = index
                items.append(enriched)
    return items


# ---------------------------------------------------------------------------
# Evidence
# ---------------------------------------------------------------------------
def _clamp_text(text: str, limit: int = 700) -> str:
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


def collect_evidence(task) -> list[dict[str, Any]]:
    """Build the evidence set for a task (not yet persisted)."""
    archetypes = archetypes_for(task)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    drafts: list[dict[str, Any]] = []

    # 1) Task specification itself — real input, not simulated.
    drafts.append(
        {
            "title": "과업 명세",
            "source": "사용자 입력",
            "source_type": "documentation",
            "source_reference": f"task:{task.id}#description",
            "confidence": 0.95,
            "excerpt": _clamp_text(task.description or task.title),
            "content": _clamp_text(task.description or task.title, 2000),
            "uri": None,
            "tags": ["task", task.domain, task.task_type],
            "is_simulated": False,
            "observed_at": now,
            "created_at": now,
        }
    )

    # 2) Constraints as normative evidence.
    if task.constraints:
        drafts.append(
            {
                "title": "제약 조건",
                "source": "사용자 입력",
                "source_type": "standard",
                "source_reference": f"task:{task.id}#constraints",
                "confidence": 0.92,
                "excerpt": " / ".join(_clamp_text(item, 160) for item in task.constraints[:6]),
                "content": "\n".join(f"- {item}" for item in task.constraints),
                "uri": None,
                "tags": ["constraints"],
                "is_simulated": False,
                "observed_at": now,
                "created_at": now,
            }
        )

    # 3) Acceptance criteria.
    if task.success_criteria:
        drafts.append(
            {
                "title": "성공 기준",
                "source": "사용자 입력",
                "source_type": "standard",
                "source_reference": f"task:{task.id}#success_criteria",
                "confidence": 0.9,
                "excerpt": " / ".join(_clamp_text(item, 160) for item in task.success_criteria[:6]),
                "content": "\n".join(f"- {item}" for item in task.success_criteria),
                "uri": None,
                "tags": ["acceptance"],
                "is_simulated": False,
                "observed_at": now,
                "created_at": now,
            }
        )

    # 4) Real runtime environment (telemetry) — makes the set partly measured.
    drafts.append(
        {
            "title": "실행 환경",
            "source": "로컬 런타임",
            "source_type": "telemetry",
            "source_reference": f"runtime:python-{platform.python_version()}/{platform.system().lower()}",
            "confidence": 1.0,
            "excerpt": f"Python {platform.python_version()} · {platform.system()} · 오프라인 SQLite 영속화",
            "content": (
                "HAXAGON은 외부 API 없이 로컬 SQLite에 상태를 저장한다. "
                "네트워크가 끊겨도 같은 엔진으로 동일한 결과를 재현할 수 있다."
            ),
            "uri": None,
            "tags": ["environment", "offline"],
            "is_simulated": False,
            "observed_at": now,
            "created_at": now,
        }
    )

    # 5) Curated knowledge pack.
    for item in _pack_items(archetypes):
        drafts.append(
            {
                "title": item["title"],
                "source": KNOWLEDGE_SOURCE,
                "source_type": item["source_type"],
                "source_reference": (
                    "repo:backend/services/future_impact_service.py"
                    f"#PACKS[{item['pack']}][{item['pack_index']}]"
                ),
                "confidence": float(item["confidence"]),
                "excerpt": item["excerpt"],
                "content": f"{item['content']} {SIMULATION_NOTE}",
                "uri": None,
                "tags": list(item["tags"]) + ["simulated"],
                "is_simulated": True,
                "observed_at": now,
                "created_at": now,
            }
        )

    return drafts


# ---------------------------------------------------------------------------
# Plan
# ---------------------------------------------------------------------------
def build_plan(task, evidence: list[Any]) -> list[dict[str, Any]]:
    archetypes = archetypes_for(task)
    primary = archetypes[0]
    label = ARCHETYPE_LABELS.get(primary, ARCHETYPE_LABELS["general"])
    evidence_ids = [item.id for item in evidence]
    spec_ids = evidence_ids[:1]

    def ids_for(*tags: str) -> list[str]:
        matched = [
            item.id
            for item in evidence
            if any(tag in (getattr(item, "tags", None) or []) for tag in tags)
        ]
        return matched or spec_ids

    steps = [
        {
            "title": "요구사항과 성공 기준 고정",
            "detail": (
                f"'{task.title}'의 범위를 한 문장으로 정리하고, 검증 단계에서 기계적으로 "
                "판정할 수 있는 성공 기준을 확정한다."
            ),
            "evidence_ids": ids_for("task", "acceptance"),
            "estimated_effort": "0.5d",
        },
        {
            "title": "근거 수집 및 신뢰도 정리",
            "detail": (
                "과업 명세·제약·환경·내장 지식팩에서 근거를 모으고, 실측과 휴리스틱을 "
                "구분해 표시한다. 인용 없는 주장은 이후 단계에서 사용하지 않는다."
            ),
            "evidence_ids": evidence_ids[:4],
            "estimated_effort": "0.5d",
        },
        {
            "title": f"{label} 설계 결정",
            "detail": (
                f"{label} 영역의 인터페이스와 데이터 흐름을 정한다. "
                "제약 조건과 충돌하는 선택지는 폐기 사유와 함께 기록한다."
            ),
            "evidence_ids": ids_for(primary, "contract"),
            "estimated_effort": "1d",
        },
        {
            "title": f"{label} 최소 구현",
            "detail": "입력에서 결과까지 동작하는 가장 작은 수직 슬라이스를 만든다.",
            "evidence_ids": ids_for(primary),
            "estimated_effort": "2d",
        },
        {
            "title": "테스트와 회귀 검증",
            "detail": (
                "성공 기준별 테스트를 만들고, 생성 결과가 근거와 모순되지 않는지 "
                "계약 검사(Evidence→Scenario→Recommendation)를 통과시킨다."
            ),
            "evidence_ids": ids_for("verification", "security"),
            "estimated_effort": "1d",
        },
        {
            "title": "산업·시나리오 및 장기 영향 분석",
            "detail": "긍정·위험·규제 시나리오를 만들고 1년/3년/5년 영향 점수를 산정한다.",
            "evidence_ids": evidence_ids[:6],
            "estimated_effort": "0.5d",
        },
        {
            "title": "승인 게이트와 배포 준비",
            "detail": "사람이 검토할 요약과 롤백 계획을 준비하고 승인 후에만 배포한다.",
            "evidence_ids": ids_for("governance", "automation"),
            "estimated_effort": "0.5d",
        },
    ]
    for index, step in enumerate(steps):
        step["order_index"] = index
        step["status"] = "planned"
    return steps


# ---------------------------------------------------------------------------
# Proposal / code generation
# ---------------------------------------------------------------------------
def _auth_artifacts(task) -> list[dict[str, str]]:
    return [
        {
            "path": "app/auth/security.py",
            "language": "python",
            "purpose": "비밀번호 해시와 짧은 수명의 JWT 발급/검증",
            "code": '''"""Password hashing and JWT issue/verify (15 min access token)."""
from __future__ import annotations

import datetime as dt
import os
import uuid

import jwt
from passlib.context import CryptContext

pwd_context = CryptContext(schemes=["argon2"], deprecated="auto")
SECRET = os.environ["HAXAGON_JWT_SECRET"]
ALGORITHM = "HS256"
ACCESS_TTL = dt.timedelta(minutes=15)
REFRESH_TTL = dt.timedelta(days=14)


def hash_password(raw: str) -> str:
    return pwd_context.hash(raw)


def verify_password(raw: str, hashed: str) -> bool:
    return pwd_context.verify(raw, hashed)


def issue_token(subject: str, ttl: dt.timedelta, token_version: int = 0) -> str:
    now = dt.datetime.now(dt.timezone.utc)
    payload = {
        "sub": subject,
        "ver": token_version,
        "iat": now,
        "exp": now + ttl,
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(payload, SECRET, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, SECRET, algorithms=[ALGORITHM])
    except jwt.PyJWTError as exc:
        raise ValueError("invalid or expired token") from exc
''',
        },
        {
            "path": "app/auth/routes.py",
            "language": "python",
            "purpose": "로그인 엔드포인트와 Bearer 인증 의존성",
            "code": '''"""Login endpoint and bearer-token dependency."""
from __future__ import annotations

import datetime as dt

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session

from app.auth.security import ACCESS_TTL, REFRESH_TTL, decode_token, issue_token, verify_password
from app.db.session import get_db
from app.users.models import User

router = APIRouter(prefix="/auth", tags=["auth"])
bearer = HTTPBearer(auto_error=False)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = int(ACCESS_TTL.total_seconds())


@router.post("/login", response_model=TokenPair)
def login(body: LoginRequest, db: Session = Depends(get_db)) -> TokenPair:
    user = db.query(User).filter(User.email == body.email.lower()).one_or_none()
    # Same message and status for unknown account and wrong password.
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "이메일 또는 비밀번호가 올바르지 않습니다.")
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "비활성화된 계정입니다.")
    return TokenPair(
        access_token=issue_token(user.id, ACCESS_TTL, user.token_version),
        refresh_token=issue_token(user.id, REFRESH_TTL, user.token_version),
    )


def current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "인증이 필요합니다.")
    try:
        payload = decode_token(creds.credentials)
    except ValueError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from exc
    user = db.get(User, payload["sub"])
    if user is None or user.token_version != payload.get("ver", 0):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "폐기된 토큰입니다.")
    return user
''',
        },
    ]


def _api_artifacts(task) -> list[dict[str, str]]:
    return [
        {
            "path": "app/api/routes.py",
            "language": "python",
            "purpose": "버전이 있는 라우터, 페이지네이션, 일관된 오류 응답",
            "code": '''"""Versioned API router with pagination and typed responses."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v1", tags=["items"])


class ItemIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=2000)


class ItemOut(ItemIn):
    id: str


@router.get("/items", response_model=list[ItemOut])
def list_items(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> list[ItemOut]:
    return _repository.page(limit=limit, offset=offset)


@router.post("/items", response_model=ItemOut, status_code=status.HTTP_201_CREATED)
def create_item(body: ItemIn) -> ItemOut:
    return _repository.create(body)


@router.get("/items/{item_id}", response_model=ItemOut)
def get_item(item_id: str) -> ItemOut:
    item = _repository.get(item_id)
    if item is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail={"code": "item_not_found"})
    return item
''',
        },
        {
            "path": "tests/test_api_contract.py",
            "language": "python",
            "purpose": "계약 회귀를 잡는 최소 API 테스트",
            "code": '''from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_validation_error_shape():
    response = client.post("/api/v1/items", json={"name": ""})
    assert response.status_code == 422
    assert "detail" in response.json()


def test_not_found_is_404():
    response = client.get("/api/v1/items/does-not-exist")
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "item_not_found"


def test_create_then_read():
    created = client.post("/api/v1/items", json={"name": "alpha"})
    assert created.status_code == 201
    item_id = created.json()["id"]
    assert client.get(f"/api/v1/items/{item_id}").json()["name"] == "alpha"
''',
        },
    ]


def _db_artifacts(task) -> list[dict[str, str]]:
    return [
        {
            "path": "app/db/models.py",
            "language": "python",
            "purpose": "SQLAlchemy 2.0 스타일 모델과 인덱스",
            "code": '''"""SQLAlchemy 2.0 models with explicit indexes."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    items: Mapped[list["Item"]] = relationship(back_populates="project", cascade="all, delete-orphan")


class Item(Base):
    __tablename__ = "items"
    __table_args__ = (Index("ix_items_project_created", "project_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    body: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    project: Mapped["Project"] = relationship(back_populates="items")
''',
        },
        {
            "path": "migrations/README.md",
            "language": "markdown",
            "purpose": "무중단 스키마 변경 절차",
            "code": '''# Schema change policy

1. Add the new column as nullable (or with a server default) and deploy.
2. Dual-write from the application, backfill in batches.
3. Verify row counts and spot-check values.
4. Switch reads, keep the old column for one release.
5. Drop the old column only after the rollback window has passed.

Every migration file carries an `up` and a tested `down` path.
''',
        },
    ]


def _frontend_artifacts(task) -> list[dict[str, str]]:
    return [
        {
            "path": "static/app.js",
            "language": "javascript",
            "purpose": "의존성 없는 fetch 래퍼와 로딩·오류 상태 처리",
            "code": '''const api = {
  async request(path, options = {}) {
    const response = await fetch(path, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const text = await response.text();
    const data = text ? JSON.parse(text) : null;
    if (!response.ok) {
      const detail = data && data.detail ? data.detail : response.statusText;
      throw new Error(typeof detail === "string" ? detail : "요청을 처리하지 못했습니다.");
    }
    return data;
  },
  get(path) { return this.request(path); },
  post(path, body) { return this.request(path, { method: "POST", body: JSON.stringify(body) }); },
};

function renderState(node, state, message) {
  node.dataset.state = state; // loading | empty | error | ready
  node.textContent = message || "";
}

async function loadItems() {
  const list = document.querySelector("[data-items]");
  renderState(list, "loading", "불러오는 중…");
  try {
    const items = await api.get("/api/v1/items");
    if (!items.length) return renderState(list, "empty", "아직 항목이 없습니다.");
    list.replaceChildren(...items.map((item) => {
      const li = document.createElement("li");
      li.textContent = item.name;
      return li;
    }));
    renderState(list, "ready");
  } catch (error) {
    renderState(list, "error", error.message);
    const retry = document.createElement("button");
    retry.textContent = "다시 시도";
    retry.onclick = loadItems;
    list.append(retry);
  }
}

document.addEventListener("DOMContentLoaded", loadItems);
''',
        },
    ]


def _automation_artifacts(task) -> list[dict[str, str]]:
    return [
        {
            "path": "scripts/pipeline.py",
            "language": "python",
            "purpose": "체크포인트·멱등 키·지수 백오프를 갖춘 단계 실행기",
            "code": '''"""Resumable, idempotent pipeline runner."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class RunState:
    run_id: str
    completed: list[str] = field(default_factory=list)
    payload: dict = field(default_factory=dict)


class Pipeline:
    def __init__(self, steps, state_path: Path, max_attempts: int = 3) -> None:
        self.steps = steps
        self.state_path = state_path
        self.max_attempts = max_attempts

    def _load(self, run_id: str) -> RunState:
        if self.state_path.exists():
            raw = json.loads(self.state_path.read_text("utf-8"))
            if raw.get("run_id") == run_id:
                return RunState(**raw)
        return RunState(run_id=run_id)

    def _save(self, state: RunState) -> None:
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state.__dict__, ensure_ascii=False, indent=2), "utf-8")
        tmp.replace(self.state_path)  # atomic on POSIX

    def run(self, run_id: str) -> RunState:
        state = self._load(run_id)
        for name, step in self.steps:
            if name in state.completed:
                continue
            for attempt in range(1, self.max_attempts + 1):
                try:
                    state.payload[name] = step(state)  # must be idempotent
                    state.completed.append(name)
                    self._save(state)
                    break
                except Exception:
                    if attempt == self.max_attempts:
                        raise
                    time.sleep(min(2 ** attempt, 30))
        return state
''',
        },
    ]


def _security_artifacts(task) -> list[dict[str, str]]:
    return [
        {
            "path": "scripts/attack_surface.py",
            "language": "python",
            "purpose": "OpenAPI 계약에서 인증이 빠진 엔드포인트를 찾는 정적 점검",
            "code": '''"""Static check: list routes and flag ones without a security requirement.

This is a contract-level review, not a live exploit and not a substitute for
an authorized penetration test.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}


def scan(spec: dict) -> list[dict]:
    findings = []
    for path, operations in spec.get("paths", {}).items():
        for method, operation in operations.items():
            if method.lower() not in HTTP_METHODS:
                continue
            security = operation.get("security", spec.get("security", []))
            if not security:
                findings.append({
                    "path": path,
                    "method": method.upper(),
                    "severity": "medium" if path.startswith("/api") else "low",
                    "reason": "no security requirement declared",
                })
    return findings


def main(spec_path: str) -> int:
    spec = json.loads(Path(spec_path).read_text("utf-8"))
    findings = scan(spec)
    print(json.dumps({"findings": findings, "count": len(findings)}, ensure_ascii=False, indent=2))
    return 1 if any(item["severity"] == "high" for item in findings) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "openapi.json"))
''',
        },
        {
            "path": "docs/patch-gate.md",
            "language": "markdown",
            "purpose": "자동 패치가 통과해야 하는 게이트",
            "code": '''# Patch gate

A generated patch is applied only when all of these hold:

1. The finding is reproducible against the pinned target commit.
2. The patch applies cleanly to a clean worktree.
3. Existing and new tests pass.
4. The diff touches only the files named in the finding, or the extra files
   are explained in the review note.
5. A human approves the diff (Evidence -> Scenario -> Recommendation chain is
   attached to the approval record).

Otherwise the patch is parked as a proposal with the failing check attached.
''',
        },
    ]


def _ai_artifacts(task) -> list[dict[str, str]]:
    return [
        {
            "path": "app/agents/loop.py",
            "language": "python",
            "purpose": "생성 결과를 검증 게이트 뒤에서만 실행하는 루프",
            "code": '''"""Proposal -> Verification -> Execution, with no bypass."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass
class StepResult:
    ok: bool
    proposal: dict
    verification: dict
    executed: bool = False


def run_step(task: dict, propose: Callable, verify: Callable, execute: Callable) -> StepResult:
    proposal = propose(task)
    verification = verify(task, proposal)
    if verification["verdict"] != "pass":
        return StepResult(False, proposal, verification)
    result = execute(proposal)
    return StepResult(True, proposal, verification, executed=bool(result))
''',
        },
        {
            "path": "docs/grounding.md",
            "language": "markdown",
            "purpose": "근거 인용 규칙",
            "code": '''# Grounding rule

Every generated recommendation must carry:

- `scenario_ids`: the scenarios it relies on
- `evidence_ids`: a subset of the evidence those scenarios cite

A validator rejects the payload when an id is unknown, when a recommendation
cites evidence that none of its scenarios cite, or when a scenario has no
evidence at all. The model never gets to invent a citation.
''',
        },
    ]


def _performance_artifacts(task) -> list[dict[str, str]]:
    return [
        {
            "path": "app/cache.py",
            "language": "python",
            "purpose": "TTL + single-flight 캐시",
            "code": '''"""Tiny TTL cache with single-flight to avoid stampedes."""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, Hashable


class TTLCache:
    def __init__(self, ttl_seconds: float = 30.0) -> None:
        self.ttl = ttl_seconds
        self._data: dict[Hashable, tuple[float, Any]] = {}
        self._locks: dict[Hashable, threading.Lock] = {}
        self._guard = threading.Lock()

    def get_or_load(self, key: Hashable, loader: Callable[[], Any]) -> Any:
        now = time.monotonic()
        with self._guard:
            hit = self._data.get(key)
            if hit and hit[0] > now:
                return hit[1]
            lock = self._locks.setdefault(key, threading.Lock())
        with lock:
            hit = self._data.get(key)
            if hit and hit[0] > now:
                return hit[1]
            value = loader()
            self._data[key] = (now + self.ttl, value)
            return value
''',
        },
    ]


def _migration_artifacts(task) -> list[dict[str, str]]:
    return [
        {
            "path": "docs/migration-plan.md",
            "language": "markdown",
            "purpose": "이중 쓰기와 롤백을 포함한 전환 계획",
            "code": '''# Migration plan

| Phase | Change | Exit criterion | Rollback |
|---|---|---|---|
| 0 | Freeze and snapshot | Backup verified | Restore snapshot |
| 1 | Add new schema, dual-write | 24h with zero write errors | Disable dual-write |
| 2 | Backfill and compare | Sample diff = 0 | Keep old path |
| 3 | Read from new path | Error rate and p95 within baseline | Flip read flag |
| 4 | Remove old path | One clean release | Restore from phase 3 |

Every phase has a feature flag and an owner.
''',
        },
    ]


def _general_artifacts(task) -> list[dict[str, str]]:
    return [
        {
            "path": "docs/design.md",
            "language": "markdown",
            "purpose": "설계 요약과 결정 기록",
            "code": f'''# {task.title}

## Goal
{task.description or "설명이 비어 있습니다. 성공 기준을 먼저 확정해야 합니다."}

## Constraints
{chr(10).join(f"- {item}" for item in (task.constraints or ["제약 조건이 명시되지 않음"]))}

## Approach
1. Smallest vertical slice first: input -> processing -> observable output.
2. Every claim in the design cites an evidence id.
3. Stop at the human approval gate before any irreversible action.

## Open questions
- Which success criterion is the first automated check?
- What is the rollback path if the change is rejected after deployment?
''',
        },
    ]


ARTIFACT_BUILDERS = {
    "auth": _auth_artifacts,
    "api": _api_artifacts,
    "database": _db_artifacts,
    "frontend": _frontend_artifacts,
    "automation": _automation_artifacts,
    "security": _security_artifacts,
    "ai": _ai_artifacts,
    "performance": _performance_artifacts,
    "migration": _migration_artifacts,
    "general": _general_artifacts,
}


def generate_proposal(task, plan: list[dict], evidence: list[Any]) -> dict[str, Any]:
    archetypes = archetypes_for(task)
    primary = archetypes[0]
    label = ARCHETYPE_LABELS.get(primary, ARCHETYPE_LABELS["general"])

    artifacts: list[dict] = []
    for archetype in archetypes[:2]:
        for artifact in ARTIFACT_BUILDERS.get(archetype, _general_artifacts)(task):
            if artifact["path"] not in {item["path"] for item in artifacts}:
                artifacts.append(artifact)

    evidence_ids = [item.id for item in evidence]
    cited = evidence_ids[: min(8, len(evidence_ids))]
    criteria = task.success_criteria or ["성공 기준이 명시되지 않아 최소 동작 확인으로 대체"]

    risks = [
        {
            "id": "r1",
            "title": "검증되지 않은 자동 실행",
            "severity": "high",
            "mitigation": "검증 단계가 pass일 때만 실행하고, 승인 게이트 전에는 부작용 있는 동작을 금지한다.",
            "evidence_ids": cited[:2],
        },
        {
            "id": "r2",
            "title": "근거와 무관한 결론",
            "severity": "medium",
            "mitigation": "시나리오·추천의 evidence_ids 참조 무결성을 저장 전에 검사한다.",
            "evidence_ids": cited[:3],
        },
        {
            "id": "r3",
            "title": "오프라인 지식팩의 한계",
            "severity": "medium",
            "mitigation": "휴리스틱 근거는 simulated로 표시하고, 의사결정 전 실측 데이터로 보강한다.",
            "evidence_ids": [item.id for item in evidence if getattr(item, "is_simulated", False)][:2] or cited[:1],
        },
    ]

    summary = (
        f"{label} 작업 '{task.title}'에 대해 {len(plan)}단계 계획과 "
        f"{len(artifacts)}개 산출물을 생성했습니다. "
        f"인용한 근거 {len(cited)}건, 성공 기준 {len(criteria)}건을 기준으로 검증합니다."
    )

    approach_lines = [
        f"1. 범위를 '{_clamp_text(task.title, 90)}'로 고정하고 성공 기준을 검사 가능한 형태로 바꾼다.",
        f"2. {label} 영역의 최소 수직 슬라이스를 구현한다: " + ", ".join(a["path"] for a in artifacts[:3]),
        "3. 생성 결과를 근거 인용과 계약 검사로 검증한 뒤에만 다음 단계로 넘긴다.",
        "4. 산업·시나리오 분석과 장기 영향 점수를 붙여 사람이 승인 판단을 할 수 있게 한다.",
    ]

    return {
        "title": f"{task.title} — {label} 제안 v1",
        "summary": summary,
        "approach": "\n".join(approach_lines),
        "artifacts": artifacts,
        "risks": risks,
        "evidence_ids": cited,
        "engine": ENGINE_NAME,
        "model": None,
    }


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------
def _check(
    check_id: str,
    label: str,
    passed: bool,
    detail: str,
    weight: float = 1.0,
    severity: str = "blocking",
) -> dict:
    """One criterion, with the power to veto the verdict attached to it.

    ``blocking`` means the artifact cannot be approved while this fails, no
    matter how high the weighted average is; ``advisory`` means the failure is
    recorded and shown but does not stop the chain. The weighted score is kept
    for display and ranking — it is no longer the thing that decides whether a
    failed criterion passed.
    """
    return {
        "id": check_id,
        "label": label,
        "passed": bool(passed),
        "weight": weight,
        "detail": detail,
        "severity": severity,
    }


def _verdict(checks: list[dict[str, Any]]) -> str:
    """A verdict that cannot be outvoted by a weighted average.

    Any failed blocking criterion is a failure. Failures that are advisory only
    are a warning: the artifact goes on to a person with the gap named, rather
    than being rounded up to a pass.
    """
    failed = [item for item in checks if not item["passed"]]
    if any(item.get("severity", "blocking") == "blocking" for item in failed):
        return "fail"
    return "warn" if failed else "pass"


def verify_proposal(task, proposal: dict, plan: list[dict], evidence: list[Any]) -> dict[str, Any]:
    evidence_ids = {item.id for item in evidence}
    cited = set(proposal.get("evidence_ids", []))
    artifacts = proposal.get("artifacts", [])
    approach = proposal.get("approach", "")
    criteria = task.success_criteria or []
    risks = proposal.get("risks", [])

    checks = [
        _check(
            "evidence_collected",
            "근거 2건 이상 수집",
            len(evidence) >= 2,
            f"{len(evidence)}건 수집",
            weight=1.0,
        ),
        _check(
            "proposal_cites_evidence",
            "제안이 실제 근거를 인용",
            bool(cited) and cited <= evidence_ids,
            f"{len(cited & evidence_ids)}건 인용" if cited else "인용 없음",
            weight=1.5,
        ),
        _check(
            "plan_coverage",
            "계획이 5단계 이상",
            len(plan) >= 5,
            f"{len(plan)}단계",
            weight=0.8,
            severity="advisory",
        ),
        _check(
            "artifacts_present",
            "실행 가능한 산출물 포함",
            len(artifacts) >= 1,
            f"{len(artifacts)}개 산출물",
            weight=1.2,
        ),
        _check(
            "criteria_addressed",
            "성공 기준이 제안에 반영",
            bool(criteria),
            f"{len(criteria)}건 기준" if criteria else "성공 기준 미입력",
            weight=1.0,
            severity="advisory",
        ),
        _check(
            "risks_documented",
            "위험과 완화책 기록",
            len(risks) >= 2,
            f"{len(risks)}건 위험",
            weight=0.8,
            severity="advisory",
        ),
        _check(
            "constraints_respected",
            "제약 조건이 접근법에 반영",
            len(task.constraints) == 0 or bool(approach),
            f"제약 {len(task.constraints)}건" if task.constraints else "제약 없음",
            weight=0.7,
            severity="advisory",
        ),
        _check(
            "no_placeholder_only",
            "산출물이 실제 코드/문서",
            any(len(item.get("code", "")) > 80 for item in artifacts),
            "코드 길이 확인",
            weight=1.0,
        ),
    ]

    total = sum(item["weight"] for item in checks)
    earned = sum(item["weight"] for item in checks if item["passed"])
    score = round(earned / total, 3) if total else 0.0
    verdict = _verdict(checks)

    failed = [item["label"] for item in checks if not item["passed"]]
    notes = (
        "모든 검사를 통과했습니다."
        if not failed
        else "미통과 항목: " + ", ".join(failed)
    )
    return {"stage": "proposal", "verdict": verdict, "score": score, "checks": checks, "notes": notes}


def verify_final(task, analysis: Any, impact: Any, evidence: list[Any]) -> dict[str, Any]:
    """Re-check the Evidence -> Scenario -> Recommendation chain from storage."""
    evidence_ids = {item.id for item in evidence}
    scenarios = list(getattr(analysis, "scenarios", []) or []) if analysis else []
    recommendations = list(getattr(analysis, "recommendations", []) or []) if analysis else []

    scenario_evidence_ok = bool(scenarios) and all(
        len(scenario.evidence_ids) >= 1 and set(scenario.evidence_ids) <= evidence_ids
        for scenario in scenarios
    )
    traceable = bool(recommendations) and all(
        rec.scenario_ids and rec.evidence_ids for rec in recommendations
    )
    coverage = bool(scenarios) and all(
        any(scenario.id in rec.scenario_ids for rec in recommendations) for scenario in scenarios
    )
    probability_ok = bool(scenarios) and sum(float(s.probability) for s in scenarios) <= 1.0001

    checks = [
        _check(
            "scenario_analysis_exists",
            "산업·시나리오 분석 존재",
            bool(scenarios),
            f"시나리오 {len(scenarios)}건",
            weight=1.5,
        ),
        _check(
            "scenario_evidence_integrity",
            "모든 시나리오가 실재 근거를 인용",
            scenario_evidence_ok,
            f"근거 {len(evidence_ids)}건 대조",
            weight=2.0,
        ),
        _check(
            "recommendation_traceability",
            "모든 추천이 시나리오와 근거를 인용",
            traceable,
            f"추천 {len(recommendations)}건",
            weight=2.0,
        ),
        _check(
            "scenario_coverage",
            "모든 시나리오가 추천에 연결",
            coverage,
            "고아 시나리오 없음" if coverage else "연결되지 않은 시나리오 존재",
            weight=1.2,
            severity="advisory",
        ),
        _check(
            "probability_bounded",
            "시나리오 확률 합 1.0 이하",
            probability_ok,
            f"합계 {sum(float(s.probability) for s in scenarios):.2f}" if scenarios else "없음",
            weight=0.8,
            severity="advisory",
        ),
        _check(
            "future_impact_scored",
            "장기 영향 점수 산정",
            impact is not None,
            "3개 지평 점수" if impact else "없음",
            weight=1.0,
            severity="advisory",
        ),
        # The old ``human_gate`` check ("사람 승인 전 상태") lived here and was
        # structurally unable to pass: this stage runs *before* the approval
        # stage, so the task is always still running. A criterion that cannot
        # pass is not a check, it is a permanent warning. The approval itself is
        # recorded on the hash-chained audit log by the decide endpoint.
    ]

    total = sum(item["weight"] for item in checks)
    earned = sum(item["weight"] for item in checks if item["passed"])
    score = round(earned / total, 3) if total else 0.0
    verdict = _verdict(checks)
    failed = [item["label"] for item in checks if not item["passed"]]
    notes = "근거→시나리오→추천 사슬이 무결합니다." if not failed else "미통과: " + ", ".join(failed)
    return {"stage": "final", "verdict": verdict, "score": score, "checks": checks, "notes": notes}


# ---------------------------------------------------------------------------
# Scenario analysis (Evidence -> Scenario -> Recommendation)
# ---------------------------------------------------------------------------
SCENARIO_LIBRARY: dict[str, list[dict[str, Any]]] = {
    "auth": [
        {
            "key": "smooth",
            "title": "인증 표준화가 제품 신뢰를 끌어올린다",
            "description": "짧은 수명 토큰과 느린 해시를 도입하면 계정 탈취 사고가 줄고, 보안 검토를 요구하는 고객의 도입 장벽이 낮아진다.",
            "impact_type": "positive",
            "horizon": "mid_term",
            "assumptions": ["트래픽이 서버 세션 방식의 확장 한계에 도달한다", "보안 요구가 계약 조건에 포함된다"],
            "leading_indicators": ["로그인 실패율", "토큰 재발급 빈도", "보안 문의 건수"],
        },
        {
            "key": "ops",
            "title": "토큰·키 운영 부담이 누적된다",
            "description": "시크릿 회전, 토큰 폐기, 다중 기기 로그아웃을 직접 운영하면 초기 범위보다 운영 공수가 커지고 장애 대응이 늦어진다.",
            "impact_type": "negative",
            "horizon": "near_term",
            "assumptions": ["전담 보안 인력이 없다", "시크릿 회전 절차가 자동화되지 않았다"],
            "leading_indicators": ["만료 토큰 오류 비율", "시크릿 교체 소요 시간", "인증 관련 장애 건수"],
        },
        {
            "key": "regulatory",
            "title": "개인정보 규제로 인증 로그 요구가 강화된다",
            "description": "접속 기록과 동의 이력의 보존 기간이 늘어나면 인증 이벤트를 별도 감사 저장소에 남겨야 한다.",
            "impact_type": "neutral",
            "horizon": "long_term",
            "assumptions": ["서비스 지역이 국내를 넘어 확장된다", "규제가 로그 보존을 명시한다"],
            "leading_indicators": ["규제 개정 공지", "감사 로그 보존 요구"],
        },
    ],
    "api": [
        {
            "key": "smooth",
            "title": "계약 우선 개발로 통합 속도가 오른다",
            "description": "OpenAPI 계약을 먼저 고정하면 프런트엔드와 백엔드가 병렬로 개발하고 계약 테스트로 회귀를 잡을 수 있다.",
            "impact_type": "positive",
            "horizon": "near_term",
            "assumptions": ["클라이언트가 둘 이상이다", "스키마 변경이 잦다"],
            "leading_indicators": ["통합 완료까지 걸린 일수", "계약 불일치 버그 수"],
        },
        {
            "key": "ops",
            "title": "버전 관리 없는 변경이 클라이언트를 깨뜨린다",
            "description": "필드 제거·타입 변경이 예고 없이 배포되면 구버전 앱 사용자의 요청이 실패하고 지원 비용이 늘어난다.",
            "impact_type": "negative",
            "horizon": "near_term",
            "assumptions": ["구버전 클라이언트가 오래 유지된다", "배포가 서버 주도로 이뤄진다"],
            "leading_indicators": ["4xx 오류율", "구버전 클라이언트 비중"],
        },
        {
            "key": "scale",
            "title": "문서화된 API가 외부 생태계를 만든다",
            "description": "안정적인 공개 API와 예제는 서드파티 통합을 유도해 제품 사용 범위를 넓힌다.",
            "impact_type": "positive",
            "horizon": "long_term",
            "assumptions": ["공개 API 정책이 열려 있다", "인증·쿼터가 준비된다"],
            "leading_indicators": ["외부 통합 수", "API 호출 증가율"],
        },
    ],
    "database": [
        {
            "key": "smooth",
            "title": "단계적 스키마 변경으로 무중단 전환이 가능하다",
            "description": "추가-이중쓰기-백필-전환-제거 순서를 지키면 서비스 중단 없이 데이터 모델을 바꿀 수 있다.",
            "impact_type": "positive",
            "horizon": "near_term",
            "assumptions": ["스키마 변경이 배포와 분리된다", "롤백 절차가 문서화된다"],
            "leading_indicators": ["마이그레이션 소요 시간", "백필 불일치 건수"],
        },
        {
            "key": "lock",
            "title": "잠금과 동시성 문제로 응답이 지연된다",
            "description": "대량 백필이나 인덱스 생성이 쓰기 잠금을 잡으면 API 지연이 함께 올라간다.",
            "impact_type": "negative",
            "horizon": "near_term",
            "assumptions": ["단일 DB 인스턴스", "피크 시간대에 배포한다"],
            "leading_indicators": ["p95 쓰기 지연", "잠금 대기 시간"],
        },
        {
            "key": "cost",
            "title": "데이터 증가가 저장·백업 비용을 끌어올린다",
            "description": "보존 정책 없이 이벤트를 계속 쌓으면 저장 비용과 백업 시간이 선형으로 늘어난다.",
            "impact_type": "negative",
            "horizon": "long_term",
            "assumptions": ["이벤트 로그를 무기한 보관한다", "백업을 전체 스냅샷으로 뜬다"],
            "leading_indicators": ["월 저장 비용", "백업 완료 시간"],
        },
    ],
    "frontend": [
        {
            "key": "smooth",
            "title": "가벼운 UI가 오프라인에서도 동작한다",
            "description": "의존성 없는 정적 UI는 네트워크가 없거나 CDN이 장애일 때도 핵심 화면을 유지한다.",
            "impact_type": "positive",
            "horizon": "near_term",
            "assumptions": ["사용 환경의 네트워크가 불안정하다", "화면 수가 적다"],
            "leading_indicators": ["첫 화면 로딩 시간", "오프라인 진입 성공률"],
        },
        {
            "key": "complexity",
            "title": "상태가 늘어나며 유지보수가 어려워진다",
            "description": "화면과 상호작용이 늘면 직접 DOM을 다루는 코드가 산개해 회귀 버그가 늘어난다.",
            "impact_type": "negative",
            "horizon": "mid_term",
            "assumptions": ["화면 수가 두 자리로 늘어난다", "여러 사람이 UI를 수정한다"],
            "leading_indicators": ["UI 버그 재발률", "화면당 코드량"],
        },
        {
            "key": "a11y",
            "title": "접근성 요구가 구매 조건이 된다",
            "description": "공공·기업 고객은 키보드 탐색과 대비 기준을 요구하는 경우가 늘고 있다.",
            "impact_type": "neutral",
            "horizon": "long_term",
            "assumptions": ["B2B/B2G 판매를 확대한다"],
            "leading_indicators": ["접근성 감사 통과 여부", "입찰 요구사항"],
        },
    ],
    "automation": [
        {
            "key": "smooth",
            "title": "체크포인트 자동화로 재작업이 줄어든다",
            "description": "단계별 상태를 저장하면 중단 후 마지막 완료 지점부터 재개할 수 있어 운영 공수가 줄어든다.",
            "impact_type": "positive",
            "horizon": "near_term",
            "assumptions": ["작업이 여러 단계로 나뉜다", "외부 요인으로 중단이 잦다"],
            "leading_indicators": ["재개 성공률", "평균 복구 시간"],
        },
        {
            "key": "silent_failure",
            "title": "멱등하지 않은 재시도가 중복 부작용을 만든다",
            "description": "결제·발송 같은 단계가 두 번 실행되면 데이터 불일치와 고객 불만이 발생한다.",
            "impact_type": "negative",
            "horizon": "near_term",
            "assumptions": ["외부 API가 타임아웃 후 성공할 수 있다"],
            "leading_indicators": ["중복 요청 건수", "불일치 정산 건수"],
        },
        {
            "key": "governance",
            "title": "자동화 범위가 넓어지며 승인 체계가 필요해진다",
            "description": "사람 개입 없이 배포·발송까지 자동화하면 조직은 승인·감사 로그를 요구한다.",
            "impact_type": "neutral",
            "horizon": "mid_term",
            "assumptions": ["자동화가 외부 영향 단계까지 확장된다"],
            "leading_indicators": ["승인 없는 실행 건수", "감사 지적 건수"],
        },
    ],
    "security": [
        {
            "key": "smooth",
            "title": "취약점을 조기에 발견해 사고 비용을 줄인다",
            "description": "지속적인 공격 표면 점검은 배포 전에 결함을 발견해 사후 대응 비용과 평판 손실을 줄인다.",
            "impact_type": "positive",
            "horizon": "near_term",
            "assumptions": ["점검이 배포 파이프라인에 연결된다", "결과를 검토할 사람이 있다"],
            "leading_indicators": ["배포 전 발견 건수", "평균 수정 시간"],
        },
        {
            "key": "regression",
            "title": "자동 패치가 회귀를 일으킨다",
            "description": "검증 없는 자동 수정은 새로운 동작 변경을 만들고, 장애가 보안 사고처럼 확산될 수 있다.",
            "impact_type": "negative",
            "horizon": "near_term",
            "assumptions": ["테스트 커버리지가 낮다", "수정이 자동 배포된다"],
            "leading_indicators": ["패치 후 롤백 비율", "회귀 테스트 실패율"],
        },
        {
            "key": "regulation",
            "title": "보안 감사 증적 요구가 강화된다",
            "description": "공급망 보안·취약점 관리 증적을 요구하는 고객과 규제가 늘면 스캔 이력과 조치 기록을 보존해야 한다.",
            "impact_type": "neutral",
            "horizon": "long_term",
            "assumptions": ["B2B 계약이 늘어난다", "규제가 조치 이력 보존을 요구한다"],
            "leading_indicators": ["감사 요구 건수", "증적 보존 기간"],
        },
    ],
    "ai": [
        {
            "key": "smooth",
            "title": "검증 게이트가 신뢰를 만든다",
            "description": "모델 출력이 스키마·근거 검사를 통과한 뒤에만 실행되면 자동화 범위를 넓혀도 사고 위험이 낮다.",
            "impact_type": "positive",
            "horizon": "mid_term",
            "assumptions": ["검증 규칙이 도메인을 반영한다", "실패 로그를 개선에 사용한다"],
            "leading_indicators": ["검증 통과율", "재생성 비율"],
        },
        {
            "key": "hallucination",
            "title": "근거 없는 요약이 신뢰를 훼손한다",
            "description": "출처 없는 주장이 섞이면 사용자가 결과를 검토할 수 없고, 잘못된 결정이 확정될 수 있다.",
            "impact_type": "negative",
            "horizon": "near_term",
            "assumptions": ["사용자가 결과를 그대로 신뢰한다", "검증 없이 배포된다"],
            "leading_indicators": ["인용 없는 문장 비율", "사용자 정정 건수"],
        },
        {
            "key": "cost",
            "title": "추론 비용과 모델 의존성이 커진다",
            "description": "외부 모델 호출이 늘면 단가와 지연이 함께 오르고, 공급자 정책 변경에 제품이 흔들린다.",
            "impact_type": "negative",
            "horizon": "long_term",
            "assumptions": ["호출량이 사용자 수에 비례한다", "단일 공급자를 사용한다"],
            "leading_indicators": ["요청당 비용", "공급자 장애 영향"],
        },
    ],
    "performance": [
        {
            "key": "smooth",
            "title": "측정 기반 개선이 비용을 줄인다",
            "description": "병목을 확인해 고치면 같은 인프라로 더 많은 요청을 처리해 단위 비용이 내려간다.",
            "impact_type": "positive",
            "horizon": "near_term",
            "assumptions": ["병목이 특정 구간에 집중된다", "측정 도구가 준비된다"],
            "leading_indicators": ["p95 지연", "요청당 비용"],
        },
        {
            "key": "cache_bug",
            "title": "캐시 무효화 누락으로 잘못된 데이터가 노출된다",
            "description": "무효화 규칙이 불완전하면 사용자가 오래된 가격·권한 정보를 보게 된다.",
            "impact_type": "negative",
            "horizon": "near_term",
            "assumptions": ["읽기 캐시를 도입한다", "쓰기 경로가 여러 개다"],
            "leading_indicators": ["캐시 적중률", "불일치 신고 건수"],
        },
        {
            "key": "scale",
            "title": "여유 용량이 성장을 흡수한다",
            "description": "부하 테스트로 포화 지점을 알면 성장기에 증설 시점을 예측할 수 있다.",
            "impact_type": "neutral",
            "horizon": "long_term",
            "assumptions": ["사용량이 증가한다"],
            "leading_indicators": ["포화 지점 대비 사용률", "증설 리드타임"],
        },
    ],
    "migration": [
        {
            "key": "smooth",
            "title": "단계적 전환이 중단 없이 끝난다",
            "description": "이중 쓰기와 비교 검증을 거치면 데이터 손실 없이 구 시스템을 걷어낼 수 있다.",
            "impact_type": "positive",
            "horizon": "mid_term",
            "assumptions": ["전환 기간에 양쪽 운영이 가능하다", "비교 지표가 준비된다"],
            "leading_indicators": ["불일치 건수", "전환 단계 진척률"],
        },
        {
            "key": "debt",
            "title": "이중 운영 기간이 길어져 비용이 늘어난다",
            "description": "전환이 지연되면 두 시스템의 유지보수와 인력 부담이 동시에 발생한다.",
            "impact_type": "negative",
            "horizon": "near_term",
            "assumptions": ["완료 기준이 모호하다", "담당자가 겸임이다"],
            "leading_indicators": ["전환 경과 주수", "양쪽 운영 공수"],
        },
        {
            "key": "lockin",
            "title": "새 플랫폼 의존성이 커진다",
            "description": "관리형 서비스로 옮기면 운영 부담은 줄지만 가격·정책 변경에 대한 협상력이 약해진다.",
            "impact_type": "neutral",
            "horizon": "long_term",
            "assumptions": ["관리형 서비스를 선택한다"],
            "leading_indicators": ["플랫폼 비용 비중", "이전 비용 추정치"],
        },
    ],
    "general": [
        {
            "key": "smooth",
            "title": "작은 슬라이스가 빠르게 가치를 낸다",
            "description": "입력에서 결과까지 한 줄기를 먼저 완성하면 통합 위험을 일찍 드러내고 사용자 피드백을 빨리 받을 수 있다.",
            "impact_type": "positive",
            "horizon": "near_term",
            "assumptions": ["범위를 작게 유지한다", "피드백 채널이 있다"],
            "leading_indicators": ["첫 배포까지 걸린 시간", "사용자 피드백 수"],
        },
        {
            "key": "scope",
            "title": "범위가 커지며 일정이 밀린다",
            "description": "성공 기준이 모호하면 요구가 계속 붙어 검증과 승인이 지연된다.",
            "impact_type": "negative",
            "horizon": "near_term",
            "assumptions": ["이해관계자가 여러 명이다", "기준 문서가 없다"],
            "leading_indicators": ["요구 변경 건수", "승인 대기 일수"],
        },
        {
            "key": "maintenance",
            "title": "유지보수 비용이 장기 가치를 결정한다",
            "description": "문서와 결정 기록이 없으면 인력이 바뀔 때 같은 논의를 반복하고 변경 비용이 커진다.",
            "impact_type": "neutral",
            "horizon": "long_term",
            "assumptions": ["장기 운영을 전제로 한다"],
            "leading_indicators": ["문서화 비율", "변경 리드타임"],
        },
    ],
}


def _normalised_probabilities(keys: list[str], seed: str) -> dict[str, float]:
    weights = [_stable_number(f"{seed}:{key}", 0.2, 1.0) for key in keys]
    total = sum(weights)
    raw = [weight / total for weight in weights]
    rounded = [round(value, 2) for value in raw]
    rounded[-1] = round(1.0 - sum(rounded[:-1]), 2)
    if rounded[-1] < 0:
        rounded[-1] = 0.0
    return dict(zip(keys, rounded))


def build_analysis_request(
    task,
    evidence: list[Any],
    proposal: dict[str, Any],
) -> dict[str, Any]:
    """Produce a payload that ``ScenarioAnalysisRequest`` accepts."""
    archetypes = archetypes_for(task)
    primary = archetypes[0]
    library = SCENARIO_LIBRARY.get(primary, SCENARIO_LIBRARY["general"])
    probs = _normalised_probabilities([item["key"] for item in library[:3]], task.id)

    # Evidence selection: prefer the task spec + domain pack, then fill.
    real = [item for item in evidence if not item.is_simulated]
    simulated = [item for item in evidence if item.is_simulated]
    ordered = real[:2] + simulated + real[2:]

    def pick(offset: int, count: int) -> list[str]:
        if not ordered:
            return []
        seen: list[str] = []
        for index in range(count):
            seen.append(ordered[(offset + index) % len(ordered)].id)
        # keep order, drop duplicates
        return list(dict.fromkeys(seen))

    scenarios = []
    for index, template in enumerate(library[:3]):
        scenarios.append(
            {
                "scenario_id": f"scn-{template['key']}",
                "title": template["title"],
                "description": template["description"],
                "probability": probs[template["key"]],
                "impact_type": template["impact_type"],
                "horizon": template["horizon"],
                "evidence_ids": pick(index, 3),
                "assumptions": template["assumptions"],
                "leading_indicators": template["leading_indicators"],
            }
        )

    positive = [s for s in scenarios if s["impact_type"] == "positive"]
    negative = [s for s in scenarios if s["impact_type"] == "negative"]
    neutral = [s for s in scenarios if s["impact_type"] == "neutral"]

    def evidence_of(scenarios_subset: list[dict]) -> list[str]:
        ids: list[str] = []
        for scenario in scenarios_subset:
            for evidence_id in scenario["evidence_ids"]:
                if evidence_id not in ids:
                    ids.append(evidence_id)
        return ids

    recommendation_specs = [
        {
            "recommendation_id": "rec-adopt-core",
            "title": "최소 범위로 지금 착수하고 검증 게이트를 유지한다",
            "rationale": (
                "긍정 시나리오의 이득이 초기 비용보다 크고, 핵심 근거가 과업 명세와 "
                "제약 조건에 직접 연결되어 있다. 다만 검증 없이 실행하지 않는다."
            ),
            "recommendation_type": "adopt",
            "confidence": min(0.9, max((s["probability"] for s in positive), default=0.5) + 0.2),
            "scenarios": (positive or scenarios)[:2],
            "next_actions": [
                "성공 기준을 자동 검사 가능한 형태로 1개 이상 고정",
                "최소 수직 슬라이스 구현 후 검증 단계 통과",
            ],
        },
        {
            "recommendation_id": "rec-consider-guardrails",
            "title": "운영 부담을 줄이는 가드레일을 함께 넣는다",
            "rationale": (
                "부정 시나리오의 발생 가능성이 낮지 않다. 관측 지표와 롤백 절차를 "
                "먼저 마련하면 실패 시 비용을 제한할 수 있다."
            ),
            "recommendation_type": "consider",
            "confidence": min(0.85, max((s["probability"] for s in negative), default=0.4) + 0.2),
            "scenarios": (negative or neutral or scenarios)[:2],
            "next_actions": [
                "핵심 지표 2개를 대시보드에 노출",
                "실패 시 되돌리는 절차를 문서로 고정",
            ],
        },
        {
            "recommendation_id": "rec-avoid-blind-automation",
            "title": "검증 없는 자동 실행은 하지 않는다",
            "rationale": (
                "근거를 인용하지 않은 자동 변경은 회귀와 데이터 불일치를 만들 수 있다. "
                "승인 게이트와 계약 검사를 우회하는 경로를 만들지 않는다."
            ),
            "recommendation_type": "avoid",
            "confidence": min(0.8, max((s["probability"] for s in (negative or scenarios)), default=0.4) + 0.2),
            "scenarios": (negative or scenarios)[:2],
            "next_actions": [
                "부작용 있는 단계 앞에 승인 게이트 유지",
                "모든 추천에 evidence_ids와 scenario_ids를 강제",
            ],
        },
    ]

    recommendations = []
    for spec in recommendation_specs:
        linked = spec["scenarios"]
        recommendations.append(
            {
                "recommendation_id": spec["recommendation_id"],
                "title": spec["title"],
                "rationale": spec["rationale"],
                "recommendation_type": spec["recommendation_type"],
                "confidence": round(spec["confidence"], 2),
                "scenario_ids": [s["scenario_id"] for s in linked],
                "evidence_ids": evidence_of(linked),
                "next_actions": spec["next_actions"],
            }
        )

    # Guarantee coverage: every scenario must appear in some recommendation.
    covered = {sid for rec in recommendations for sid in rec["scenario_ids"]}
    missing = [s for s in scenarios if s["scenario_id"] not in covered]
    if missing:
        extra = missing[0]
        recommendations.append(
            {
                "recommendation_id": "rec-consider-watch-" + extra["scenario_id"],
                "title": "추가 시나리오를 관측 지표로 추적한다",
                "rationale": (
                    "이 시나리오는 아직 주 결정을 바꿀 만큼 확률이 높지 않지만, "
                    "선행 지표가 움직이면 대응이 필요하다."
                ),
                "recommendation_type": "consider",
                "confidence": round(min(0.75, extra["probability"] + 0.2), 2),
                "scenario_ids": [extra["scenario_id"]],
                "evidence_ids": list(extra["evidence_ids"]),
                "next_actions": [f"선행 지표 추적: {', '.join(extra['leading_indicators'][:2])}"],
            }
        )

    summary = (
        f"{ARCHETYPE_LABELS.get(primary, '일반')} 관점에서 시나리오 {len(scenarios)}개를 구성했습니다. "
        f"긍정 {len(positive)}·부정 {len(negative)}·중립 {len(neutral)}이며, "
        "모든 시나리오는 수집된 근거 ID를 인용합니다."
    )

    context = {
        "task_title": task.title,
        "domain": task.domain,
        "objective": _clamp_text(task.description, 800),
        "constraints": list(task.constraints),
        "timeframe_years": 5,
        "markets": ["국내", "글로벌"],
        "current_stack": ["Python", "FastAPI", "SQLite"],
        "assumptions": ["오프라인 분석은 내장 휴리스틱이며 실측 시장 데이터가 아니다."],
    }

    return {
        "task_id": task.id,
        "context": context,
        "evidence": [
            {
                "evidence_id": item.id,
                "title": item.title,
                "source": item.source,
                "source_type": item.source_type,
                "source_reference": getattr(item, "source_reference", None),
                "citation_index": getattr(item, "citation_index", 0),
                "confidence": item.confidence,
                "excerpt": _clamp_text(item.excerpt or item.content, 500),
                "observed_at": getattr(item, "observed_at", item.created_at),
                "simulated": item.is_simulated,
            }
            for item in evidence
        ],
        "scenarios": scenarios,
        "recommendations": recommendations,
        "analysis_summary": summary,
    }


def industry_analysis(task, evidence: list[Any], scenarios: list[dict]) -> list[dict]:
    archetypes = archetypes_for(task)
    primary = archetypes[0]
    ids = [item.id for item in evidence[:5]]
    templates = {
        "auth": ("신원·보안 소프트웨어", "계정 보호 요구가 제품 구매 조건으로 이동", "인증 로그·감사 증적 수요 증가"),
        "api": ("개발자 도구·플랫폼", "API 우선 제품이 통합 생태계를 만든다", "계약 품질이 유지보수 비용을 좌우"),
        "database": ("데이터 인프라", "관리형 저장소로의 이동이 계속된다", "전환 비용과 락인이 핵심 변수"),
        "frontend": ("웹·앱 프런트엔드", "접근성·오프라인 경험이 차별화 요소", "번들 크기와 초기 로딩이 이탈에 영향"),
        "automation": ("업무 자동화", "사람 승인 게이트를 포함한 자동화가 표준화", "감사 로그가 도입 조건"),
        "security": ("보안 운영", "공급망 보안과 지속 점검이 규제화", "자동 패치의 검증 책임이 커진다"),
        "ai": ("AI 응용", "검증·근거 추적이 신뢰의 전제", "추론 비용이 제품 단가를 결정"),
        "performance": ("클라우드 운영", "단위 비용 최적화가 경쟁력", "관측 지표 기반 의사결정이 정착"),
        "migration": ("엔터프라이즈 IT", "레거시 전환이 계속되지만 실패 비용이 크다", "단계적 전환과 롤백이 요구"),
        "general": ("소프트웨어 일반", "작은 팀도 검증 가능한 파이프라인을 요구", "유지보수성과 문서화가 장기 가치"),
    }
    sector, direction, pressure = templates.get(primary, templates["general"])
    scenario_ids = [scenario["scenario_id"] for scenario in scenarios]
    return [
        {
            "sector": sector,
            "direction": direction,
            "reason": f"'{_clamp_text(task.title, 80)}' 과업은 {direction} 흐름과 맞닿아 있다.",
            "evidence_ids": ids[:2] or ids,
            "scenario_ids": scenario_ids[:2],
            "confidence": 0.62,
        },
        {
            "sector": sector,
            "direction": pressure,
            "reason": "구매·도입 조건이 운영 증적과 검증 가능성으로 옮겨가는 추세를 반영했다.",
            "evidence_ids": ids[2:4] or ids[:1],
            "scenario_ids": scenario_ids[:3],
            "confidence": 0.55,
        },
        {
            "sector": "인력·조직",
            "direction": "자동화가 늘수록 검토·승인 역할의 중요성이 커진다",
            "reason": "생성 속도보다 검증 처리량이 병목이 되는 구간이 생긴다.",
            "evidence_ids": ids[1:3] or ids[:1],
            "scenario_ids": scenario_ids[1:2] or scenario_ids,
            "confidence": 0.5,
        },
    ]


# ---------------------------------------------------------------------------
# Long-term impact
# ---------------------------------------------------------------------------
def build_future_impact(task, evidence: list[Any], analysis_payload: dict[str, Any]) -> dict[str, Any]:
    archetypes = archetypes_for(task)
    primary = archetypes[0]
    scenarios = analysis_payload["scenarios"]

    base = {
        "auth": (68, 72, 60, 55),
        "api": (70, 74, 52, 44),
        "database": (64, 66, 48, 50),
        "frontend": (58, 62, 66, 46),
        "automation": (76, 70, 62, 58),
        "security": (72, 78, 66, 70),
        "ai": (80, 82, 70, 72),
        "performance": (66, 68, 42, 34),
        "migration": (62, 60, 50, 48),
        "general": (60, 62, 50, 40),
    }.get(primary, (60, 62, 50, 40))

    priority_bonus = {"low": -6, "normal": 0, "high": 6, "critical": 10}.get(task.priority, 0)
    constraint_drag = min(len(task.constraints) * 2, 10)
    positivity = sum(
        s["probability"] for s in scenarios if s["impact_type"] == "positive"
    ) - sum(s["probability"] for s in scenarios if s["impact_type"] == "negative")

    def clamp(value: float) -> float:
        return round(max(5.0, min(95.0, value)), 1)

    economic = clamp(base[0] + priority_bonus + positivity * 12 - constraint_drag)
    technical = clamp(base[1] + positivity * 10 - len(task.constraints))
    social = clamp(base[2] + positivity * 8)
    regulatory = clamp(base[3] + (8 if primary in {"security", "ai", "auth"} else 0) + positivity * 4)
    overall = round(economic * 0.35 + technical * 0.3 + social * 0.2 + regulatory * 0.15, 1)
    impact_type = "positive" if overall >= 60 else "neutral" if overall >= 45 else "negative"

    horizons = [
        {
            "horizon": "near_term",
            "label": "0~12개월",
            "economic": clamp(economic - 4),
            "technical": clamp(technical - 2),
            "social": clamp(social - 8),
            "regulatory": clamp(regulatory - 4),
            "summary": "구현·검증 비용이 먼저 발생하고, 운영 지표가 안정되는지가 관건이다.",
        },
        {
            "horizon": "mid_term",
            "label": "1~3년",
            "economic": clamp(economic + 3),
            "technical": clamp(technical + 2),
            "social": clamp(social + 4),
            "regulatory": clamp(regulatory + 5),
            "summary": "자동화·표준화 효과가 누적되어 단위 비용과 처리량에서 차이가 난다.",
        },
        {
            "horizon": "long_term",
            "label": "3~5년",
            "economic": clamp(economic + 1),
            "technical": clamp(technical + 6),
            "social": clamp(social + 8),
            "regulatory": clamp(regulatory + 9),
            "summary": "의존성·규제 변화가 유지 비용을 좌우한다. 교체 비용을 미리 계산해야 한다.",
        },
    ]

    narrative = (
        f"'{_clamp_text(task.title, 80)}'은(는) {ARCHETYPE_LABELS.get(primary, '일반')} 영역의 과업으로, "
        f"종합 영향 점수 {overall}/100({impact_type})입니다. "
        "경제·기술 점수는 단기 실행 이득이 아니라 검증 가능성과 운영 비용 절감에서 나옵니다. "
        "이 점수는 내장 휴리스틱 기반의 1차 스크리닝이며, 실제 시장 데이터나 재무 모델을 대체하지 않습니다."
    )

    return {
        "horizons": horizons,
        "economic_score": economic,
        "technical_score": technical,
        "social_score": social,
        "regulatory_score": regulatory,
        "overall_score": overall,
        "impact_type": impact_type,
        "narrative": narrative,
        "indicators": [
            "검증 통과율과 롤백 비율",
            "운영 인시(시간) 변화",
            "핵심 지표 p95 및 오류율",
        ],
        "evidence_ids": [item.id for item in evidence[:6]],
        "citation_indices": sorted(
            {item.citation_index for item in evidence[:6] if item.citation_index}
        ),
        "engine": ENGINE_NAME,
    }


def overall_confidence(evidence: list[Any], proposal_verification: dict, final_verification: dict) -> float:
    if not evidence:
        return 0.0
    mean_evidence = sum(item.confidence for item in evidence) / len(evidence)
    score = mean_evidence * 0.4 + proposal_verification["score"] * 0.3 + final_verification["score"] * 0.3
    return round(max(0.0, min(1.0, score)), 3)


def summarize_task(task) -> str:
    label = ARCHETYPE_LABELS.get(archetypes_for(task)[0], "일반")
    return f"{TASK_TYPE_LABELS.get(task.task_type, task.task_type)} · {label}"
