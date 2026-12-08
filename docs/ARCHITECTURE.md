# HAXAGON v1 — architecture notes

## The thesis

> **Personal AI Agent + Composition of Specialized ASIs = AGI**

Not a single general model asked to do everything, but a personal agent that
composes narrow, verifiable intelligences and refuses to let one of them
overrule another's check.

| Module | Owns | Cannot do |
|---|---|---|
| Coding ASI | plan, code/design generation | mark its own output as verified |
| Verification ASI | evidence collection, contract checks, final gate | write the artifact it verifies |
| Learning ASI | extract rule candidates from decided tasks, verification results and execution events | activate its own candidates, or change a task without a human approval |
| Industry & Market Intelligence ASI | industry/economic scenarios | decide whether to ship |
| Future Impact ASI | 1/3/5-year impact scoring | invent evidence |
| Approval & Governance ASI | human decision, audit record | approve on the user's behalf |

The orchestrator (`backend/services/orchestrator.py`) owns only order and
state. Every stage transition is written to SQLite before the next stage starts.

## Task-Driven state machine

```
intake
  └─ evidence        (Verification ASI)   → evidence rows
      └─ plan        (Coding ASI)         → plan_steps
          └─ proposal (Coding ASI)        → proposals (versioned)
              └─ verification (Verification ASI) → verifications(stage=proposal)
                  └─ scenario_analysis (Industry ASI) → scenario_analyses + scenarios + recommendations
                      └─ future_impact (Future Impact ASI) → future_impacts
                          └─ final_verification (Verification ASI) → verifications(stage=final)
                              └─ learning (Learning ASI) → learning_rules(status=pending only)
                                  └─ approval (Governance ASI) → human decision
                                      └─ done | rejected | revision → proposal
```

### Resume rules

* A stage is **satisfied** only by persisted rows, never by in-memory flags.
* `needs_proposal` is the single mutable intent flag: set by a revision
  request, cleared when a new proposal version is stored.
* Derived records are **stale** when their timestamp is older than their input
  (an analysis older than the latest proposal is regenerated; an impact older
  than the latest analysis is regenerated).
* Re-running a task after a crash reuses everything already stored and logs
  "이미 저장된 결과를 재사용했습니다".

## Strict chain contract

`backend/schemas/scenario_analysis.py` rejects, among others:

1. a scenario with no `evidence_ids`;
2. a scenario citing an evidence id that was not provided;
3. a recommendation citing an unknown scenario;
4. a recommendation citing evidence that none of its scenarios cite
   (no evidence smuggling);
5. `adopt` supported only by negative scenarios, or `avoid` supported only by
   positive ones;
6. probabilities summing above 1.0;
7. a scenario that no recommendation references (orphan);
8. recommendation confidence far above the probability of its scenarios;
9. duplicate ids and unknown extra fields.

The validator runs twice: before the payload is stored, and again in the
final verification stage by reading the rows back from SQLite.

## Offline engine

`backend/services/future_impact_service.py` is a deterministic engine:

* `collect_evidence` mixes **real** inputs (task spec, constraints, success
  criteria, runtime environment) with a curated **heuristic** knowledge pack.
  Heuristic rows are flagged `is_simulated=True` and shown as "휴리스틱" in the
  UI. It never invents external statistics or fake citations.
* `build_plan` / `generate_proposal` select archetypes from keywords
  (auth, api, database, frontend, automation, security, ai, performance,
  migration) and emit real code skeletons for that archetype.
* `verify_proposal` scores evidence coverage, artifact presence, risk
  documentation, etc.
* `build_analysis_request` emits a payload that the strict schema accepts.
* `build_future_impact` scores economic/technical/social/regulatory impact on
  three horizons.

Determinism matters for auditability: the same task id and content produce the
same analysis, so a decision can be reproduced later.

## Optional LLM

`HAXAGON_LLM_PROVIDER` enables narrative enrichment only. Two shapes are
supported:

* `github_models` — the GitHub Models preset. Base URL
  `https://models.github.ai/inference`, default model `openai/gpt-4o-mini`, and
  the token is read from `HAXAGON_LLM_API_KEY`, `GITHUB_MODELS_TOKEN` or
  `GITHUB_TOKEN` (first one set wins).
