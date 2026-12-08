# HAXAGON

> **Specialized autonomous AI agents for offensive security, self-healing code, and zero-touch automation—built to harness ASI capabilities in vertical execution.**

Rather than competing in the race for generalized AGI, Haxagon focuses exclusively on **hyper-specialized domain agents**. We connect frontier intelligence (evolving toward ASI) directly to closed-loop execution environments—turning raw reasoning into autonomous action across three core pillars:

### Core Engine (Specialized Execution)
1. **Offensive Security & Auditing (Hacking):** Domain-specific vulnerability discovery, exploit simulation, and continuous attack-surface testing.
2. **Autonomous Coding:** Self-writing, debugging, and patching pipelines engineered to fix flaws and iterate on codebases autonomously.
3. **Zero-Touch Automation:** End-to-end orchestration that chains offensive findings directly into defensive code patches and verification loops without human intervention.

### Supporting & Expansion Modules
* **Real-Time Surveillance & Telemetry:** Continuous anomaly detection and system stream monitoring to trigger automated responses.
* **Deep Analysis:** Automated synthesis of security logs, system telemetry, and operational data.
* **AI Operations & Management:** Orchestration layer that allocates tasks, evaluates agent performance, and optimizes resource usage.

---

# HAXAGON v1 — 퍼스널 AI 에이전트 × 특화 ASI

> **Personal AI Agent + Composition of Specialized ASIs = AGI**

HAXAGON v1은 이 선언을 실제로 돌아가는 **개인용 AI 에이전트 오케스트레이터**로 구현한 첫 프로토타입입니다.
하나의 거대 모델에 모든 판단을 맡기지 않습니다. 각 단계마다 그 일만 하는 **특화 ASI**가 있고, 개인 에이전트는 순서와 상태만 소유합니다. 어느 모듈도 자기 결과를 스스로 승인할 수 없습니다.

**인지 자본주의(cognitive capitalism) 관점에서 보면** 이 제품의 목적은 더 많은 프롬프트를 파는 것이 아니라, 개인의 판단·검증된 근거·축적된 과업 기억을 **오래 남는 개인 지적 자본**으로 바꾸는 것입니다. 그 자본은 사용자의 SQLite 파일에 남고, 플랫폼이 회수하거나 임대하지 않습니다. 시민 개인이 자기 판단의 레버리지를 소유하게 하는 것 — 그것이 HAXAGON이 추구하는 방향입니다.

```
                        ┌──────────────────────────────────────────┐
                        │   Personal AI Agent (orchestrator)       │
                        │   "내 과업을, 내 기기에서, 내 결정으로"    │
                        └───────┬──────────┬──────────┬────────────┘
                                │          │          │
                    ┌───────────▼──┐  ┌────▼─────┐  ┌─▼──────────────┐
                    │ Coding ASI   │  │Verify ASI│  │Industry ASI    │
                    │ 계획·코드 생성 │  │근거·계약검증│  │산업·경제 시나리오│
                    └───────┬──────┘  └────┬─────┘  └─┬──────────────┘
                            │              │          │
                    ┌───────▼──────────────▼──────────▼────────────┐
                    │        Evidence → Scenario → Recommendation   │
                    │              (strict contract, 저장 전 검사)   │
                    └───────────────────┬──────────────────────────┘
                                        │
                    ┌───────────────────▼──────────────────────────┐
                    │ Future Impact ASI → Governance ASI (사람 승인) │
                    └──────────────────────────────────────────────┘
```

**Core Loop**

`근거(Evidence) → 계획(Plan) → 생성(Proposal/Code) → 검증(Verification) → 산업·시나리오 분석(Industry & Scenario) → 장기 영향(Future Impact) → 최종 검증(Verification) → 사람 승인(Approval)`

## 지금 실제로 되는 것

