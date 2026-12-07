# HAXAGON ASI Roadmap & Founder Principles

> 이 문서는 HAXAGON이 어떤 순서로 특화 ASI를 쌓는지, 그리고 그 위에 어떤 원칙을 두는지 기록합니다.

## Core Ethos — 판단의 기준

> 이 원칙들의 뿌리는 [`FOUNDING_CHARTER.md`](FOUNDING_CHARTER.md)입니다. 주권은 민간에 있고, 기술과 자본은 공익으로 순환하며, 마지막 결정은 사람이 합니다.

1. **First principles** — 유행하는 스택이 아니라 “왜 이게 필요한가”에서 다시 시작한다.
2. **Fat diet** — 군살을 자른다. 기능을 더하기 전에 한 단계를 더 얇고 단단하게 만든다.
3. **Learning from history** — 과거의 실패·결정·검증 점수를 기억하고 반복하지 않는다. (Task Memory)
4. **Positive inertia & compounding** — 작은 성공이 다음 성공을 빠르게 만든다. 근거·기억·검증이 쌓일수록 결과가 좋아져야 한다. (Evidence Cache)
5. **Recursive self-improvement** — HAXAGON이 만든 산출물과 검증 기록이 다음 버전의 HAXAGON을 개선한다.
6. **Transparent authenticity (no masks)** — 휴리스틱은 휴리스틱이라고 말한다. 실측과 추정을 섞지 않고, 출처 없는 주장을 하지 않는다.
7. **Explain it like a kindergartener** — 내부는 깊게, 화면은 쉽게. 7세도 누를 수 있는 버튼과 90세도 읽을 수 있는 글자.

## 구조 원칙

- **Stage 1은 Stage 2의 토대다.** Stage 1 ASI가 스스로를 개선하고 빠르게 확장할 수 있어야 Stage 2 도메인 ASI가 그 위에서 돈다.
- 모든 ASI는 **한 가지 판단**만 소유한다. 자기 결과를 스스로 검증·승인할 수 없다.
- 모든 ASI의 출력은 **Evidence → Scenario → Recommendation** 계약을 통과해야 저장된다.
- 새 ASI를 추가하는 일은 “모델을 붙이는 일”이 아니라 **단계 소유권과 계약을 등록하는 일**이다 (`backend/services/asi_registry.py`).

## Stage 1 — Core Foundation ASIs

먼저 만들어 재귀적 자기개선과 빠른 스타트업 확장을 가능하게 하는 7개.

| # | ASI | 맡는 일 | v1 상태 |
|---|---|---|---|
| 1 | **Coding ASI** | 계획 분해, 코드·설계 생성, 리팩터링 제안 | ✅ 구현 (plan, proposal) |
| 2 | **Security / Hacking ASI** | 공격 표면 점검, 취약점·패치 시나리오, 회귀 위험 | 🟡 부분 (보안 아키타입·정적 스캔 산출물, 검증 게이트) |
| 3 | **Learning ASI** | 새로운 도메인·논문·장애에서 규칙을 추출해 지식팩 갱신 | ✅ 구현 (결정·검증·실행 기록에서 규칙 후보 추출 + 사람 승인 게이트) |
| 4 | **Watchdog / Monitoring ASI** | 실행 중 이상·실패·비용 급증 감지와 자동 중단 | ⬜ 예정 (파이프라인 실패 기록·재개까지) |
| 5 | **Integration / Automation ASI** | 외부 도구·CI·티켓·메신저 연결, 반복 작업 자동화 | 🟡 부분 (REST/OpenAPI, Docker, export) |
| 6 | **Screen & Data Preservation (Memory) ASI** | 과업·근거·결정·화면 상태를 잃지 않게 보존 | ✅ 구현 (Task Memory, Evidence Cache, 추가 전용 이벤트 로그 + FTS5 검색) |
| 7 | **UI & Design ASI** | 복잡한 기술을 쉬운 화면으로 번역, 접근성 보장 | ✅ 구현 (Control Tower, 단순/기술 보기 분리) |

## Stage 2 — Domain Expansion ASIs

Stage 1 위에서 도메인 판단을 확장하는 7개.