* any other value — an OpenAI-compatible chat-completions endpoint (local
  model, BYOK, …). `HAXAGON_LLM_BASE_URL` and `HAXAGON_LLM_MODEL` default to the
  OpenAI ones.

Regardless of provider:

* The prompt is **redacted before the payload is built** (secrets, tokens and
  Korean PII → `[REDACTED:…]`); a caller cannot leak a credential by forgetting
  to clean its input.
* The base URL must be `http`/`https` with a host. Anything else is refused
  without a request being attempted.
* `max_tokens` comes from `HAXAGON_LLM_MAX_TOKENS` (default 512).
* The provider cannot add evidence ids, cannot bypass validation, and any
  failure (missing token, timeout, HTTP error, non-JSON body, no `choices`)
  falls back silently to deterministic text. `/api/meta` reports `llm.ready`
  and the reason when it is not.
* The response records `engine` so a reader knows whether a human-readable
  paragraph came from the local engine or a model.

## Security layer

Three modules, all optional, all enforced in one middleware so a route added
later cannot slip past:

* `backend/security/auth.py` — bearer token check with `hmac.compare_digest`.
  Off when no token is configured; fail-closed when `HAXAGON_REQUIRE_AUTH` (or
  `HAXAGON_ENV=production`) demands one and none exists. `/api/health` and the
  static surface stay public.
* `backend/security/rate_limit.py` — per-client sliding window
  (`HAXAGON_RATE_LIMIT_PER_MIN`, default 120, `0` disables) with `429`,
  `Retry-After` and `X-RateLimit-*`.
* `backend/security/redaction.py` — the 14 outbound patterns plus a logging
  filter on the `haxagon` logger tree.

`backend/security/custos_gate.py` adds an authorization layer between an agent
and an action: deny-by-default policy, hard-deny rules, a human-approval queue
bound to the request digest, raw-credential rejection, and an append-only audit
chain where each row hashes the previous one. `GET /api/audit-logs` returns the
entries plus a full chain verification; task decisions, rule decisions and
sovereignty changes are recorded on the same chain.

The honest boundary: this is a single-operator token, not an identity system;
the audit chain detects tampering rather than preventing it; and the gate
authorizes but does not execute tools. `docs/SECURITY.md` lists all of it.

## Sovereignty

* Storage: one SQLite file the user owns (`data/haxagon.db`).
* No account, no license server, no telemetry endpoint.
* `GET/PUT /api/sovereignty` stores the opt-in data-contribution preference in
  the same local database. v1 **does not transmit** anything; `transport` is
  `"none"`. This is deliberate: a contribution pipeline is a separate,
  reviewable feature, not a hidden default.
* Core loop has no per-token pricing; an optional LLM key is the user's own
  (BYOK) and only used if configured.

## API surface

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | Control Tower UI |
| GET | `/api/health` | liveness + engine mode |
| GET | `/api/stats` | dashboard counters, reliability |
| GET | `/api/asi-modules` | ASI composition and thesis |
| GET | `/api/meta` | version, stages, sovereignty snapshot |
| GET/PUT | `/api/sovereignty` | local-first / contribution preference |
| POST | `/api/tasks` | create (optionally run) |
| GET | `/api/tasks` | list / filter |
| GET | `/api/tasks/{id}` | full pipeline detail |
| POST | `/api/tasks/{id}/run` | run or resume |
| POST | `/api/tasks/{id}/decision` | approve / reject / revision |
| DELETE | `/api/tasks/{id}` | delete a task and its records |
| POST | `/api/scenario-analysis/validate` | dry-run the strict contract |
| POST | `/api/scenario-analysis` | validate + store |
| GET | `/api/scenario-analysis/{id}` | stored analysis |
| GET | `/api/scenario-analysis/task/{id}` | latest for a task |
| GET | `/learning` | Learning ASI review screen (rule gate + memory search) |
| GET | `/api/learning/rules` | rule candidates / active / retired |
| GET | `/api/learning/rules/{id}` | one rule with its full contract |
| POST | `/api/learning/extract` | extract candidates (never activates) |
| POST | `/api/learning/rules/{id}/decision` | approve (→active) or retire/reject |
| GET | `/api/learning/summary` | counts, gate limits, last extraction |
| GET | `/content` | Content Studio: draft → policy check → approval → package → funnel |
| POST | `/api/content/generate` | generate a draft and run the 14-item policy checker |
| GET | `/api/content/artifacts` · `/{id}` | stored artifacts with their verdict and digest |
| POST | `/api/content/artifacts/{id}/publish` | 202 approval pending · 200 package · 422 policy/tamper · 403 gate |
| POST | `/api/content/funnel` | append one funnel stage event |
| GET | `/api/content/funnel` | zero-filled counts for the five stages (public) |
| GET | `/api/content/template` | template price label and CTA settings (public) |
| GET | `/api/memory/search` | full-text search over the raw event log |
| GET | `/api/memory/events` | raw events (optionally for one task) |
| GET | `/api/memory/aggregate` | counts grouped by event_type/stage/domain/day/… |
| GET | `/api/memory/stats` | event count, index backend, tokenizer, first/latest |
| POST | `/api/agent/actions` | gate one agent action → ALLOW / HUMAN_APPROVAL / BLOCK |
| GET | `/api/agent/approvals` | approvals waiting for a person (expired excluded) |
| POST | `/api/agent/approvals/{id}/review` | approve or reject, recorded on the chain |
| GET | `/api/audit-logs` | newest-first audit entries + chain verification |
| GET | `/api/audit-logs/verify` | chain integrity only |

