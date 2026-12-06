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

`HAXAGON_LLM_PROVIDER=openai-compatible` enables narrative enrichment only.
The provider cannot add evidence ids, cannot bypass validation, and any failure
falls back silently to deterministic text. The response records `engine` so a
reader knows whether a human-readable paragraph came from the local engine or
a model.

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

## Data model

`tasks`, `evidence`, `plan_steps`, `proposals`, `verifications`,
`scenario_analyses`, `scenarios`, `recommendations`, `future_impacts`,
`app_settings`. All child tables cascade on task deletion; SQLite foreign keys
and WAL are enabled per connection.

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

## Enterprise deployment

`Dockerfile`, `docker-compose.yml` and `.env.example` are the whole deployment.
`docs/ENTERPRISE.md` covers audit export, OpenAPI integration, security posture,
backup/restore and the v1 support boundary.

## Known limits (v1)

* The offline engine is a decision-support prototype, not a live vulnerability
  scanner and not a financial model.
* No authentication layer: the Control Tower is designed to run on localhost or
  behind your own reverse proxy. Do not expose it to the public internet without
  adding auth.
* Single-process SQLite. Fine for a personal agent and small teams; use a
  server database before multi-writer scale.
* Scenario probabilities are heuristic weights, not calibrated forecasts.