- **Task-Driven**: 과업이 아니라 과업의 *상태*가 중심입니다. `Evidence`, `Plan`, `Proposal`, `Verification`, `ScenarioAnalysis`, `FutureImpact`, `Approval`이 모두 SQLite에 저장되고, 프로세스가 죽어도 마지막 완료 단계부터 재개합니다.
- **Control Tower 웹 UI**: 승인 대기, 진행 중 과업, 생성된 제안, 신뢰도 점수 대시보드. 과업 상세에서 파이프라인 전체(근거→계획→코드→검증→시나리오→장기 영향→승인)를 한 화면에서 봅니다.
- **오프라인 엔진**: 외부 API 없이 동작하는 결정론적 분석 엔진. 같은 과업은 같은 결과를 냅니다. 내장 지식팩은 "휴리스틱"으로 명시 표시되고, 과업 명세·제약·실행 환경은 "실측"으로 구분됩니다.
- **특화 ASI 5종**: 코딩 / 검증 / 산업 인텔리전스 / 미래 영향 / 거버넌스. 각 단계 로그에 어느 ASI가 처리했는지 기록됩니다 (`asi_trace`).
- **엄격한 근거 사슬**: 시나리오는 반드시 실재하는 근거 ID를 인용하고, 추천은 반드시 시나리오를 인용합니다. 근거를 몰래 끼워 넣거나, 부정 시나리오만으로 "채택"을 권고하거나, 확률 합이 1을 넘으면 저장 전에 거부됩니다.
- **승인 게이트**: 승인/거절/수정 요청이 모두 기록됩니다. 승인 전에는 어떤 부작용 있는 동작도 실행되지 않습니다. 수정 요청 시 근거는 그대로 두고 코딩 ASI만 새 버전을 생성합니다.
- **과업 메모리**: 같은 도메인의 선행 결정(승인·거절·검증 점수)이 다음 과업의 근거로 자동 편입됩니다. 첫 과업에서는 아무것도 지어내지 않고, 기록이 쌓인 뒤에만 메모리 근거가 생깁니다.
- **출처 명확성**: 모든 근거에 `[1]`, `[2]` 인용 번호와 `source_type`, `source_reference`(리포지토리 경로·과업 필드·로컬 테이블), `excerpt`, `observed_at`이 붙습니다. 시나리오·추천·장기 영향의 모든 주장은 이 번호로 출처 목록에 역추적됩니다.
- **음성**: 마이크 버튼으로 과업을 말해서 만들고(Web Speech API), 과업 상세·승인 화면에서 음성 브리핑을 들을 수 있습니다. 지원하지 않는 브라우저에서는 자동으로 숨겨지고 입력으로 대체됩니다.
- **자율성 수준**: “필요할 때만 물어보기”와 “중요한 실행 전 항상 확인” 중에서 고릅니다. 설정은 로컬 DB에 저장되고, 어느 쪽을 골라도 승인 게이트는 그대로 남습니다 (`GET/PUT /api/sovereignty`).
- **콘텐츠 · 승인 · 퍼널 (`/content`)**: 주제와 출처를 넣으면 0.5초 훅·3초 리텐션 비트·본문·채널별 메타데이터·AI 고지·19,000원(VAT 포함) CTA가 담긴 초안을 만들고, 정책 검사 15항목(출처 없는 수치 금지, **인용 대조**, PII·비밀값 14패턴 스캔, 과장 표현 금지, 채널 길이 한도 등)을 전부 통과한 산출물만 사람 승인 요청으로 넘깁니다. 승인은 발행 요청 digest(sha256)에 묶이고, 승인 뒤에만 발행 준비 패키지가 만들어지며, 실제 업로드·결제는 하지 않습니다. 5단계 퍼널(노출→0.5초 훅→3초 리텐션→CTA 클릭→템플릿 리드)을 기록하고 집계합니다.
- **인용 대조 (표기가 아니라 내용)**: `[출처 N]` 은 목록 안을 가리키는 것으로 끝나지 않습니다. 그 출처의 **발췌(excerpt)** 와 값·어휘 수준으로 대조합니다 — `3만 원`=`30,000원`, `1시간`=`60분`, `한 번`=`1회` 처럼 표기가 달라도 같은 값이면 통과하고, 발췌에 없는 수치는 인용 표기가 있어도 거부됩니다. 발췌가 없는 출처는 인용의 근거가 될 수 없습니다.
- **실행 증표 (grant)**: 부작용이 있는 행동은 정책 판정만으로 실행되지 않습니다. 사람 승인 뒤 게이트가 **HMAC-SHA256로 봉인된 1회용 grant**(기본 60초)를 발급하고, 그 grant는 행동·대상·인자 digest·근거 digest에 묶여 정확히 한 번만 소비됩니다. 소비는 조건부 UPDATE 한 번이라 두 실행이 같은 증표를 함께 쓰지 못합니다.
- **실행 전 확인 (clarify-before-build)**: 설명이 모자란 요청은 실행하지 않고 구조화된 질문을 돌려줍니다(`202`). 질문에는 왜 묻는지와 선택지가 붙고, 답이 없으면 기본값을 지어내지 않습니다. 질문에 답하지 않은 요청은 저장조차 하지 않습니다.
- **하나의 명령 표면**: 16개 명령이 이름·스키마·핸들러 하나씩만 갖습니다. 웹 UI, JSON API(`/api/commands`), CLI(`python -m backend.cli`), MCP 도구 형식(`/api/commands/tools`)이 모두 같은 레지스트리를 호출합니다.
- **템플릿 안내 · 무료 미리보기 (`/template`)**: 첫 유료 상품의 공개 페이지입니다. 구성과 **한계를 먼저** 적고(“SNS 자동 업로드가 아님”, “팩트체크 도구가 아님”, “결제 기능 없음”, “성과 보장 없음”), 아래 미리보기는 저장된 샘플이 아니라 **이 서버의 엔진이 요청 시점에 만든 결과**입니다(디지털 서명 digest·정책 검사 15항목·인용 대조 결과 포함, 저장 · LLM 호출 없음). 가격은 파일에 박지 않고 `/api/content/template` 설정에서 읽어, 가격을 바꿔도 낡은 숫자가 남지 않습니다.

## 창립 헌장 — 왜 이렇게 만들었나

기능 목록보다 먼저 정한 것이 있습니다. **이 기술이 어떤 세상에서 쓰여야 하는가**입니다.
HAXAGON의 설계 결정은 아래 다섯 문장에서 출발합니다.

1. **모든 주권은 민간에서 나옵니다.** 그래서 계정도, 중앙 서버도 없이 핵심 루프가 이 기기에서 돕니다 (로컬 우선). 기록은 `data/haxagon.db` 한 파일에 남고, 언제든 통째로 내보낼 수 있습니다.
2. **자본주의가 건전하고 정당하게 오래 가려면 기부와 순환이 있어야 합니다.** 기술과 자본은 다음 도전과 공익으로 돌아가야 합니다. 사용자의 기록도 플랫폼이 회수하지 않고 사용자에게 남습니다.
3. **중개자(플랫폼)가 민간을 착취해서는 안 됩니다.** 토큰 페이월도, 계정 종속도, 인위적인 이탈 비용도 만들지 않습니다. 핵심 루프는 무과금입니다.
4. **압도적인 기술력에는 자본이 붙어야 하고, 그 힘은 공익을 향해야 합니다.** 모든 인간은 동등하며 평등권과 자유권을 함께 가집니다. 그래서 어느 모듈도 사람 대신 승인하지 않고, 7세부터 90세까지 같은 화면을 씁니다.
5. **가진 사람이 힘든 사람을 알면서 돕지 않는 것은 창피한 일입니다.** 핵심 루프는 계속 무료로 두고, 공익·교육 목적 사용에는 비용을 받지 않습니다.

전문과, 아직 지키지 못한 부분의 경계는 **[`docs/FOUNDING_CHARTER.md`](docs/FOUNDING_CHARTER.md)** 에 있습니다.

## 핵심 원칙

> 아래 다섯 원칙은 위 헌장에서 바로 나옵니다.

1. **Task Driven, not Prompt Driven** — 대화가 끊겨도 과업은 살아 있습니다.
2. **Evidence → Scenario → Recommendation** — 인용 없는 결론은 저장되지 않습니다.
3. **Human-in-the-Loop** — 마지막 결정은 사람이 합니다. 거버넌스 ASI는 대신 결정하지 않습니다.
4. **Sovereign by design** — 계정도, 원격 저장소도, 토큰 과금도 없습니다. 데이터는 내 SQLite 파일에 있습니다.
5. **Zero-friction core** — 핵심 루프는 무료·로컬입니다. LLM API 키(BYOK)는 선택 사항입니다.

