# Enterprise adoption guide

HAXAGON is designed to be adopted by a team without a procurement cycle:
one container, one volume, one API. This page is the checklist an IT/security
reviewer will ask for.

## 1. Deployment

| Mode | Command | Notes |
|---|---|---|
| On-prem VM | `docker compose up -d --build` | `/data` volume holds SQLite |
| Private cloud | same, behind your load balancer | no outbound egress required |
| Air-gapped | build image offline, copy with `docker save/load` | engine is fully local |
| Dev / pilot | `bash run_offline.sh` | venv + SQLite, no Docker needed |

Set `HAXAGON_DB_PATH` (default `/data/haxagon.db` in the image) to a persistent
volume. One writer process per database file.

## 2. Configuration

Copy `.env.example` to `.env`. The only values a company normally sets:

```ini
HAXAGON_DB_PATH=/data/haxagon.db
HAXAGON_LLM_PROVIDER=none          # stays offline; set only if using your own model gateway
HAXAGON_CORS_ORIGINS=https://haxagon.internal.example.com
```

For a model gateway, use `HAXAGON_LLM_PROVIDER=openai-compatible` with your
internal base URL and a short-lived key injected by your secret manager. The
LLM is only allowed to enrich narrative text; it cannot add evidence or bypass
verification.

## 3. Audit trail

Every task carries an immutable-ish record of the decision path:

| Table | What it proves |
|---|---|
| `tasks.stage_log` | stage, owning ASI, timestamp, duration, outcome, failure reason |
| `evidence` | citation index, source type, source reference, excerpt, observed time, confidence |
| `verifications` | per-check pass/fail, score, gate verdict |
| `scenario_analyses` / `scenarios` / `recommendations` | what alternatives were considered, probabilities, citations |
| `future_impacts` | 1/3/5-year scores and narrative |
| `tasks.approved_by` / `approval_note` / `decided_at` | who approved, why, when |

Export a task (including citations and decisions) for audit review:

```bash
curl -s http://haxagon:8000/api/tasks/tsk_xxx/export -o task.json
```

The JSON is self-describing (`"schema": "haxagon.task.v1"`) and does not need
HAXAGON to be interpreted.

## 4. Integration

Interactive contract: `http://haxagon:8000/docs` (Swagger UI) and
`/openapi.json` for code generation.

Minimal CI / ticket integration:

```bash
# create and run
curl -s -X POST http://haxagon:8000/api/tasks \
  -H 'Content-Type: application/json' \
  -d '{"title":"결제 모듈 재시도 정책","domain":"backend","task_type":"architecture",
       "constraints":["외부 결제사 SLA 준수"],"auto_run":true}'

# approve from a review workflow
curl -s -X POST http://haxagon:8000/api/tasks/$TASK_ID/decision \
  -H 'Content-Type: application/json' \
  -d '{"decision":"approve","note":"보안 검토 완료","approver":"kim@example.com"}'
```

Polling: `GET /api/tasks?status=awaiting_approval`. Webhooks are not included in
v1; poll from your scheduler or call the API from the approval UI you already use.

## 5. Security posture

* **No authentication in v1.** Put HAXAGON behind your reverse proxy with SSO
  (OIDC/SAML via forward-auth) or keep it on a private network. Do not expose
  port 8000 to the internet directly.
* **No telemetry.** The app does not phone home. The opt-in data-contribution
  switch only records a preference locally; `transport` is `"none"`.
* **Secrets**: the only secret is an optional LLM key. Inject it as an
  environment variable from your secret store; it is never written to SQLite.
* **Data at rest**: protect the volume with disk encryption and file
  permissions. The container runs as a non-root user (uid 1001).
* **Prompt/content safety**: all web/API input is validated by Pydantic;
  generated code is stored as data, never executed by HAXAGON.
* **Supply chain**: runtime dependencies are five permissive packages
  (FastAPI, Starlette, Pydantic, SQLAlchemy, Uvicorn). See `docs/OPEN-SOURCE.md`.

## 6. Backup, retention, migration

```bash
# SQLite is a single file; WAL is enabled.
sqlite3 /data/haxagon.db ".backup '/backup/haxagon-$(date +%F).db'"
```

* Retention is a policy, not a license limit: delete tasks via
  `DELETE /api/tasks/{id}` or archive exports.
* Migration: copy the `.db` file to a new host (same major version). No account
  or license re-activation is involved.
* Scaling: SQLite supports one writer; for multi-writer teams, point
  `HAXAGON_DATABASE_URL` at PostgreSQL after adding the driver, and keep the
  container as-is. (v1 is tested on SQLite.)

## 7. Upgrade path

1. Back up the volume.
2. `docker compose pull` / rebuild.
3. The app creates missing tables on startup (`create_all`); schema changes for
   v1 are additive.
4. Run `pytest -q` against the new image in staging.

## 8. Support boundary (v1)

HAXAGON v1 is a decision-support prototype. The offline engine is a curated
heuristic, not a vulnerability scanner or a financial model. Companies should
treat outputs as proposals requiring the approval step that the product already
enforces. See `README.md` → 현재 한계.
