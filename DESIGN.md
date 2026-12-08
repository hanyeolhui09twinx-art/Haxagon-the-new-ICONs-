---
name: HAXAGON Control Tower
description: One neutral ground, white surfaces, a single blue accent used only for action and selection. Roomier than it looks: every control is 44px.
colors:
  bg: "#f7f8fa"
  surface: "#ffffff"
  surface-2: "#f3f5f8"
  surface-3: "#eceff3"
  border: "#e3e7ec"
  border-strong: "#d3d9e0"
  text: "#1b1f24"
  muted: "#58626d"
  muted-2: "#646d78"
  accent: "#0f6cbd"
  accent-hover: "#115ea3"
  accent-soft: "#eaf2fb"
  green: "#0e7a46"
  amber: "#7a5200"
  red: "#c02b1d"
typography:
  family: '"Segoe UI Variable Text", "Segoe UI", "Pretendard Variable", Pretendard, -apple-system, BlinkMacSystemFont, Roboto, "Malgun Gothic", "Apple SD Gothic Neo", "Noto Sans KR", system-ui, sans-serif'
  mono: '"Cascadia Mono", "SFMono-Regular", ui-monospace, "JetBrains Mono", Menlo, Consolas, monospace'
  scale:
    "11": "0.6875rem"
    "12": "0.75rem"
    "13": "0.8125rem"
    "14": "0.875rem"
    "15": "0.9375rem"
    "17": "1.0625rem"
    "20": "1.25rem"
    "26": "1.625rem"
    "32": "2rem"
shape:
  radius: { xs: 4px, sm: 6px, md: 8px, lg: 12px, pill: 999px }
  tap: 44px
motion:
  ease-out: "cubic-bezier(0.23, 1, 0.32, 1)"
  ease-in-out: "cubic-bezier(0.77, 0, 0.175, 1)"
  durations: { 1: 120ms, 2: 160ms, 3: 220ms }
---

# DESIGN — HAXAGON Control Tower

이 문서는 화면에 이미 있는 규칙을 글로 남긴 것입니다. 새 화면을 만들 때 여기서
벗어나려면, 먼저 이 문서를 고칩니다. 스타일의 단일 출처는
`backend/static/styles.css` 이고, 이 문서는 그 파일의 토큰과 같은 값을 씁니다.

참고한 규칙: **Emil Kowalski** 의 UI·모션 원칙(짧은 `ease-out`, 300ms 이하,
`transform`/`opacity` 만 애니메이션, `transform-origin` 은 트리거에,
`tabular-nums` 로 숫자 흔들림 방지, 본문 `max-width` 약 65자, 능동 상태
`scale(0.97)`), **Impeccable** 의 품질 기준(중첩 카드·보라 그라디언트·유리효과
금지, 한 화면에 하나의 주 행동, 대비·포커스·모션 감수).

## 1. 무엇을 위한 화면인가

HAXAGON의 화면은 **설득하는 페이지가 아니라 일을 맡기고 확인하는 도구**입니다.
그래서 첫 화면은 검색창 하나입니다. 구글 첫 화면처럼, 물어볼 것이 하나뿐인
화면에는 하나만 둡니다.

| 화면 | 하는 일 | 실패로 보이는 것 |
|---|---|---|
| `/` Control Tower | 일을 맡기고, 승인 대기만 확인 | 무엇을 눌러야 할지 모르는 첫 화면 |
| `/content` 스튜디오 | 초안 → 정책 검사 → 승인 → 발행 준비물 | 통과/실패가 흐릿한 검사 결과 |
| `/template` 판매 | 무엇을 얼마에 받는지 한 화면에 | 숨은 비용, 늦게 나오는 조건 |
| `/learning` 규칙 검토 | 학습 후보를 사람이 승인 | 자동 적용처럼 보이는 화면 |

## 2. 색

중립 바탕 위에 흰 표면, 그 위에 액센트 하나. 액센트는 **행동·선택·현재 상태**
에만 씁니다. 강조하고 싶은 것이 늘면 그건 강조가 아닙니다.

| 역할 | 값 | 대비 (AA 기준 4.5:1) |
|---|---|---|
| 본문 `text` / 흰 바탕 | `#1b1f24` | 16.6:1 |
| 보조 `muted` / 흰 바탕 | `#58626d` | 6.2:1 |
| 약한 보조 `muted-2` / 흰 바탕 | `#646d78` | 5.3:1 |
| 액센트 텍스트 / 흰 바탕 | `#0f6cbd` | 5.4:1 |
| 흰 글자 / 액센트 버튼 | `#ffffff` on `#0f6cbd` | 5.4:1 |
| 성공 / 흰 바탕 | `#0e7a46` | 5.4:1 |
| 경고 / 경고 바탕 | `#7a5200` on `#fdf3dd` | 6.3:1 |
| 실패 / 흰 바탕 | `#c02b1d` | 5.8:1 |

색만으로 상태를 말하지 않습니다. 배지에는 항상 글자가 있고, 검사 결과에는
`✓ / ✕` 와 문장이 함께 있습니다.

## 3. 타입

- 한글 우선 시스템 폰트 스택. **외부 폰트를 불러오지 않습니다**(CDN 금지,
  오프라인 동작).