## 범용 시장에서도 통하는 이유

v1은 **빌더·창업자·CTO**의 코딩과 시장 판단에서 먼저 검증합니다. 하지만 제품의 중심은 코드 생성기가 아니라
`과업 → 근거 → 시나리오 → 검증 → 승인` 엔진입니다. 이 엔진이 요구하는 것은 도메인 지식이 아니라 **되돌리기 어려운 결정**입니다.

- 채용: 후보 평가 기준, 근거, 반대 시나리오, 최종 승인
- 계약·구매: 조건 비교, 리스크 시나리오, 장기 비용, 승인 기록
- 투자·자금: 가정, 하방 시나리오, 이해관계자 승인
- 개인 생활: 이사·보험·진로처럼 한 번 정하면 되돌리기 비싼 선택

코딩 ASI만 도메인별 산출물을 바꾸고, 검증·산업 인텔리전스·미래 영향·거버넌스 ASI는 그대로 재사용됩니다.
그래서 같은 제품이 개발 도구를 넘어 **개인과 조직의 고위험 의사결정 인프라**로 확장됩니다.

## 복리와 관성

HAXAGON의 성장 동력은 락인이 아니라 **축적**입니다.

- **Evidence Cache**: 반복되는 근거(보안 기준, 프레임워크 특성, 운영 함정)는 과업마다 다시 조사하지 않고 재사용됩니다. 대시보드가 실제 재사용 건수를 보여 줍니다.
- **Task Memory**: 같은 도메인의 승인·거절·검증 점수가 다음 과업의 근거로 들어갑니다. "지난번에 왜 거절했는지"를 에이전트가 기억합니다.
- **관성**: 과업이 쌓일수록 첫 제안의 품질이 올라가고, 재검토 비용이 줄고, 승인까지 걸리는 시간이 짧아집니다. 사용자가 떠나기 어려워지는 것이 아니라, **남아 있는 기록이 계속 이자를 내는** 구조입니다.
- **주권 유지**: 그 기록은 `data/haxagon.db` 한 파일에 있고, 언제든 복사·백업·삭제할 수 있습니다. 이탈 비용을 인위적으로 만들지 않습니다.

## 출처 명확성 (Perplexity-grade Source Provenance)

HAXAGON은 "그럴듯한 문장"을 신뢰의 단위로 삼지 않습니다. 모든 발견에는 번호가 붙은 출처가 있습니다.

- 각 근거(`Evidence`)는 `citation_index`(`[1]`, `[2]`…), `source_type`, `source_reference`, `excerpt`, `observed_at`, `confidence`를 함께 저장합니다.
- `source_reference`는 추적 가능한 포인터입니다:
  - 내장 지식 → `repo:backend/services/future_impact_service.py#PACKS[auth][0]` (저장소의 해당 항목으로 바로 확인)
  - 사용자 입력 → `task:tsk_…#description`
  - 실행 환경 → `runtime:python-3.12.16/linux`
  - 과업 기억 → `sqlite://data/haxagon.db#tasks?domain=backend&status=approved,rejected`
- 모든 시나리오·추천·장기 영향은 `citation_indices`로 출처를 인용합니다. 인용 없는 주장은 UI와 API 어디에도 표시되지 않습니다.
- 시나리오 분석 응답은 **Sources & Provenance** 목록(`sources`)을 함께 내려주며, UI의 `[n]` 배지는 그 목록의 해당 행으로 스크롤합니다.
- 내장 휴리스틱은 “휴리스틱”, 사용자 입력·런타임·과업 기억은 “실측”으로 구분됩니다.

## 음성과 퍼스널 에이전트 연속성

- **음성 입력**: 홈 화면의 큰 입력창과 새 작업 창에서 🎙 버튼을 누르고 말하면 제목/설명이 채워집니다. Web Speech API를 쓰며, 지원하지 않는 브라우저에서는 버튼이 자동으로 숨겨집니다(오프라인 음성 인식은 브라우저 정책에 따릅니다).
- **음성 브리핑**: 작업 상세와 승인 화면의 🔊 버튼이 현재 상태·검증 점수·권고·장기 영향·출처 수를 한국어로 읽어 줍니다. 손을 쓰지 않고 승인 여부를 판단할 때 쓰는 용도입니다.
- **연속성**: 에이전트는 매 세션 낯선 프롬프트를 받지 않습니다. 같은 분야의 선행 승인·거절·검증 점수와 재사용 근거가 다음 작업에 자동으로 들어갑니다. 기억은 사용자의 SQLite에 있고, 사용자가 언제든 읽고 지울 수 있습니다.

## 개인 비서 경험 (Personal assistant experience)

개인 비서에게 기대하는 것들을 한 화면에 모았습니다. 홈은 큰 입력창 하나로 두고, 나머지는 전부 **`상세·설정`** 탭에 넣었습니다.

| 경험 | 지금 상태 | 어디서 |
|---|---|---|
| 말로 시키기 · 음성 브리핑 | ✅ 동작 | 홈 입력창 🎙, 작업 상세 🔊 |
| 한 번에 하나, 쉬운 말로 | ✅ 동작 | 홈 · 내 작업 |
| 자율성 수준 (Approval Policy) | ✅ 동작 | 상세·설정 › 자율성 수준 |
| 축적되는 기억 (Task Memory · Evidence Cache) | ✅ 동작 | 상세·설정 › 쌓여 가는 근거 |
| 데이터 주권 (로컬 저장 · 무과금) | ✅ 동작 | 상세·설정 › 데이터 주권 |
| 백그라운드 감시 · 예약 실행 (Watchdog ASI) | 🟡 로드맵 | 상세·설정 › 백그라운드 감시 |

**자율성 수준**은 사용자가 고르고, 선택은 이 기기의 SQLite에만 저장됩니다.

