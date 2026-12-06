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

## 핵심 원칙

1. **Task Driven, not Prompt Driven** — 대화가 끊겨도 과업은 살아 있습니다.
2. **Evidence → Scenario → Recommendation** — 인용 없는 결론은 저장되지 않습니다.
3. **Human-in-the-Loop** — 마지막 결정은 사람이 합니다. 거버넌스 ASI는 대신 결정하지 않습니다.
4. **Sovereign by design** — 계정도, 원격 저장소도, 토큰 과금도 없습니다. 데이터는 내 SQLite 파일에 있습니다.
5. **Zero-friction core** — 핵심 루프는 무료·로컬입니다. LLM API 키(BYOK)는 선택 사항입니다.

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
    task_service.py        과업 CRUD · 단계 기록 · 통계
    llm_provider.py        선택적 LLM 훅 (실패 시 로컬 폴백)
    sovereignty_service.py 주권·기여 설정
  routers/                 tasks, scenario_analysis, system
  static/                  Control Tower UI (의존성 없는 HTML/CSS/JS)
tests/                     53개 테스트
docs/ARCHITECTURE.md       상태 머신·재개 규칙·계약 상세
Dockerfile · docker-compose.yml · run_offline.sh · run_offline.bat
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
./run_offline.sh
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

## 환경변수

`.env.example` 참고. 전부 선택 사항이며, 아무것도 설정하지 않으면 완전 오프라인으로 동작합니다.

| 변수 | 기본값 | 설명 |
|---|---|---|
| `HAXAGON_DB_PATH` | `./data/haxagon.db` | SQLite 파일 경로 |
| `HAXAGON_AUTO_RUN` | `true` | 과업 생성 즉시 파이프라인 실행 |
| `HAXAGON_LLM_PROVIDER` | `none` | `openai-compatible`일 때만 LLM 보강 |
| `HAXAGON_LLM_BASE_URL` | OpenAI | 호환 엔드포인트 |
| `HAXAGON_LLM_API_KEY` | 없음 | BYOK 키 |
| `HAXAGON_LLM_MODEL` | `gpt-4o-mini` | 모델 이름 |
| `HAXAGON_CORS_ORIGINS` | 없음 | 별도 프런트엔드용 CORS |

## API 요약

| Method | Path | 설명 |
|---|---|---|
| GET | `/` | Control Tower UI |
| GET | `/api/health` · `/api/stats` · `/api/meta` | 상태·통계·메타 |
| GET | `/api/asi-modules` | 특화 ASI 구성과 명제 |
| GET/PUT | `/api/sovereignty` | 로컬 우선·기여 토글 |
| POST/GET | `/api/tasks` | 과업 생성·목록 |
| GET | `/api/tasks/{id}` | 전체 파이프라인 |
| POST | `/api/tasks/{id}/run` | 실행·재개 |
| POST | `/api/tasks/{id}/decision` | 승인·거절·수정 요청 |
| POST | `/api/scenario-analysis/validate` | 엄격 계약 사전 검사 (저장 없음) |
| POST | `/api/scenario-analysis` | 검증 후 저장 |
| GET | `/api/scenario-analysis/{id}` | 저장된 분석 |

## 테스트

```bash
pip install -r requirements-dev.txt
pytest -q
# 53 passed
```

테스트가 검증하는 것:

- 핵심 루프가 근거→계획→생성→검증→시나리오→장기 영향→최종 검증→승인까지 도달하는지
- 시나리오/추천의 근거 인용 무결성(사슬 위반 유형별 거부)
- 중단 후 새 프로세스에서 재개했을 때 근거·제안이 중복 생성되지 않는지
- 수정 요청 시 근거를 재사용하고 제안 버전만 올라가는지
- 오프라인 엔진의 결정성과 "실측/휴리스틱" 구분
- 주권 설정 기본값(기여 꺼짐·전송 없음)과 변경 지속성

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
| **자체 개발** | 특화 ASI 5종과 단계 소유권 | — |
| **자체 개발** | Evidence→Scenario→Recommendation 엄격 계약 | — |
| **자체 개발** | Task 재개 상태·메모리 엔진 | — |
| **자체 개발** | 결정론적 오프라인 분석 엔진 | — |
| **자체 개발** | Control Tower UI (무의존성 HTML/CSS/JS) | — |

외부 CDN·폰트·분석 스크립트를 쓰지 않아 오프라인에서도 UI가 그대로 뜹니다.

## 현재 한계 (v1)

- 오프라인 엔진은 **의사결정 지원 프로토타입**입니다. 실제 취약점 스캐너나 재무 모델이 아닙니다.
- 시나리오 확률은 휴리스틱 가중치이지 보정된 예측이 아닙니다.
- 인증 계층이 없습니다. localhost 또는 신뢰하는 리버스 프록시 뒤에서만 노출하세요.
- 단일 프로세스 SQLite입니다. 다중 작성자 규모에서는 서버형 DB로 옮겨야 합니다.
- 자동 패치는 "제안"까지입니다. 실제 적용·배포는 사람의 승인 뒤에 별도로 붙입니다.

## 로드맵

- [ ] 실측 데이터 커넥터(텔레메트리·취약점 DB)와 근거 신뢰도 보정
- [ ] 승인된 패치의 샌드박스 적용·회귀 테스트 자동화
- [ ] 익명 검증 트레이스의 명시적 내보내기(사용자가 직접 실행)
- [ ] 다중 사용자·조직 모드(로컬 우선 유지)
- [ ] ASI별 벤치마크와 신뢰도 캘리브레이션

## License

프로젝트 라이선스는 아직 정하지 않았습니다(저장소 소유자 결정 사항). 사용한 오픈소스 의존성의 라이선스는
`docs/OPEN-SOURCE.md`에 정리했습니다.

---
*Built from 0 to 1.*