## Data model

`tasks`, `evidence`, `plan_steps`, `proposals`, `verifications`,
`scenario_analyses`, `scenarios`, `recommendations`, `future_impacts`,
`learning_rules`, `memory_events`, `app_settings`. All child tables cascade on
task deletion; SQLite foreign keys and WAL are enabled per connection.

### Append-only task memory (`memory_events`) + FTS5

Summaries are for reading; the record is for querying. Every step writes one
immutable event before its summary exists — task intake (full description,
constraints, success criteria), each stage completion or failure, the evidence
set with every citation title, the proposal, each verification with its failing
checks and reasons, and every human decision with its note.

* Append-only is enforced twice: ORM `before_update`/`before_delete` hooks raise,
  and SQLite triggers (`memory_events_no_update`, `memory_events_no_delete`)
  abort a stray UPDATE/DELETE that bypasses the ORM.
* `memory_events.task_id` is deliberately **not** a foreign key: the log outlives
  the task it describes, so deleting a task never erases the audit trail.
* `memory_events_fts` is an FTS5 table over the same rows. The tokenizer is
  probed at startup and the best available one is used: `trigram` (Korean
  substring search), then `unicode61` (prefix search), then a `LIKE` scan. The
  API reports which one answered (`backend`) instead of pretending.
* Multi-word queries are AND: terms of 3+ characters go through FTS5 and shorter
  terms (권한, 비용) are applied as LIKE filters on the same rows, so a Korean
  two-character word narrows a search instead of emptying it.
* The index is created/repaired idempotently on startup (`ensure_schema`) and
  backfills any event row that is missing from it.

### Learned rules (`learning_rules`)

One row per stable content key (`constraint:backend:…`), with the
Evidence → Scenario → Recommendation contract stored as JSON and the honesty
fields beside it: `basis=measured` (counts came from recorded rows),
`projection=heuristic` (the expected effect is an estimate), `support_count`,
`confidence` (Wilson lower bound at ~90%, not a hand-picked number) and
`confidence_method`.

State machine: `pending` → `active` (human approve) → `retired` (human retire).
Extraction can only create or refresh `pending` rows; it never changes `status`,
`decided_by`, `decided_at` or `decision_note`, and it never resurrects a retired
rule. Only `active` rules are read by the evidence stage, where they are added as
`is_simulated=false` evidence and flow on into the proposal and the
scenario → recommendation citation chain.

## Citation & provenance (Perplexity-grade)

Nothing in an analysis is allowed to be an unattributed claim.

* `Evidence.citation_index` is assigned 1..N when evidence is collected for a
  task, so `[3]` always means the same row inside that task.
* `Evidence.source_reference` is a machine-checkable pointer:
  * `repo:backend/services/future_impact_service.py#PACKS[auth][0]` — the exact
    curated item in this repository;
  * `task:tsk_…#constraints` — a field of the task itself;
  * `runtime:python-3.12.16/linux` — the environment that produced the row;
  * `sqlite://data/haxagon.db#tasks?domain=…` — the user's own task memory.
* `ScenarioAnalysis.sources` freezes a snapshot of the cited evidence at
  analysis time, so the provenance list survives later edits.