- `필요할 때만 물어보기` (기본값): 조사·비교·초안까지는 에이전트가 알아서 하고, **승인 게이트**에서만 물어봅니다.
- `중요한 실행 전 항상 확인`: 같은 과업이라도 파이프라인을 시작하기 전에 먼저 물어봅니다. 작업은 “대기”로 접수되고, 사용자가 **계속하기**를 누르면 움직입니다.
- 어느 쪽을 골라도 **마지막 승인은 사람이** 합니다. 자율성 설정이 승인 게이트를 없애지는 않습니다.

**백그라운드 감시 · 예약 실행(Watchdog ASI)** 은 “맡긴 일을 대신 지켜보고, 정해진 때에 알아서 움직이는” 개인 비서 경험의 다음 조각입니다.
v1은 실패한 작업의 이유와 마지막 단계를 남겨 **버튼 한 번으로 이어서 시작**하는 데까지 동작하고, 조건 감시·예약 실행 자체는 아직 로드맵입니다([`docs/ASI_ROADMAP.md`](docs/ASI_ROADMAP.md)).

## 쉬운 화면, 깊은 기술

- 기본 화면은 **큰 입력창 하나 + 음성 입력 + “시작하기”** 뿐입니다. 설명을 읽지 않아도 바로 적을 수 있고, 에이전트가 확인을 기다릴 때만 입력창 아래에 **“확인할 일 N건”** 한 줄이 나타나 목록을 펼칩니다.
- 승인은 그 목록이나 작업 상세에서 **승인하기 / 다시 검토 / 그만두기**로 처리하고, 결정 전에는 이유를 한 줄로 남깁니다. 상세 화면은 이 결정을 대화창이 아니라 같은 화면 안에서 확인합니다.
- 상단 탐색은 **홈 · 내 작업 · 상세·설정** 세 개뿐입니다. 전문용어·근거 출처·ASI 점수·파이프라인 로그·원본 제안 코드는 작업 상세의 **“상세 기술 보기 (Technical View)”** 접이식 영역에만 있습니다.
- 고대비 색상, 큰 글자, 키보드 포커스, 스크린리더 라벨을 적용해 7세부터 90세까지 같은 화면을 쓸 수 있게 했습니다.

## 보안 계층 (선택형)

아무것도 설정하지 않으면 예전과 똑같은 로컬 도구입니다. 아래는 필요할 때 켜는 통제이며, 켜는 방법은 환경변수입니다. 자세한 범위와 한계는 [`docs/SECURITY.md`](docs/SECURITY.md)에 그대로 적어 두었습니다.

- **API 토큰 인증**: `HAXAGON_AUTH_TOKEN`을 설정하면 `/api/*`(단 `/api/health`)가 `Authorization: Bearer <token>`을 요구합니다. 비교는 `hmac.compare_digest`(상수 시간)이고, 토큰을 요구하도록 설정했는데 토큰이 없으면 전부 거부합니다(fail-closed). 웹 UI는 401을 만나면 토큰을 한 번 묻고 `sessionStorage`/`localStorage`에만 보관합니다.
- **요청 한도**: 클라이언트당 분당 120회(설정 가능) 슬라이딩 윈도우. 초과하면 `429` + `Retry-After`. `/api/health`는 예외입니다.
- **밖으로 나가는 값만 마스킹**: LLM 프롬프트와 로그는 개인키·클라우드 키·GitHub/Google/Slack/Stripe 토큰·JWT·Bearer·DB URL 자격증명·주민번호·전화번호·이메일 **14종**을 `[REDACTED:라벨]`로 바꾼 뒤 나갑니다. 값의 접두사조차 남기지 않습니다.
- **인가 게이트**: 에이전트의 행동은 거부 우선 정책(`POST /api/agent/actions`)을 통과합니다. 파괴적 행동은 사람 승인 대기열로 가고, 승인은 요청 digest에 묶여 다른 요청에 재사용할 수 없습니다.
- **해시체인 감사 로그**: 인가·승인·사람 결정이 SHA-256 체인으로 이어집니다(`GET /api/audit-logs`). 행을 고치거나 지우면 `verify`가 실패합니다.

## 데이터 주권과 데이터 플라이휠

HAXAGON은 **개인이 소유하는 소버린 에이전트**입니다.

- 과업·근거·검증·결정은 `data/haxagon.db` 한 파일에만 저장됩니다.
- 핵심 파이프라인은 **토큰 페이월 없이 무료**로 돌아갑니다. 외부 모델은 사용자가 자기 키를 넣을 때만 쓰입니다.
- **익명 검증 트레이스 기여**는 대시보드의 토글로 켜고 끕니다. **기본값은 꺼짐**입니다.
- 정직하게 말하면: **v1은 기여 설정을 로컬에 저장만 하고 어떤 데이터도 외부로 전송하지 않습니다** (`transport: "none"`). 집단 ASI를 개선하는 플라이휠은 별도의 명시적 내보내기 경로로만 붙일 수 있게 설계했습니다. 몰래 켜지는 기본값은 만들지 않습니다.

## 저장소 구조