- 본문 14px / 1.55. 작은 글씨 12–13px은 표·메타데이터에만.
- 제목은 `letter-spacing: -0.01em ~ -0.02em`, `text-wrap: balance`.
- 문단은 `max-width: 65ch`. 한 줄이 길어지면 눈이 다음 줄을 놓칩니다.
- 숫자가 바뀌는 곳(가격, 점수, 개수)은 `font-variant-numeric: tabular-nums`.
  1 → 7 처럼 폭이 변하면 값이 흔들려 보입니다.
- 등폭 글꼴은 해시·경로·JSON 에만. 본문에 쓰면 코드처럼 읽힙니다.

## 4. 형태와 여백

- 모서리 4/6/8/12px. 알약(pill)은 배지·칩에만, 주 버튼에는 쓰지 않습니다.
- 그림자는 떠 있는 층(드로어, 다이얼로그, 토스트)에만. 카드에 그림자를 넣기
  시작하면 화면이 서로를 이깁니다. 카드 구분은 1px 헤어라인.
- 여백은 4의 배수. 섹션 사이 24–32px, 카드 안 16–20px.
- 중첩 카드 금지. 카드 안에 카드가 필요하면 그건 카드가 아니라 목록입니다.

## 5. 터치와 포커스 (7세부터 90세까지)

- **모든 누를 수 있는 것의 높이는 44px 이상**. 데스크톱에서도 같습니다.
  마우스가 정확하다고 손가락이 정확한 것은 아닙니다.
- 예외는 표 안의 인라인 텍스트 링크뿐이고, 그때도 문장 부호 없이 단독으로
  누르게 두지 않습니다.
- 포커스는 `:focus-visible` 에 2px 액센트 링, 오프셋 2px. 포커스를 지우는
  `outline: none` 은 금지입니다. 예외는 하나뿐입니다: 검색 입력창은 자체 링을
  끄고 **컨테이너**(`.ask:focus-within`)가 2px 액센트 링을 그립니다. 컨테이너
  링이 없는 곳에서 입력창의 `outline` 을 끄면 그건 접근성 위반입니다.
- 아이콘만 있는 버튼에는 `aria-label` 을 반드시 붙입니다.
- 스위치·라디오는 라벨 전체가 클릭 영역입니다.

## 6. 모션

- 움직임은 **상태 변화의 답**이어야 합니다. 장식으로 움직이면 두 번째부터
  거슬립니다.
- `transform` 과 `opacity` 만 애니메이션합니다(layout/paint 유발 금지).
  `width`, `height`, `top`, `left`, `box-shadow` 는 애니메이션하지 않습니다.
- 시간: 120ms(색) · 160ms(작은 이동) · 220ms(층 이동) · 260ms(드로어).
  300ms를 넘기면 느리게 느껴집니다. 등장은 `ease-out`, 퇴장은 더 짧게.
- 누르는 순간 `scale(0.985)` — 손가락에 답이 돌아오는 느낌.
- `transform-origin` 은 트리거에 둡니다(모달만 가운데).
- `prefers-reduced-motion: reduce` 에서는 전역으로 0.01ms, 스크롤은 `auto`.
  이 규칙은 취향이 아니라 접근성입니다.

## 7. 컴포넌트 규칙

**검색창(첫 화면)** — 입력 1개, 마이크 1개, 시작 1개. 44px 높이, `focus-within`
에서 액센트 링. 입력창 라벨은 화면에 보이지 않아도 `sr-only` 로 존재해야
합니다.

**버튼 위계** — 한 화면에 주 버튼은 하나(`btn-primary`). 나머지는 보조(테두리)
또는 고스트(투명). 되돌릴 수 없는 행동은 `btn-danger` 이고, 주 버튼과 같은
화면에 나란히 두지 않습니다.

**판매 페이지(`/template`)** — 위에서 아래로: 가치 한 줄 → 받는 것 → 가격과
총액 → CTA → 미리보기 → 아닌 것 → 데이터. 가격은 **VAT 포함 총액**으로 한 번만
말하고, 항목·부가세·총액을 표로 나눠 숨은 비용이 0원임을 보입니다. CTA 위에
조건을 숨기지 않습니다.

**검사 결과** — 통과/실패를 색만으로 말하지 않습니다. 항목마다 why 가 되는
`detail` 문장을 함께 보여 줍니다. 실패는 숨기지 않고 목록으로 남깁니다.

## 8. 하지 않는 것

- 외부 CDN, 웹폰트, 아이콘 폰트, 분석 스크립트. 이 패키지는 네트워크 없이
  열려야 합니다.
- 다크 모드 자동 반전으로 색 대비를 깨는 것. (다크 테마는 토큰을 따로
  정의할 때만 추가합니다.)
- 보라 그라디언트, 유리 효과, 발광, 의미 없는 일러스트.
- 스크롤에 붙는 장식 모션, 자동 캐러셀.
- 확인 대화상자 없이 되돌릴 수 없는 일을 실행하는 버튼.

## 9. 검증

`scripts/check_ui.py` 가 다음을 확인합니다.

1. 모든 스크립트가 문법적으로 유효한가(QuickJS),
2. 스크립트가 참조하는 DOM id 가 그 페이지에 실제로 있는가,
3. 페이지·CSS 가 외부 URL 을 불러오지 않는가,
4. `styles.css` 에 44px 터치 토큰과 `prefers-reduced-motion` 규칙이 있는가.

브라우저 렌더링 검사는 환경에 헤드리스 브라우저가 있을 때만 수행하고, 없으면
"렌더링은 검사하지 못했다"고 보고합니다. 검사한 척하지 않습니다.