| # | ASI | 맡는 일 |
|---|---|---|
| 8 | **Management ASI** | 조직·역할·우선순위·실행 계획 |
| 9 | **Macroeconomics ASI** | 금리·환율·경기 사이클이 결정에 미치는 영향 |
| 10 | **Microeconomics ASI** | 가격·비용·한계효용·인센티브 구조 |
| 11 | **Market Analysis ASI** | 시장 규모·경쟁 구도·진입 장벽 (산업 인텔리전스 확장) |
| 12 | **Company Analysis ASI** | 기업 재무·제품·조직·리스크 분석 |
| 13 | **Unified Protocol ASI** | 서로 다른 ASI·외부 시스템 간 계약과 데이터 형식 통합 |
| 14 | **Advisory / Counseling ASI** | 고위험 개인 결정의 상담·대안 제시 (승인은 사람) |

## v1이 실제로 구현한 슬라이스

v1은 Stage 1의 토대 중 **Coding · Memory · UI**를 완성하고, **Security**를 부분 구현했습니다.
그 위에 Stage 2의 **Market/Industry**와 **Future Impact**를 얹었고, **Governance**(사람 승인)를 횡단 모듈로 두었습니다.

```
Stage 1 (구현/부분)                  v1 파이프라인
  Coding ASI            ──────────  plan → proposal
  Memory ASI            ──────────  evidence cache · task memory · event log + FTS5
  Learning ASI          ──────────  learning stage · rule candidates (human gate)
  UI ASI                ──────────  Control Tower (simple / technical)
  Security ASI (부분)   ──────────  security archetype · attack-surface artifact
  Watchdog (예정)       ──────────  stage_log · failure → resume
  Integration (부분)    ──────────  REST · OpenAPI · Docker · export
Stage 2 (v1 확장)
  Market/Industry ASI   ──────────  scenario_analysis
  Future Impact ASI     ──────────  future_impact
Cross-cutting
  Verification ASI      ──────────  evidence · verification · final gate
  Governance ASI        ──────────  approval
```

**정직한 한계**: Learning ASI는 **모델 가중치를 갱신하지 않습니다**. 승인·거절·검증 실패·실행
기록에서 결정론적으로 반복 패턴을 세어 규칙 후보를 만들고, 사람이 승인한 규칙만 다음 과업의
근거로 붙입니다. Watchdog ASI는 아직 로드맵 항목입니다. Security ASI도 실제 익스플로잇
실행기가 아니라 계약·정적 점검 수준입니다.

## 학습 규칙이 실제로 작동하는 경로

```
결정 기록(승인·거절) · 검증 결과 · 실행 이벤트   (실측, 건수로 셈)
        ↓  Learning ASI: 반복 패턴 집계 (신뢰도 = Wilson 하한)
규칙 후보 (status=pending, 자동 적용 0건)
        ↓  사람 승인 (누가·언제·왜 기록)
활성 규칙 (status=active)
        ↓  근거 수집 단계에서 is_simulated=false 근거로 편입
제안(evidence_ids) → 시나리오(citation_indices) → 추천(근거 인용)
```

## 다음 순서 (권장)

1. **Watchdog ASI**: 실행 시간·실패율·비용 급증을 감지해 자동 중단하고, 재개 지점을 남김.
2. **Security ASI 심화**: 샌드박스에서 재현·패치·회귀 테스트를 수행하는 폐쇄 루프.
3. **Integration ASI**: CI·티켓·메신저 커넥터를 계약 기반으로 추가.
4. **Stage 2 확장**: Market → Company → Management → Macro/Micro → Advisory 순.

> 2026-12-07: Learning ASI 구현 완료 — 단계 소유권(`learning`), 규칙 후보 추출(결정·검증·
> 실행 기록), 사람 승인 게이트(`/learning`, `/api/learning/*`), 추가 전용 메모리 로그 +
> SQLite FTS5 검색(`/api/memory/*`). 자동 적용은 코드 경로에 존재하지 않습니다.

## 새 ASI를 추가하는 체크리스트

- [ ] 한 문장으로 “이 모듈만의 판단”을 정의했는가
- [ ] 소유할 단계(`stages`)를 `asi_registry.py`에 등록했는가
- [ ] 출력이 `Evidence → Scenario → Recommendation` 계약을 통과하는가
- [ ] 실패 시 사람이 재개할 수 있도록 상태를 저장하는가
- [ ] 휴리스틱과 실측을 구분해 표시하는가
- [ ] 기본 화면에서는 전문용어 없이 설명되는가