```
backend/
  main.py                  FastAPI 앱 · 정적 UI 서빙
  config.py                환경변수 기반 설정 (기본값 = 오프라인)
  database.py              SQLAlchemy 2.0 + SQLite (WAL, FK)
  models/                  task, evidence, proposal, verification, scenario_analysis, settings
  schemas/                 Pydantic v2 — scenario_analysis.py 가 엄격한 사슬 계약
  services/
    orchestrator.py        Personal AI Agent 오케스트레이터 + 승인 게이트
    asi_registry.py        특화 ASI 5종 정의 (단계 소유권)
    future_impact_service.py  결정론적 오프라인 엔진
    analysis_service.py    검증된 분석 저장
    memory_service.py      과업 메모리 · Evidence Cache 재사용 측정
    task_service.py        과업 CRUD · 단계 기록 · 통계
    llm_provider.py        선택적 LLM 훅 (실패 시 로컬 폴백)
    sovereignty_service.py 주권·기여 설정
  security/
    auth.py                Bearer 토큰 검증 (hmac.compare_digest, fail-closed)
    rate_limit.py          클라이언트별 분당 요청 한도 (슬라이딩 윈도우)
    redaction.py           비밀·PII 14패턴 마스킹 (프롬프트·로그)
    custos_gate.py         거부 우선 인가 게이트 · 사람 승인 · SHA-256 해시체인 감사
    middleware.py          인증·한도·보안 헤더를 한 곳에서 강제
  routers/                 tasks, scenario_analysis, learning, memory, content, system, audit
  static/                  Control Tower UI (의존성 없는 HTML/CSS/JS)
tests/                     핵심 루프·계약·주권·화면·헌장 테스트
docs/FOUNDING_CHARTER.md   창립 헌장 — 주권·순환·착취 금지·평등권, 그리고 한계
docs/ARCHITECTURE.md       상태 머신·재개 규칙·계약 상세
Dockerfile · docker-compose.yml · run_offline.sh · run_offline.bat
docs/ENTERPRISE.md      기업 도입 체크리스트 (감사·통합·보안·백업)
docs/ASI_ROADMAP.md     Stage 1/2 특화 ASI 로드맵 · 창업 원칙
docs/SECURITY.md        보안 모델 — 토큰 인증·마스킹·인가 게이트·감사 체인과 남은 위험
.github/workflows/ci.yml  push/PR마다 pytest -v + bandit (scripts/ci.yml을 복사해 활성화)
```

## 빠른 시작

### 1) 웹 서버로 실행 (개발 · 항상 켜 두기)

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

→ http://localhost:8000 에서 Control Tower가 열립니다. API 문서는 `/docs`.

### 2) 다운로드해서 오프라인 실행 (인터넷 없이)

**macOS / Linux**

```bash
bash run_offline.sh
```

**Windows**

```bat
run_offline.bat
```

스크립트가 `.venv` 생성 → 의존성 설치 → SQLite 초기화 → 브라우저 열기까지 처리합니다.
이후 인터넷이 끊겨도 과업 생성·검증·승인이 모두 동작합니다.

오프라인 배포용 zip 만들기:

```bash
./scripts/make_offline_bundle.sh 1.0.0
# → dist/haxagon-1.0.0-offline.zip
```

### 3) Docker (항상 켜져 있는 서버)

```bash
docker compose up -d --build
# 또는
docker build -t haxagon:1.0.0 .
docker run -d -p 8000:8000 -v haxagon_data:/data haxagon:1.0.0
```

`/data` 볼륨에 SQLite가 남습니다. Oracle Always Free VM, 개인 NAS, 작은 VPS 어디든
`docker compose up -d` + 리버스 프록시면 됩니다.

> 호스팅 계정 개설·결제는 사용자(또는 보호자)의 몫입니다. 이 저장소는 배포 설정만 제공합니다.

### 4) 1-Click 웹 배포 (Render) & Google Search Console

저장소 루트의 `render.yaml`(Render Blueprint)로 Docker 이미지를 그대로 웹에 올립니다.

**배포 URL** — 아래 링크를 열고 Render 계정으로 GitHub를 연결한 뒤 **Apply**만 누르면 됩니다.

https://render.com/deploy?repo=https://github.com/hanyeolhui09twinx-art/Haxagon-the-new-ICONs-

`render.yaml`이 자동으로 설정하는 것:

| 항목 | 값 |
|---|---|
| 런타임 | `runtime: docker` (저장소의 `Dockerfile` 그대로 빌드) |
| 플랜 | `free` (카드 등록 없이 $0) · `starter`로 올리면 상시 구동 |
| 리전 | `singapore` (한국에서 가장 가까운 리전) |
| 헬스체크 | `GET /api/health` |
| 환경변수 | `HAXAGON_DB_PATH=/data/haxagon.db`, `HAXAGON_AUTO_RUN=true`, `HAXAGON_LLM_PROVIDER=none` |
| 자동 배포 | `main` 브랜치 커밋 시 |

배포가 끝나면 `https://<서비스이름>.onrender.com` 주소가 나옵니다. Render가 넣어 주는
`RENDER_EXTERNAL_URL`을 읽어 `/robots.txt`와 `/sitemap.xml`이 그 주소로 자동 생성되므로
따로 설정할 값은 없습니다. 커스텀 도메인을 붙였다면 `PUBLIC_BASE_URL`만 지정하세요.

> **알아 둘 제약 (Free 플랜)**
> - 15분간 요청이 없으면 잠들고, 다음 접속 때 약 1분간 깨어납니다.
> - 파일시스템이 휘발성이라 **재배포·재시작·잠들기 때마다 SQLite 데이터가 초기화됩니다.**
>   과업·근거·승인 기록을 계속 보관하려면 `render.yaml`의 주석 안내대로 `plan: starter`와
>   `/data` 디스크를 켜세요(유료).
> - 토큰을 설정하지 않으면 **주소를 아는 누구나 과업 목록을 볼 수 있습니다.** 공개 데모에 올린다면
>   Render 대시보드에서 `HAXAGON_AUTH_TOKEN`을 설정하세요(그러면 `/api/*`가 Bearer 토큰을 요구합니다).
>   그래도 공개 데모에는 개인정보·민감정보를 입력하지 마세요.

**Google Search Console 등록 (색인 요청)**

1. https://search.google.com/search-console 에서 **속성 추가 → URL 접두어**에 배포 주소를 넣습니다.
   (커스텀 도메인이면 **도메인** 속성 + DNS TXT 레코드가 더 깔끔합니다.)
2. 소유 확인에서 **HTML 태그** 방식을 고르면 `<meta name="google-site-verification" ...>` 한 줄이 나옵니다.
   그 줄을 `backend/static/index.html`의 `<head>` 안에 붙이고 커밋→푸시하면 Render가 자동 재배포합니다.
3. **Sitemaps**에 `sitemap.xml`을 제출합니다. `robots.txt`에는 이미 `Sitemap:` 줄이 있어
   크롤러가 자동으로 찾습니다.
4. **URL 검사**에 배포 주소를 넣고 **색인 생성 요청**을 누릅니다. 반영까지 보통 며칠 걸립니다.

