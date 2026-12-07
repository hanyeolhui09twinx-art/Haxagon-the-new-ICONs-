# 보안 모델 (v1)

이 문서는 HAXAGON이 지금 실제로 무엇을 막고, 무엇을 막지 못하는지 적습니다.
과장하지 않는 것이 이 문서의 목적입니다. 같은 내용이
[`FOUNDING_CHARTER.md`](FOUNDING_CHARTER.md)의 "아직 약속인 것"과
[`README.md`](../README.md)의 "현재 한계"에도 있습니다.

토큰을 아무것도 설정하지 않으면 HAXAGON은 **예전과 똑같이 인증 없는 로컬 도구**입니다.
아래 통제는 전부 선택적으로 켜는 것이며, 켜는 방법은 환경변수 하나입니다.

---

## 1. API 토큰 인증

| 항목 | 동작 |
|---|---|
| 켜는 법 | `HAXAGON_AUTH_TOKEN=<임의의 긴 문자열>` (별칭 `HAXAGON_API_TOKEN`) |
| 보호 범위 | `/api/*` 전체 — 단 `/api/health`는 공개 |
| 공개 경로 | `/`, `/learning`, `/content`, `/static/*`, `/robots.txt`, `/sitemap.xml`, `/favicon.svg`, `/manifest.webmanifest`, `/openapi.json`, `/docs`, `/redoc`, Google 소유확인 파일 |
| 공개 API (읽기 전용) | `GET /api/content/funnel`(5단계 카운터), `GET /api/content/template`(가격·CTA 설정). 그 밖의 `/api/content/*`(생성·목록·상세·발행·이벤트 기록)는 토큰 필요 |
| 헤더 | `Authorization: Bearer <token>` |
| 비교 | `hmac.compare_digest` (상수 시간). 다른 스킴·빈 토큰·공백 포함 토큰은 거부 |
| 실패 응답 | `401` + `WWW-Authenticate: Bearer realm="haxagon"` |
| fail-closed | `HAXAGON_REQUIRE_AUTH=true`(또는 `HAXAGON_ENV=production`)인데 토큰이 없으면 **모든 보호 경로가 401**. 토큰 없는 배포가 조용히 열리지 않습니다 |

강제 지점은 두 곳입니다. `backend/security/middleware.py`가 모든 요청을 검사하고
(나중에 추가되는 라우트까지 자동으로 덮습니다), 변경 API와 감사 API는
`Depends(require_api_auth)`로도 선언해 OpenAPI에 스킴이 문서화됩니다.

### 웹 UI
`backend/static/session-token.js`가 토큰을 `sessionStorage`(기본) 또는
`localStorage`("이 기기에 기억")에만 보관하고, 모든 `fetch`에 헤더를 붙입니다.
401을 만나면 토큰을 **한 번만** 묻고 같은 요청을 한 번 재시도합니다.
상세·설정 화면의 "접근 보안" 패널에서 저장·삭제할 수 있습니다.

### 하지 않는 것
- 사용자 계정, 역할, 권한 분리, SSO, 세션 만료·회전은 없습니다.
- 토큰은 단일 값입니다. 여러 사람이 각자의 토큰을 쓰는 구조가 아닙니다.
- 토큰을 잊으면 복구 절차가 없습니다. 서버 환경변수를 바꾸면 즉시 새 값이 됩니다.

---

## 2. 요청 한도

`HAXAGON_RATE_LIMIT_PER_MIN`(기본 120, `0`이면 비활성)으로 클라이언트당 분당
요청 수를 제한합니다. 프로세스 메모리의 슬라이딩 윈도우이며 Redis 같은 외부
저장소를 쓰지 않습니다.

- 초과 시 `429` + `Retry-After` + `X-RateLimit-*` 헤더
- `/api/health`는 플랫폼 헬스체크이므로 예외
- 한도는 프로세스 단위입니다. 워커를 여러 개 띄우면 워커마다 따로 셉니다.

---

## 3. 밖으로 나가는 값의 마스킹 (redaction)

`backend/security/redaction.py`가 LLM 프롬프트와 로그에 대해 14종 패턴을
`[REDACTED:라벨]`로 바꿉니다.

| # | 패턴 | 라벨 |
|---|---|---|
| 1 | PEM 개인키 블록 | `PRIVATE_KEY` |
| 2 | 자격증명이 들어간 DB URL | `DB_URL` |
| 3 | `Authorization: Bearer …` | `BEARER_TOKEN` |
| 4 | JWT | `JWT` |
| 5 | `password=…`, `"api_key": "…"` | `ASSIGNED_SECRET` |
| 6 | AWS 액세스 키 / 시크릿 | `AWS_KEY` |
| 7 | GitHub 토큰(`ghp_`, `github_pat_` …) | `GITHUB_TOKEN` |
| 8 | Google API 키(`AIza…`) | `GOOGLE_API_KEY` |
| 9 | Slack 토큰(`xox…`) | `SLACK_TOKEN` |
| 10 | Stripe 시크릿/웹훅 키 | `STRIPE_KEY` |
| 11 | `sk-…` 모델 키 | `OPENAI_KEY` |
| 12 | 주민등록번호 | `KR_RRN` |
| 13 | 한국 전화번호 | `KR_PHONE` |
| 14 | 이메일 | `EMAIL` |

