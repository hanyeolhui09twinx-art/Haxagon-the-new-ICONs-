# Open-source foundations and licenses

HAXAGON v1 deliberately keeps its dependency surface small and permissive.
No copyleft, no source-available, no "open core" SDK, no CDN at runtime.

## Runtime dependencies

| Package | Version range | License | What it does here |
|---|---|---|---|
| [FastAPI](https://github.com/fastapi/fastapi) | >=0.115,<1.0 | MIT | HTTP API and routing |
| [Starlette](https://github.com/encode/starlette) | (via FastAPI) | BSD-3-Clause | ASGI toolkit, static files |
| [Pydantic](https://github.com/pydantic/pydantic) | >=2.7,<3.0 | MIT | Strict schemas and validation |
| [SQLAlchemy](https://github.com/sqlalchemy/sqlalchemy) | >=2.0,<3.0 | MIT | ORM and SQLite persistence |
| [Uvicorn](https://github.com/encode/uvicorn) | >=0.30,<1.0 | BSD-3-Clause | ASGI server |
| [httpx](https://github.com/encode/httpx) | >=0.27,<1.0 | BSD-3-Clause | Outbound HTTPS for the optional LLM hook |

## Development dependencies

| Package | License | Purpose |
|---|---|---|
| [pytest](https://github.com/pytest-dev/pytest) | MIT | Test runner |
| [httpx](https://github.com/encode/httpx) | BSD-3-Clause | TestClient transport |
| [bandit](https://github.com/PyCQA/bandit) | Apache-2.0 | Security scan (CI + local) |

## Runtime assets

The Control Tower UI uses **no external assets**: no Google Fonts, no Tailwind
CDN, no analytics, no icon packs. `backend/static/` contains the HTML, CSS, SVG
and JS that ship with the package, which is what allows the downloaded build to
run with the network unplugged.

## Built in-house (not derived from another project)

* Personal AI Agent orchestrator and its persisted stage machine
* Specialized ASI registry and per-stage ownership/audit trail
* Evidence → Scenario → Recommendation strict validator
* Task resumability and staleness rules
* Deterministic offline analysis engine and knowledge pack
* Sovereignty/data-contribution preference model
* Control Tower UI
* Security layer: bearer-token auth, per-client rate limiting, outbound
  redaction, and the authorization gate with its hash-chained audit log
  (the gate's design follows the user's own public Custos AI project; the code
  here is an independent in-process implementation)

## Trademarks and attribution

Product names referenced in generated text (FastAPI, Django, JWT, SQLite,
PostgreSQL, etc.) belong to their respective owners and are used descriptively.