확인용 주소: `https://<서비스이름>.onrender.com/robots.txt`, `/sitemap.xml`.

## 기업 도입 (on-premise / private cloud)

도입은 한 줄입니다.

```bash
cp .env.example .env && docker compose up -d --build
```

- **데이터가 회사 밖으로 나가지 않습니다.** 기본 엔진은 외부 API를 호출하지 않고, `/data` 볼륨의 SQLite에만 저장합니다. 폐쇄망에서도 그대로 동작합니다.
- **감사 추적(audit trail)**: `stage_log`에 단계·담당 ASI·시각·소요시간·결과가, `verifications`에 검사 항목별 통과 여부가, 승인/거절/수정 요청에 결정자·사유·시각이 남습니다.
- **통합은 OpenAPI로**: `/docs`(Swagger UI), `/redoc`, `/openapi.json`이 기본 제공됩니다. 기존 티켓·CI·Slack 워크플로에서 `POST /api/tasks`, `POST /api/tasks/{id}/decision`만 호출하면 됩니다.
- **내보내기**: `GET /api/tasks/{id}/export`가 근거·검증·시나리오·출처·결정을 포함한 전체 JSON을 내려줍니다. 보관·이관·감사 제출용입니다.
- **제로 락인**: 라이선스 서버, 계정 서버, 데이터 업로드가 없습니다. `data/haxagon.db` 파일과 export JSON이 곧 자산입니다.
- **권장 배치**: 리버스 프록시(TLS) + 사내 SSO를 앞단에 두고, `HAXAGON_AUTH_TOKEN`으로 API 토큰 인증을 켜세요. 토큰은 사용자 계정·권한 관리가 아니라 **단일 운영자 접근 제어**입니다. 상세: [`docs/SECURITY.md`](docs/SECURITY.md). 백업은 `/data` 볼륨 스냅샷으로 충분합니다.
- 상세 체크리스트: [`docs/ENTERPRISE.md`](docs/ENTERPRISE.md)

## 환경변수

`.env.example` 참고. 전부 선택 사항이며, 아무것도 설정하지 않으면 완전 오프라인으로 동작합니다.

| 변수 | 기본값 | 설명 |
|---|---|---|
| `HAXAGON_DB_PATH` | `./data/haxagon.db` | SQLite 파일 경로 |
| `HAXAGON_AUTO_RUN` | `true` | 과업 생성 즉시 파이프라인 실행 |
| `HAXAGON_LLM_PROVIDER` | `none` | `none`이면 오프라인 엔진. `github_models`(프리셋) 또는 그 밖의 값은 OpenAI 호환 엔드포인트 |
| `HAXAGON_LLM_BASE_URL` | 프리셋 값 | 엔드포인트. `github_models` 프리셋 기본값은 `https://models.github.ai/inference` |
| `HAXAGON_LLM_API_KEY` | 없음 | BYOK 키. 없으면 `GITHUB_MODELS_TOKEN` → `GITHUB_TOKEN` 순으로 사용 |
| `HAXAGON_LLM_MODEL` | 프리셋 값 | 모델 이름. `github_models` 프리셋 기본값은 `openai/gpt-4o-mini` |
| `HAXAGON_LLM_MAX_TOKENS` | `512` | 보강 응답 최대 토큰 |
| `HAXAGON_AUTH_TOKEN` | 없음 | 설정하면 `/api/*`(단 `/api/health`)가 `Authorization: Bearer <token>`을 요구 |
| `HAXAGON_API_TOKEN` | 없음 | `HAXAGON_AUTH_TOKEN`의 별칭 |
| `HAXAGON_REQUIRE_AUTH` | `false` | 토큰이 아직 없어도 인증을 요구(fail-closed). `HAXAGON_ENV=production`이면 기본 `true` |
| `HAXAGON_RATE_LIMIT_PER_MIN` | `120` | 클라이언트당 분당 요청 수. `0`이면 비활성 |
| `HAXAGON_CORS_ORIGINS` | 없음 | 별도 프런트엔드용 CORS |
| `HAXAGON_TEMPLATE_PRICE_KRW` | `19000` | 콘텐츠 CTA가 가리키는 템플릿 가격 |
| `HAXAGON_TEMPLATE_PRICE_LABEL` | `19,000원(VAT 포함)` | 발행물에 들어가는 가격 표기(미설정 시 가격에서 생성) |
| `HAXAGON_TEMPLATE_CTA_URL` | 없음 | CTA 신청 링크. 비워 두면 링크는 숨기고 가격 표기만 남깁니다 |
| `PUBLIC_BASE_URL` | 없음 | `robots.txt`·`sitemap.xml`에 쓸 절대 주소. 미설정 시 `RENDER_EXTERNAL_URL` → 요청 주소 순으로 자동 사용 |

## API 요약