- 값의 접두사조차 남기지 않습니다(접두사는 추측을 확인해 주는 단서입니다).
- 로그에는 라벨과 개수만 남고 값은 남지 않습니다.
- `haxagon` 로거 전체에 필터가 걸려 있어, 경고 한 줄에 토큰이 인용되어도 로그
  파일로 나가지 않습니다.

한계: 정규식 기반입니다. 새로운 형식의 키, 이미지·PDF 안의 텍스트, 압축된
바이너리는 잡지 못합니다. "탐지되면 지운다"는 보장이지 "절대 나가지 않는다"는
보장이 아닙니다.

---

## 4. 인가 게이트 (Custos 계열 설계)

`backend/security/custos_gate.py`는 공개 프로젝트
[custos-ai](https://github.com/hanyeolhui09twinx-art/custos-ai)의 설계를 이
저장소 안에서 자립적으로 구현한 것입니다(외부 패키지 의존 없음).

- **거부 우선**: 정책에 없는 에이전트·행동·리소스는 `BLOCK`
- **하드 디나이**: `disable_gate`, `modify_gate_policy`, `delete_audit_log`,
  `rewrite_audit_log`는 모든 에이전트에 대해 차단
- **사람 승인**: `HUMAN_APPROVAL`은 상태입니다. 대기열 행 + 만료 시각 + 요청
  digest가 생기고, digest가 다르면 다른 요청에 재사용할 수 없습니다. 만료된
  승인은 승인할 수 없고, 이미 처리된 승인은 409입니다.
- **원문 자격증명 거부**: 파라미터 키가 `password`, `api_key`, `token` 등이면
  `422`. `password_ref`처럼 관리 참조를 쓰라는 메시지를 돌려줍니다. 거부 시도
  자체도 `BLOCK`으로 감사 로그에 남습니다.
- **실행하지 않음**: 이 게이트는 도구 자격 증명을 갖지 않습니다. `ALLOW`는
  "실행해도 된다"는 결정이며, 응답의 `execution.status`가 `simulated`라고
  정직하게 표시합니다.
- **콘텐츠 발행에는 사람 승인이 필수**: `publish_content`는 `personal-agent`
  정책에서 `human_approval_actions`에 속합니다. 게이트 파라미터는
  `content_id` · `content_digest`(sha256) · 제목 · 채널 이름뿐이며(본문은
  전달하지 않아 16KiB 상한을 넘지 않습니다), 승인은 그 digest에 묶입니다.
  발행 시점에 행을 다시 읽어 digest를 재계산하고 정책을 재검사하므로, 승인
  뒤에 산출물을 고치면 `422`로 거부됩니다. 승인 전에는 상태가
  `awaiting_approval`에 머물고 발행 준비물이 만들어지지 않습니다.

---

## 5. 해시체인 감사 로그

`audit_events` 테이블은 append-only이며 각 행이
`sha256(prev_hash + canonical_json(entry))`로 이전 행에 묶입니다.

- ORM 수준에서 `before_update`/`before_delete`가 예외를 던져 수정·삭제가
  불가능합니다.
- `GET /api/audit-logs/verify`가 체인 전체를 다시 계산합니다. 행을 SQL로 직접
  고치거나 지우면 `ok: false`와 어긋난 `seq`를 알려줍니다.
- 과업 승인·거절·수정, 규칙 승인, 과업 삭제, 주권 설정 변경도 같은 체인에
  기록되어 "누가 언제 허용했나"가 한 줄기로 남습니다.

한계: 체인은 **변조 탐지**이지 방지가 아닙니다. DB 파일을 통째로 갈아엎거나,
공격자가 체인 전체를 다시 계산해 쓰면 탐지되지 않습니다. 외부에 앵커링(정기적
해시 공개·서명)하는 기능은 아직 없습니다.

---

## 6. 남아 있는 위험 (정직하게)

1. **단일 토큰** — 유출되면 전부 열립니다. 회전·감사·범위 제한이 없습니다.
2. **TLS 미포함** — HTTPS는 리버스 프록시가 담당합니다. 평문 HTTP로 노출하면
   토큰이 그대로 지나갑니다.
3. **인메모리 한도** — 재시작하면 초기화되고, 다중 워커에서는 합산되지 않습니다.
4. **CSRF** — 쿠키 세션을 쓰지 않고 `Authorization` 헤더만 받으므로 브라우저
   자동 전송 경로가 없습니다. 대신 CORS는 `HAXAGON_CORS_ORIGINS`로 직접
   지정해야 합니다(기본값은 비어 있음).
5. **SQLite 단일 프로세스** — 동시 작성자가 많으면 감사 시퀀스에 경합이
   생깁니다. 서버형 DB로 옮길 때는 체인 쓰기를 직렬화해야 합니다.
6. **구성 정보 노출** — `/openapi.json`은 공개입니다. 스키마만 노출되며 데이터는
   없습니다.

---

## 7. 검증과 CI

- `pytest -v` 357개가 인증·한도·리댁션·게이트·감사 체인·GitHub Models 폴백과 콘텐츠 정책 검사·발행 승인 경계를 검증합니다.
- `bandit -r backend` 결과는 0 High / 0 Medium / 0 Low입니다(`requirements-dev.txt`에 고정).
- `scripts/ci.yml`을 `.github/workflows/ci.yml`로 복사하면 push/PR마다 두 게이트가 자동으로 돌아갑니다.

## 8. 신고

보안 문제는 공개 이슈 대신 저장소 소유자에게 비공개로 알려 주세요.
재현 절차와 영향 범위를 함께 적어 주시면 고맙습니다.
