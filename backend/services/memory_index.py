"""FTS5 index over the append-only task memory log.

Why an index instead of more summary columns: a task summary answers "what
happened to task X", never "where did we already try this and why did it fail".
The event log keeps the raw text, and FTS5 makes that text searchable at query
time — Korean partial words included, which is why the trigram tokenizer is
preferred. When trigram is unavailable the index degrades to ``unicode61`` and
then to a plain ``LIKE`` scan; the active backend is reported by the API instead
of being assumed, so the reader can tell how a result was found.

Nothing here is a service dependency: SQLite's own FTS5 module runs offline.

SQL note: several statements are assembled with f-strings, and every interpolated
fragment is a module constant (the table name, the column list, the parameter
placeholders). User input never reaches the SQL string — it is always a bound
parameter, and the one free-text surface (the FTS MATCH expression) is built by
quoting each term, so FTS5 operators cannot be injected.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Iterable

from sqlalchemy import Engine, event as sa_event, func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ..models import MemoryEvent, Task

FTS_TABLE = "memory_events_fts"
# task_id / event_type / domain are filters, not search targets; title and body
# are the searchable columns. Keep this order in sync with the SQL below.
FTS_COLUMNS = "task_id UNINDEXED, event_type UNINDEXED, domain UNINDEXED, title, body"
BODY_COLUMN_INDEX = 4

INDEX_ERRORS: list[str] = []


# ---------------------------------------------------------------------------
# Capability probe
# ---------------------------------------------------------------------------
def _probe_tokenizer() -> str | None:
    """Pick the best tokenizer this SQLite build actually supports."""
    probes = (
        ("trigram", "CREATE VIRTUAL TABLE probe_fts USING fts5(x, tokenize='trigram')"),
        (
            "unicode61",
            "CREATE VIRTUAL TABLE probe_fts USING fts5(x, tokenize='unicode61 remove_diacritics 2')",
        ),
    )
    try:
        connection = sqlite3.connect(":memory:")
    except sqlite3.Error:  # pragma: no cover - no sqlite at all
        return None
    try:
        for name, ddl in probes:
            try:
                connection.execute("DROP TABLE IF EXISTS probe_fts")
                connection.execute(ddl)
                return name
            except sqlite3.Error:
                continue
        return None
    finally:
        connection.close()


TOKENIZER: str | None = _probe_tokenizer()


def backend_label() -> str:
    return f"fts5:{TOKENIZER}" if TOKENIZER else "like"


def fts_enabled() -> bool:
    return TOKENIZER is not None


def _ddl() -> str:
    return f"CREATE VIRTUAL TABLE IF NOT EXISTS {FTS_TABLE} USING fts5({FTS_COLUMNS}, tokenize='{TOKENIZER}')"


GUARD_STATEMENTS = (
    "CREATE TRIGGER IF NOT EXISTS memory_events_no_update BEFORE UPDATE ON memory_events "
    "BEGIN SELECT RAISE(ABORT, 'memory_events is append-only: UPDATE refused'); END",
    "CREATE TRIGGER IF NOT EXISTS memory_events_no_delete BEFORE DELETE ON memory_events "
    "BEGIN SELECT RAISE(ABORT, 'memory_events is append-only: DELETE refused'); END",
)


def _create_guards(connection) -> None:
    """Append-only at the database level, not only in the ORM.

    The ORM hooks raise a readable error for normal code paths; these triggers
    also stop a stray UPDATE or DELETE that never goes through the ORM.
    """
    for statement in GUARD_STATEMENTS:
        connection.execute(text(statement))


# ---------------------------------------------------------------------------
# Schema lifecycle (create_all / drop_all / init_db)
# ---------------------------------------------------------------------------
def create_fts(connection) -> None:
    _create_guards(connection)
    if not TOKENIZER:
        return
    try:
        connection.execute(text(_ddl()))
        backfill(connection)
    except SQLAlchemyError as exc:  # pragma: no cover - driver dependent
        INDEX_ERRORS.append(f"create: {exc.__class__.__name__}")


def drop_fts(connection) -> None:
    try:
        connection.execute(text(f"DROP TABLE IF EXISTS {FTS_TABLE}"))
        for name in ("memory_events_no_update", "memory_events_no_delete"):
            connection.execute(text(f"DROP TRIGGER IF EXISTS {name}"))
    except SQLAlchemyError:  # pragma: no cover - driver dependent
        pass


def ensure_schema(engine: Engine) -> None:
    """Idempotent upgrade for a database created before this table existed."""
    with engine.begin() as connection:
        create_fts(connection)


def backfill(connection) -> None:
    """Index any event rows that are not in the index yet."""
    connection.execute(
        text(
            f"INSERT INTO {FTS_TABLE}(rowid, task_id, event_type, domain, title, body) "  # nosec B608
            "SELECT rowid, task_id, event_type, domain, title, content FROM memory_events "
            f"WHERE rowid NOT IN (SELECT rowid FROM {FTS_TABLE})"
        )
    )


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------
def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _index(db: Session, event: MemoryEvent) -> None:
    if not TOKENIZER:
        return
    try:
        db.execute(
            text(
                f"INSERT INTO {FTS_TABLE}(rowid, task_id, event_type, domain, title, body) "  # nosec B608
                "SELECT rowid, task_id, event_type, domain, title, content FROM memory_events "
                f"WHERE id = :id AND rowid NOT IN (SELECT rowid FROM {FTS_TABLE})"
            ),
            {"id": event.id},
        )
    except SQLAlchemyError as exc:  # pragma: no cover - driver dependent
        INDEX_ERRORS.append(f"index: {exc.__class__.__name__}")
        # Search still works through the LIKE fallback.


def append_event(
    db: Session,
    *,
    event_type: str,
    title: str,
    content: str = "",
    task: Task | None = None,
    task_id: str | None = None,
    task_title: str | None = None,
    domain: str | None = None,
    stage: str | None = None,
    status: str = "recorded",
    actor: str = "orchestrator",
    payload: dict[str, Any] | None = None,
    basis: str = "measured",
    created_at: datetime | None = None,
) -> MemoryEvent:
    """Append one immutable event and index it in the same transaction.

    The caller owns the commit, so an event never survives a rolled-back run.
    """
    event = MemoryEvent(
        task_id=task.id if task is not None else task_id,
        task_title=(task.title if task is not None else (task_title or ""))[:240],
        domain=(task.domain if task is not None else (domain or "general")),
        event_type=event_type,
        stage=stage,
        status=status,
        actor=actor,
        title=title[:240],
        content=content or "",
        payload=dict(payload or {}),
        basis=basis,
        created_at=created_at or _now(),
    )
    db.add(event)
    db.flush()
    _index(db, event)
    return event


# ---------------------------------------------------------------------------
# Searching
# ---------------------------------------------------------------------------
def _quote_match(query: str) -> str:
    return '"' + query.replace('"', '""') + '"'


def _terms(query: str) -> list[str]:
    """Whitespace tokens, quotes stripped so FTS5 syntax can never break a query."""
    cleaned = query.replace('"', " ").replace("'", " ")
    return [term for term in cleaned.split() if term]


def _long_terms(terms: list[str]) -> list[str]:
    # Trigram cannot index below three characters; unicode61 needs two to be useful.
    minimum = 3 if TOKENIZER == "trigram" else 2
    return [term for term in terms if len(term) >= minimum]


def _match_expression(terms: list[str]) -> str:
    # Every term is quoted, so user input can never inject FTS5 operators.
    suffix = "*" if TOKENIZER == "unicode61" else ""
    return " AND ".join(f'"{term}"{suffix}' for term in terms)


def _like_clause(column: str, name: str) -> str:
    return f"{column} LIKE :{name} ESCAPE '\\'"


def _like_pattern(query: str) -> str:
    escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _json_obj(value: Any) -> dict[str, Any]:
    """Raw SQL hands JSON columns back as text; ORM rows hand back a dict."""
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _snippet_from_text(text_value: str, query: str, width: int = 60) -> str:
    if not text_value:
        return ""
    lowered = text_value.lower()
    index = lowered.find(query.lower())
    if index < 0:
        return text_value[: width * 2].strip()
    start = max(0, index - width)
    end = min(len(text_value), index + len(query) + width)
    piece = text_value[start:end]
    head = "…" if start > 0 else ""
    tail = "…" if end < len(text_value) else ""
    return f"{head}{piece}{tail}"


def _filters(
    *,
    domain: str | None,
    event_type: str | None,
    task_id: str | None,
    since: datetime | None,
    until: datetime | None,
    short_terms: list[str] | None = None,
) -> tuple[list[str], dict[str, Any]]:
    clauses: list[str] = []
    params: dict[str, Any] = {}
    if domain:
        clauses.append("m.domain = :domain")
        params["domain"] = domain
    if event_type:
        clauses.append("m.event_type = :event_type")
        params["event_type"] = event_type
    if task_id:
        clauses.append("m.task_id = :task_id")
        params["task_id"] = task_id
    if since is not None:
        clauses.append("m.created_at >= :since")
        params["since"] = since
    if until is not None:
        clauses.append("m.created_at <= :until")
        params["until"] = until
    # Terms too short for the FTS index are filtered with LIKE on the join, so a
    # two-character Korean word still narrows a three-character FTS search.
    for index, term in enumerate(short_terms or []):
        name = f"short{index}"
        clauses.append(
            f"(m.title LIKE :{name} ESCAPE '\\' OR m.content LIKE :{name} ESCAPE '\\' "
            f"OR m.task_title LIKE :{name} ESCAPE '\\')"
        )
        params[name] = _like_pattern(term)
    return clauses, params


def _search_fts(
    db: Session,
    terms: list[str],
    limit: int,
    filters: list[str],
    params: dict[str, Any],
) -> list[dict[str, Any]]:
    where = " AND ".join([f"{FTS_TABLE} MATCH :match", *filters])  # nosec B608 - constants + placeholders
    sql = text(
        "SELECT m.id, m.task_id, m.task_title, m.domain, m.event_type, m.stage, m.status, "
        "m.basis, m.actor, m.title, m.content, m.created_at, m.payload, "
        f"bm25({FTS_TABLE}) AS rank, "
        f"snippet({FTS_TABLE}, {BODY_COLUMN_INDEX}, '«', '»', '…', 14) AS matched "  # nosec B608
        f"FROM {FTS_TABLE} JOIN memory_events m ON m.rowid = {FTS_TABLE}.rowid "  # nosec B608
        f"WHERE {where} ORDER BY rank LIMIT :limit"
    )
    rows = db.execute(
        sql, {**params, "match": _match_expression(terms), "limit": limit}
    ).mappings().all()
    return [dict(row) for row in rows]


def _search_like(
    db: Session,
    terms: list[str],
    limit: int,
    filters: list[str],
    params: dict[str, Any],
) -> list[dict[str, Any]]:
    term_params: dict[str, Any] = {}
    term_clauses: list[str] = []
    for index, term in enumerate(terms):
        name = f"term{index}"
        term_clauses.append(
            f"(m.title LIKE :{name} ESCAPE '\\' OR m.content LIKE :{name} ESCAPE '\\' "
            f"OR m.task_title LIKE :{name} ESCAPE '\\')"
        )
        term_params[name] = _like_pattern(term)
    extra = f" AND {' AND '.join(filters)}" if filters else ""
    sql = text(
        "SELECT m.id, m.task_id, m.task_title, m.domain, m.event_type, m.stage, m.status, "
        "m.basis, m.actor, m.title, m.content, m.created_at, m.payload, "
        "0.0 AS rank, '' AS matched "
        f"FROM memory_events m WHERE ({' AND '.join(term_clauses)}){extra} "  # nosec B608
        "ORDER BY m.created_at DESC LIMIT :limit"
    )
    rows = db.execute(sql, {**params, **term_params, "limit": limit}).mappings().all()
    return [dict(row) for row in rows]


def _count_fts(db: Session, terms: list[str], filters: list[str], params: dict[str, Any]) -> int:
    where = " AND ".join([f"{FTS_TABLE} MATCH :match", *filters])  # nosec B608 - constants + placeholders
    sql = text(
        f"SELECT count(*) FROM {FTS_TABLE} JOIN memory_events m ON m.rowid = {FTS_TABLE}.rowid "  # nosec B608
        f"WHERE {where}"
    )
    return int(db.execute(sql, {**params, "match": _match_expression(terms)}).scalar() or 0)


def _count_like(db: Session, terms: list[str], filters: list[str], params: dict[str, Any]) -> int:
    term_params: dict[str, Any] = {}
    term_clauses: list[str] = []
    for index, term in enumerate(terms):
        name = f"term{index}"
        term_clauses.append(
            f"(m.title LIKE :{name} ESCAPE '\\' OR m.content LIKE :{name} ESCAPE '\\' "
            f"OR m.task_title LIKE :{name} ESCAPE '\\')"
        )
        term_params[name] = _like_pattern(term)
    extra = f" AND {' AND '.join(filters)}" if filters else ""
    sql = text(
        f"SELECT count(*) FROM memory_events m WHERE ({' AND '.join(term_clauses)}){extra}"  # nosec B608
    )  # nosec B608 - constants + placeholders
    return int(db.execute(sql, {**params, **term_params}).scalar() or 0)


def _eligible_for_fts(terms: list[str]) -> bool:
    return bool(TOKENIZER) and bool(_long_terms(terms))


def search(
    db: Session,
    query: str,
    *,
    domain: str | None = None,
    event_type: str | None = None,
    task_id: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 20,
) -> tuple[list[dict[str, Any]], str, int]:
    """Search the raw log. Returns ``(results, match_backend, total_matches)``.

    A query is split into terms and all terms must match (AND), which is what a
    person means by typing two words. Terms of three or more characters go
    through FTS5; shorter Korean words such as 「권한」 or 「비용」 cannot be
    indexed by trigram and are applied as LIKE filters on the same rows, so the
    result is still complete instead of silently empty.
    """
    query = " ".join((query or "").split())
    if not query:
        raise ValueError("검색어를 입력해 주세요.")
    terms = _terms(query)
    if not terms:
        raise ValueError("검색어에서 찾을 수 있는 단어가 없습니다.")

    long_terms = _long_terms(terms)
    short_terms = [term for term in terms if term not in long_terms]

    rows: list[dict[str, Any]] = []
    total = 0
    backend = "like"
    if _eligible_for_fts(terms):
        filters, params = _filters(
            domain=domain,
            event_type=event_type,
            task_id=task_id,
            since=since,
            until=until,
            short_terms=short_terms,
        )
        try:
            rows = _search_fts(db, long_terms, limit, filters, params)
            total = _count_fts(db, long_terms, filters, params)
            backend = f"fts5:{TOKENIZER}" + ("+like" if short_terms else "")
        except SQLAlchemyError as exc:  # pragma: no cover - driver dependent
            INDEX_ERRORS.append(f"search: {exc.__class__.__name__}")
            rows = []
            total = 0
    if not rows:
        filters, params = _filters(
            domain=domain, event_type=event_type, task_id=task_id, since=since, until=until
        )
        rows = _search_like(db, terms, limit, filters, params)
        total = _count_like(db, terms, filters, params)
        backend = "like" if not TOKENIZER else f"like_fallback({TOKENIZER})"

    results = []
    for row in rows:
        snippet = (row.get("matched") or "").strip() or _snippet_from_text(
            row.get("content") or row.get("title") or "", query
        )
        results.append(
            {
                "event_id": row["id"],
                "task_id": row["task_id"],
                "task_title": row["task_title"],
                "domain": row["domain"],
                "event_type": row["event_type"],
                "stage": row["stage"],
                "status": row["status"],
                "basis": row["basis"],
                "actor": row["actor"],
                "title": row["title"],
                "snippet": snippet.replace("\n", " ")[:400],
                "content": row["content"],
                "payload": _json_obj(row["payload"]),
                "score": round(-float(row["rank"] or 0.0), 4),
                "created_at": row["created_at"],
            }
        )
    return results, backend, total


# ---------------------------------------------------------------------------
# Aggregating at query time
# ---------------------------------------------------------------------------
GROUPABLE = {
    "event_type": MemoryEvent.event_type,
    "stage": MemoryEvent.stage,
    "domain": MemoryEvent.domain,
    "status": MemoryEvent.status,
    "basis": MemoryEvent.basis,
    "actor": MemoryEvent.actor,
    "task": MemoryEvent.task_id,
}


def aggregate(
    db: Session,
    *,
    group_by: str = "event_type",
    since: datetime | None = None,
    until: datetime | None = None,
    domain: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    if group_by == "day":
        column = func.date(MemoryEvent.created_at)
    elif group_by in GROUPABLE:
        column = GROUPABLE[group_by]
    else:
        raise ValueError(f"group_by는 {', '.join([*GROUPABLE, 'day'])} 중 하나여야 합니다.")

    stmt = select(column.label("key"), func.count(MemoryEvent.id).label("count"))
    if since is not None:
        stmt = stmt.where(MemoryEvent.created_at >= since)
    if until is not None:
        stmt = stmt.where(MemoryEvent.created_at <= until)
    if domain:
        stmt = stmt.where(MemoryEvent.domain == domain)
    stmt = stmt.group_by(column).order_by(func.count(MemoryEvent.id).desc()).limit(max(1, min(limit, 200)))
    return [{"key": str(row.key) if row.key is not None else "", "count": int(row.count)} for row in db.execute(stmt)]


def stats(db: Session) -> dict[str, Any]:
    total = int(db.scalar(select(func.count(MemoryEvent.id))) or 0)
    indexed: int | None = None
    if TOKENIZER:
        try:
            indexed = int(db.execute(text(f"SELECT count(*) FROM {FTS_TABLE}")).scalar() or 0)  # nosec B608
        except SQLAlchemyError:  # pragma: no cover - driver dependent
            indexed = None
    first = db.scalar(select(func.min(MemoryEvent.created_at)))
    latest = db.scalar(select(func.max(MemoryEvent.created_at)))
    return {
        "events": total,
        "indexed_events": indexed,
        "backend": backend_label(),
        "fts_enabled": fts_enabled(),
        "tokenizer": TOKENIZER,
        "first_event_at": first,
        "latest_event_at": latest,
        "by_event_type": aggregate(db, group_by="event_type", limit=20),
        "by_domain": aggregate(db, group_by="domain", limit=20),
    }


def recent_events(db: Session, *, task_id: str | None = None, limit: int = 50) -> Iterable[dict[str, Any]]:
    stmt = select(MemoryEvent).order_by(MemoryEvent.created_at.desc()).limit(max(1, min(limit, 200)))
    if task_id:
        stmt = stmt.where(MemoryEvent.task_id == task_id)
    for event in db.scalars(stmt):
        yield {
            "event_id": event.id,
            "task_id": event.task_id,
            "task_title": event.task_title,
            "domain": event.domain,
            "event_type": event.event_type,
            "stage": event.stage,
            "status": event.status,
            "actor": event.actor,
            "basis": event.basis,
            "title": event.title,
            "content": event.content,
            "payload": event.payload or {},
            "created_at": event.created_at,
        }


# ---------------------------------------------------------------------------
# Keep the index in step with the table lifecycle
# ---------------------------------------------------------------------------
sa_event.listen(MemoryEvent.__table__, "after_create", lambda _t, connection, **_kw: create_fts(connection))
sa_event.listen(MemoryEvent.__table__, "after_drop", lambda _t, connection, **_kw: drop_fts(connection))