| Method | Path | 설명 |
|---|---|---|
| GET | `/` | Control Tower UI |
| GET | `/robots.txt` · `/sitemap.xml` | 크롤러용 색인 정책·사이트맵 |
| GET | `/api/health` · `/api/stats` · `/api/meta` | 상태·통계·메타 |
| GET | `/api/asi-modules` | 특화 ASI 구성과 명제 |
| GET/PUT | `/api/sovereignty` | 로컬 우선·기여 토글·자율성 수준(`approval_policy`) |
| POST/GET | `/api/tasks` | 과업 생성·목록 |
| GET | `/api/tasks/{id}` | 전체 파이프라인 |
| POST | `/api/tasks/{id}/run` | 실행·재개 |
| POST | `/api/tasks/{id}/decision` | 승인·거절·수정 요청 |
| GET | `/api/tasks/{id}/export` | 감사·이관용 전체 JSON |
| POST | `/api/scenario-analysis/validate` | 엄격 계약 사전 검사 (저장 없음) |
| POST | `/api/scenario-analysis` | 검증 후 저장 |
| GET | `/api/scenario-analysis/{id}` | 저장된 분석 |
| GET | `/learning` | 학습 ASI 검토 화면 (규칙 승인 게이트 + 메모리 검색) |
| GET | `/content` | 콘텐츠 스튜디오 — 초안·정책 검사·승인·발행 준비물·퍼널 |
| GET | `/template` | 콘텐츠 템플릿 안내 — 구성·한계·무료 미리보기 (토큰 없이 열림) |
| GET | `/api/content/template/preview` | 고정 예시를 실제 엔진으로 방금 생성한 결과 (토큰 없이 읽힘 · 저장 없음 · 입력 없음) |
| POST | `/api/content/generate` | 초안 생성 + 정책 검사 (결과에 `policy`, `artifact_digest` 포함) |
| GET | `/api/content/artifacts` · `/api/content/artifacts/{id}` | 산출물 목록·상세 (정책 verdict 포함) |
| POST | `/api/content/artifacts/{id}/publish` | 게이트 경유 발행 요청 → `202`(사람 승인 대기) · `200`(발행 준비물) · `422`(정책 실패·변조) · `403`(게이트 거부) |
| POST/GET | `/api/content/funnel` | 5단계 퍼널 이벤트 기록 · 집계 (GET은 토큰 없이도 읽힘) |
| GET | `/api/content/template` | 템플릿 가격·CTA 설정 (토큰 없이도 읽힘) |
| GET/POST | `/api/learning/rules` · `/api/learning/extract` | 규칙 후보 조회 · 추출 (자동 적용 없음) |
| POST | `/api/learning/rules/{id}/decision` | 승인(→active) · 철회(reject/retire) |
| GET | `/api/memory/search` · `/api/memory/events` | 원문 이벤트 로그 검색(FTS5) · 조회 |
| GET | `/api/memory/aggregate` · `/api/memory/stats` | 질의 시점 집계 · 인덱스 상태 |
| POST | `/api/agent/actions` | 에이전트 행동 인가 요청 → `ALLOW`(200) · `HUMAN_APPROVAL`(202) · `BLOCK`(403) |
| GET/POST | `/api/agent/approvals` · `/api/agent/approvals/{id}/review` | 사람 승인 대기열 · 승인/거절 |
| GET | `/api/audit-logs` · `/api/audit-logs/verify` | 해시체인 감사 로그 · 체인 무결성 검증 |
| GET | `/api/agent/grants` | 발급된 실행 증표 목록(토큰은 저장·노출하지 않음) |
| GET | `/api/commands` · `/api/commands/tools` | 명령 레지스트리(JSON Schema) · MCP 도구 형식 |
| POST | `/api/commands/execute` | 명령 하나를 이름으로 실행 (`404`/`422`/`202` 확인 필요) |

## 테스트

```bash
pip install -r requirements-dev.txt
pytest -q
# 480 passed
python -m bandit -r backend
# 0 High, 0 Medium, 0 Low
python scripts/check_ui.py
# UI 정적 검사 통과 (문법 · id 참조 · 외부 리소스 · 터치 토큰 · fetch 경로)
```

테스트가 검증하는 것:

- 핵심 루프가 근거→계획→생성→검증→시나리오→장기 영향→최종 검증→승인까지 도달하는지
- 시나리오/추천의 근거 인용 무결성(사슬 위반 유형별 거부)
- 중단 후 새 프로세스에서 재개했을 때 근거·제안이 중복 생성되지 않는지
- 수정 요청 시 근거를 재사용하고 제안 버전만 올라가는지
- 오프라인 엔진의 결정성과 "실측/휴리스틱" 구분
- 출처 번호(`citation_index`)·`source_reference`·`observed_at`이 모든 근거에 있고, 시나리오·추천·영향 인용이 실제 출처를 가리키는지
- 과업 메모리·Evidence Cache 재사용 지표가 실제로 쌓이는지
- 추가 전용 이벤트 로그가 파이프라인 단계·근거·검증·사람 결정을 모두 남기고, ORM과 DB 트리거 양쪽에서 수정·삭제가 거부되는지
- 요약이 버린 맥락을 FTS5(한국어 부분/짧은 단어) 검색과 질의 시점 집계로 되찾을 수 있는지, 검색 방식이 응답에 정직하게 표시되는지
- Learning ASI가 승인·거절·검증 실패·실행 기록에서 규칙 후보를 만들되 자동 적용이 0건인지, 사람이 승인한 규칙만 이후 과업의 근거→시나리오→추천 사슬에 실제로 인용되는지
- 철회한 규칙이 재추출로 되살아나지 않고, 실측 근거 건수와 신뢰도(Wilson 하한)가 실제 기록과 일치하는지
- 주권 설정 기본값(기여 꺼짐·전송 없음)과 변경 지속성
- 자율성 수준(Approval Policy)이 저장되고, `always_confirm`에서는 작업이 확인을 기다린 뒤 실행되는지
- `robots.txt`·`sitemap.xml`·OpenGraph 메타 태그가 크롤러·검색엔진 요구사항을 만족하는지
- 창립 헌장의 다섯 문장이 문서·README·`상세·설정` 화면에서 어긋나지 않고, 지키지 못한 부분도 함께 적혀 있는지
- 토큰을 설정했을 때 모든 변경 API와 민감 조회(`/api/memory/events`, `/api/audit-logs`)가 401로 막히고, 올바른 토큰으로만 통과하는지 (`hmac.compare_digest` 검증, 오류 시 fail-closed)
- 분당 요청 한도가 실제로 429와 `Retry-After`를 돌려주고, `/api/health`는 예외이며, 한도가 창(window)과 함께 풀리는지
- 밖으로 나가는 LLM 프롬프트에서 비밀키·토큰·주민번호·전화번호·이메일이 `[REDACTED:…]`로 바뀌고, 일반 한국어 과업 문장은 건드리지 않는지
- 게이트가 미등록 에이전트·미등록 행동·범위 밖 리소스를 거부하고, 파괴적 행동은 사람 승인을 거치며, 원문 자격증명 파라미터를 422로 거부하는지
- 감사 로그가 SHA-256 해시체인으로 이어지고, 행을 SQL로 고치거나 지우면 검증이 실패하며, ORM으로는 수정·삭제가 아예 거부되는지
- GitHub Models 프리셋(`models.github.ai/inference`)과 `max_tokens`가 적용되고, 토큰 없음·타임아웃·HTTP 오류·깨진 JSON에서 결정론적 로컬 엔진으로 폴백하는지
- 콘텐츠 정책 검사가 0.5초 훅·출처·AI 고지 누락, 출처 없는 수치, PII·비밀값, 과장 표현, 채널 길이 초과를 실제로 막고, 통과한 산출물만 사람 승인 대기로 넘어가는지
- 승인 전에는 `publish_ready`로 넘어가지 않고, 승인은 그 digest에만 유효하며, 승인 뒤 행을 고치면 발행이 422로 거부되고, 발행 파라미터가 16KiB 상한 안에서 `content_id`·digest·제목·채널만 담는지
- 인용이 발췌와 값·어휘 수준으로 대조되는지 (같은 값을 다르게 쓴 표기는 통과, 발췌에 없는 수치·인용문은 거부, 발췌 없는 출처는 근거 불가)
- 부작용 행동이 근거 없이 실행되지 않고, 증표가 다른 대상·인자·근거에 쓰이지 못하며, 두 번 소비되지 않고, 만료된 뒤에는 사용할 수 없는지
- 모호한 요청이 저장되지 않고 질문으로 돌아오며(`202`), 명확한 요청은 그대로 실행되는지
- 16개 명령이 UI 라우트와 같은 결과를 내고, 잘못된 인자가 필드 위치와 함께 422로 돌아오며, CLI가 같은 레지스트리를 호출하는지