* `ScenarioRecord.citation_indices`, `Recommendation.citation_indices` and
  `FutureImpact.citation_indices` store the exact numbers shown as badges in the
  UI. The strict validator guarantees those ids exist before storage.
* Heuristic rows carry `simulated=true`; the UI renders them differently from
  measured/user-supplied rows.

## Voice and continuity

The voice features are browser-native, not a cloud speech service:

* `SpeechRecognition` (`ko-KR`) fills the task title/description. If the browser
  has no support, the button is hidden and the form works normally.
* `speechSynthesis` reads a briefing built from persisted task state: status,
  stage, verification scores, top recommendation, impact score, citation count.
* No audio is uploaded to HAXAGON; the server never receives audio.
* Continuity is data, not memory in a model: `memory_service` turns prior
  decisions in the same domain into a citable evidence row (`과업 메모리`) on
  later tasks.

## Execution contract (T-007)

A decision is not a permission. The gate separates the two, and this is the
path an effect actually travels:

```
submit(request)                    -> ALLOW | HUMAN_APPROVAL | BLOCK   (a judgement, nothing runs)
review(approval_id, approve=True)  -> approval is a state, bound to request digest
execute_approved(request, id)      -> re-evaluates policy
                                   -> requires evidence for side-effect actions
                                   -> appends ALLOW to the audit chain
                                   -> issues one HMAC-sealed grant (60 s TTL)
consume_grant(token, request)      -> verifies MAC, action, target, args digest,
                                      evidence digest, expiry
                                   -> conditional UPDATE status='issued'
                                   -> one winner, then CONSUMED on the chain
```

* **Evidence before action.** `SIDE_EFFECT_ACTIONS` (`publish_content`,
  `delete_task`, `send_message`, `deploy`, `wire_money`, …) cannot execute
  without at least one `CustosEvidence`. Only the excerpt *digest* is stored,
  so an unpublished draft never lands in a log file. When evidence carries a
  claim, the gate re-runs the claim/excerpt comparison itself rather than
  trusting the policy verdict from earlier.
* **The grant is the only key.** It is bound to the action, resource, argument
  digest, evidence digest and an expiry; the MAC key lives in process memory, so
  editing a row to widen a grant breaks the signature. Spending is
  `UPDATE … WHERE status='issued'`, so two callers cannot both spend it.
* **Citations are compared, not counted.** `citations_grounded` checks every
  `[출처 N]` against that source's excerpt (`backend/security/grounding.py`):
  numbers after Korean normalisation (`3만 원` = `30,000원`, `1시간` = `60분`),
  verbatim quotations, and vocabulary overlap for prose. A source with no
  excerpt cannot back a citation.
* **Clarify before build.** `backend/services/preflight.py` returns structured
  questions for an underspecified request; nothing is stored and nothing runs
  (`202`). The command surface (`backend/services/command_bus.py`) exposes the
  same actions to the UI, JSON API and CLI, with schemas generated from the
  models the routes validate against.

## Enterprise deployment

`Dockerfile`, `docker-compose.yml` and `.env.example` are the whole deployment.
`docs/ENTERPRISE.md` covers audit export, OpenAPI integration, security posture,
backup/restore and the v1 support boundary.

## Known limits (v1)

* The offline engine is a decision-support prototype, not a live vulnerability
  scanner and not a financial model.
* Authentication is a single optional bearer token (`HAXAGON_AUTH_TOKEN`). With
  no token the Control Tower is the local tool it always was: localhost or a
  trusted reverse proxy only. There are no accounts, roles or SSO, and the
  audit chain detects tampering rather than preventing it.
* Single-process SQLite. Fine for a personal agent and small teams; use a
  server database before multi-writer scale.
* Scenario probabilities are heuristic weights, not calibrated forecasts.
* Learned rules are pattern statistics over this user's own decisions, not
  knowledge about the world: three approvals of one constraint is evidence of
  a preference, not proof that the constraint is correct.
* The event log is append-only and is never deleted automatically. That is the
  point (an audit trail you cannot quietly rewrite), but it grows with use:
  back up `data/haxagon.db` and archive it deliberately rather than pruning
  rows from the middle.
* FTS5 quality depends on the SQLite build. Without the trigram tokenizer,
  Korean substring search degrades to `unicode61` prefix search and then to a
  `LIKE` scan; `/api/memory/stats` reports which one is live.