## 오픈소스 기반 vs 자체 개발

기반은 검증된 허용 라이선스 오픈소스로 단단하게, 차별점은 직접 구현했습니다.

| 구분 | 구성 | 라이선스 |
|---|---|---|
| 기반 | FastAPI, Starlette | MIT / BSD-3-Clause |
| 기반 | Pydantic v2 | MIT |
| 기반 | SQLAlchemy 2.0 | MIT |
| 기반 | Uvicorn | BSD-3-Clause |
| 개발 | pytest, httpx | MIT / BSD-3-Clause |
| **자체 개발** | Personal AI Agent 오케스트레이터 | — |
| **자체 개발** | 특화 ASI 6종과 단계 소유권 | — |
| **자체 개발** | Learning ASI — 규칙 후보 추출 + 사람 승인 게이트 | — |
| **자체 개발** | 추가 전용 이벤트 로그 + SQLite FTS5 검색/집계 | — |
| **자체 개발** | Evidence→Scenario→Recommendation 엄격 계약 | — |
| **자체 개발** | Task 재개 상태·메모리 엔진 | — |
| **자체 개발** | 결정론적 오프라인 분석 엔진 | — |
| **자체 개발** | Control Tower UI (무의존성 HTML/CSS/JS) | — |

외부 CDN·폰트·분석 스크립트를 쓰지 않아 오프라인에서도 UI가 그대로 뜹니다.

## 현재 한계 (v1)

- 오프라인 엔진은 **의사결정 지원 프로토타입**입니다. 실제 취약점 스캐너나 재무 모델이 아닙니다.
- 시나리오 확률은 휴리스틱 가중치이지 보정된 예측이 아닙니다.
- 인증은 **선택형 단일 토큰**입니다. 사용자 계정·역할·SSO는 없고, 토큰을 설정하지 않으면 예전처럼 인증 없이 동작합니다(localhost 전용). 인터넷에 노출한다면 `HAXAGON_AUTH_TOKEN`과 리버스 프록시 TLS를 함께 쓰세요.
- 감사 게이트는 인가·기록 계층입니다. 외부 도구 자격 증명을 갖지 않으므로 `ALLOW`는 "실행해도 된다"는 결정이며, 실제 실행은 별도 어댑터가 맡습니다.
- 단일 프로세스 SQLite입니다. 다중 작성자 규모에서는 서버형 DB로 옮겨야 합니다.
- 자동 패치는 "제안"까지입니다. 실제 적용·배포는 사람의 승인 뒤에 별도로 붙입니다.
- 콘텐츠 워크플로는 **발행 준비물**까지입니다. SNS 업로드 API·결제·정산은 붙어 있지 않습니다. 출처는 제공된 목록의 URL 형식만 확인하며 본문 내용을 대조 검증하지는 않습니다.
- 퍼널은 기록된 이벤트의 카운터입니다. 광고 플랫폼의 실제 노출·시청 데이터와 자동으로 맞추지 않습니다.

## 로드맵

전체 ASI 로드맵과 창업 원칙은 **[`docs/ASI_ROADMAP.md`](docs/ASI_ROADMAP.md)** 에 정리했습니다.

- **Stage 1 · Core Foundation ASI**: Coding, Security/Hacking, Learning, Watchdog/Monitoring, Integration/Automation, Screen & Data Preservation(Memory), UI & Design
- **Stage 2 · Domain Expansion ASI**: Management, Macroeconomics, Microeconomics, Market Analysis, Company Analysis, Unified Protocol, Advisory/Counseling
- v1 완료: Coding · Memory · UI (Stage 1), Industry/Market · Future Impact (Stage 2 확장), Verification · Governance (횡단)
- v1 완료: Learning (규칙 추출 + 사람 승인 게이트), 추가 전용 메모리 로그 + FTS5
- v1 부분/예정: Security(정적 점검), Integration(OpenAPI/Docker), Watchdog(로드맵)

단기 로드맵:

- [x] Learning ASI — 승인·거절·검증 실패·실행 기록에서 규칙 후보를 추출하고 사람이 승인한 규칙만 지식팩에 반영
- [ ] Watchdog ASI — 실행 시간·실패율·비용 급증 감지와 자동 중단
- [ ] Security ASI 심화 — 샌드박스 재현·패치·회귀 테스트
- [ ] Integration ASI — CI·티켓·메신저 커넥터
- [ ] Stage 2 — Market → Company → Management → Macro/Micro → Advisory

## License

프로젝트 라이선스는 아직 정하지 않았습니다(저장소 소유자 결정 사항). 사용한 오픈소스 의존성의 라이선스는
`docs/OPEN-SOURCE.md`에 정리했습니다.

---
*Built from 0 to 1.*
