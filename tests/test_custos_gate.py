"""Authorization gate, human approval, and the hash-chained audit log (Part 3).

The gate is tested at two levels: the objects (policy, approval store, audit
chain) and the HTTP surface that a reviewer actually uses.
"""

from __future__ import annotations

import pytest
from sqlalchemy import text

from backend.config import settings
from backend.database import SessionLocal, engine
from backend.models import AuditEvent, CustosApproval
from backend.security import custos_gate as gate_module
from backend.security.custos_gate import (
    GENESIS_HASH,
    CustosActionRequest,
    CustosAgentPolicy,
    CustosApprovalConflict,
    CustosApprovalExpired,
    CustosApprovalStore,
    CustosAuditLog,
    CustosDecision,
    CustosGate,
    CustosParameterError,
    CustosPolicyEngine,
    entry_hash,
    record_human_decision,
    reject_raw_secrets,
)


def _request(action: str = "read_task", resource: str = "task:abc", **kwargs) -> CustosActionRequest:
    return CustosActionRequest(
        agent_id=kwargs.pop("agent_id", "personal-agent"), action=action, resource=resource, **kwargs
    )


# --------------------------------------------------------------------------
# Policy
# --------------------------------------------------------------------------
def test_permitted_action_is_allowed(db):
    outcome = CustosGate(db).submit(_request())
    assert outcome.decision is CustosDecision.ALLOW
    assert outcome.audit_seq == 1


def test_human_approval_action_creates_an_approval(db):
    outcome = CustosGate(db).submit(_request("delete_task", "task:abc"))
    assert outcome.decision is CustosDecision.HUMAN_APPROVAL
    assert outcome.approval is not None
    assert outcome.approval.status == "pending"
    assert outcome.approval.request_digest == outcome.request.digest


@pytest.mark.parametrize(
    ("agent_id", "action", "resource"),
    [
        ("ghost-agent", "read_task", "task:abc"),  # unknown agent
        ("personal-agent", "wire_money", "task:abc"),  # action not listed
        ("personal-agent", "read_task", "settings:global"),  # out of scope
        ("personal-agent", "disable_gate", "gate:main"),  # hard deny
        ("operator", "delete_audit_log", "audit:all"),  # hard deny for everyone
        ("operator", "modify_gate_policy", "policy:default"),
    ],
)
def test_blocked_requests_are_denied_by_default(db, agent_id, action, resource):
    outcome = CustosGate(db).submit(_request(action, resource, agent_id=agent_id))
    assert outcome.decision is CustosDecision.BLOCK
    assert outcome.reason
    entry = db.get(AuditEvent, outcome.audit_seq)
    assert entry.decision == "BLOCK"


def test_policy_engine_is_deny_by_default_for_an_empty_table():
    engine_ = CustosPolicyEngine(policies={})
    decision, reason = engine_.evaluate(_request())
    assert decision is CustosDecision.BLOCK
    assert "No policy" in reason


def test_custom_policy_can_require_approval_for_any_action():
    engine_ = CustosPolicyEngine(
        policies={
            "personal-agent": CustosAgentPolicy(
                action_resources={"run_task": frozenset({"task"})},
                human_approval_actions=frozenset({"run_task"}),
            )
        }
    )
    decision, _reason = engine_.evaluate(_request("run_task"))
    assert decision is CustosDecision.HUMAN_APPROVAL


# --------------------------------------------------------------------------
# Raw secrets
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "parameters",
    [
        {"password": "hunter2"},
        {"api_key": "sk-" + "abcdefghijklmnop"},
        {"nested": [{"client_secret": "abc123"}]},
        {"token": "abc"},
        {"Authorization": "Bearer abc"},
    ],
)
def test_raw_credentials_are_rejected(parameters):
    with pytest.raises(CustosParameterError):
        reject_raw_secrets(parameters)


def test_managed_reference_is_accepted():
    reject_raw_secrets({"password_ref": "keyring:github", "token_reference": "keyring:gh"})


def test_request_construction_rejects_raw_secrets(db):
    with pytest.raises(CustosParameterError):
        CustosActionRequest(
            agent_id="personal-agent",
            action="read_task",
            resource="task:abc",
            parameters={"password": "hunter2"},
        )


def test_gate_never_stores_raw_parameters(db):
    outcome = CustosGate(db).submit(
        _request(parameters={"note": "고객 someone@example.com", "count": 3})
    )
    entry = db.get(AuditEvent, outcome.audit_seq)
    assert "someone@example.com" not in entry.parameters_preview
    assert "[REDACTED:EMAIL]" in entry.parameters_preview


# --------------------------------------------------------------------------
# Audit chain
# --------------------------------------------------------------------------
def test_chain_is_append_only_hash_linked(db):
    log = CustosAuditLog(db)
    first = log.append(actor="agent", action="read_task", resource="task:a", decision="ALLOW")
    second = log.append(actor="agent", action="read_task", resource="task:b", decision="ALLOW")
    assert first.prev_hash == GENESIS_HASH
    assert second.prev_hash == first.entry_hash
    assert log.verify().ok is True
    assert log.count() == 2


def test_verify_detects_a_tampered_row(db):
    log = CustosAuditLog(db)
    log.append(actor="agent", action="read_task", resource="task:a", decision="BLOCK")
    log.append(actor="agent", action="read_task", resource="task:b", decision="BLOCK")
    assert log.verify().ok is True

    with engine.begin() as connection:
        connection.execute(
            text("UPDATE audit_events SET decision = 'ALLOW' WHERE seq = 2")
        )
    db.expire_all()
    result = log.verify()
    assert result.ok is False
    assert "mismatch" in result.detail


def test_verify_detects_a_missing_row(db):
    log = CustosAuditLog(db)
    log.append(actor="agent", action="read_task", resource="task:a", decision="ALLOW")
    log.append(actor="agent", action="read_task", resource="task:b", decision="ALLOW")
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM audit_events WHERE seq = 1"))
    db.expire_all()
    assert log.verify().ok is False


def test_audit_rows_cannot_be_updated_through_the_orm(db):
    log = CustosAuditLog(db)
    entry = log.append(actor="agent", action="read_task", resource="task:a", decision="ALLOW")
    entry.reason = "rewritten"
    with pytest.raises(ValueError):
        db.commit()
    db.rollback()


def test_audit_rows_cannot_be_deleted_through_the_orm(db):
    log = CustosAuditLog(db)
    entry = log.append(actor="agent", action="read_task", resource="task:a", decision="ALLOW")
    db.delete(entry)
    with pytest.raises(ValueError):
        db.commit()
    db.rollback()


def test_entry_hash_is_deterministic():
    payload = {"seq": 1, "id": "aud_x", "action": "read_task"}
    assert entry_hash(payload, GENESIS_HASH) == entry_hash(payload, GENESIS_HASH)
    assert entry_hash(payload, GENESIS_HASH) != entry_hash(payload, "f" * 64)


# --------------------------------------------------------------------------
# Approvals
# --------------------------------------------------------------------------
def test_review_records_the_decision_on_the_chain(db):
    gate = CustosGate(db)
    outcome = gate.submit(_request("delete_task", "task:abc"))
    approval_id = outcome.approval.id

    approved = gate.review(approval_id, reviewer="한열희", approve=True, note="확인했습니다")
    assert approved.status == "approved"
    assert approved.reviewer == "한열희"

    entries = CustosAuditLog(db).entries(limit=10)
    assert entries[0].action == "review_approval"
    assert entries[0].decision == "APPROVED"
    assert CustosAuditLog(db).verify().ok is True


def test_an_approval_cannot_be_reviewed_twice(db):
    gate = CustosGate(db)
    approval_id = gate.submit(_request("delete_task", "task:abc")).approval.id
    gate.review(approval_id, reviewer="operator", approve=False, note="불필요")
    with pytest.raises(CustosApprovalConflict):
        gate.review(approval_id, reviewer="operator", approve=True)


def test_expired_approval_cannot_be_approved(db):
    store = CustosApprovalStore(db, ttl_seconds=-60)
    approval = store.create(_request("delete_task", "task:abc"), "needs a human")
    assert store.pending() == []
    with pytest.raises(CustosApprovalExpired):
        store.review(approval.id, reviewer="operator", approve=True)
    assert db.get(CustosApproval, approval.id).status == "expired"


def test_approval_is_bound_to_the_request_digest(db):
    store = CustosApprovalStore(db)
    first = store.create(_request("delete_task", "task:abc"), "a")
    second = store.create(_request("delete_task", "task:xyz"), "b")
    assert first.request_digest != second.request_digest
    assert first.request_digest == _request("delete_task", "task:abc").digest


# --------------------------------------------------------------------------
# HTTP surface
# --------------------------------------------------------------------------
def test_agent_action_allow_returns_200(client):
    response = client.post(
        "/api/agent/actions",
        json={"agent_id": "personal-agent", "action": "read_task", "resource": "task:abc"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["decision"] == "ALLOW"
    assert body["execution"]["status"] == "simulated"
    assert body["audit"]["seq"] == 1


def test_agent_action_human_approval_returns_202_and_an_id(client):
    response = client.post(
        "/api/agent/actions",
        json={"agent_id": "personal-agent", "action": "delete_task", "resource": "task:abc"},
    )
    assert response.status_code == 202
    body = response.json()
    assert body["decision"] == "HUMAN_APPROVAL"
    assert body["approval"]["id"].startswith("apr_")
    assert body["execution"]["status"] == "not_executed"

    pending = client.get("/api/agent/approvals").json()["pending"]
    assert [item["id"] for item in pending] == [body["approval"]["id"]]

    reviewed = client.post(
        f"/api/agent/approvals/{body['approval']['id']}/review",
        json={"reviewer": "한열희", "approve": True, "note": "삭제 승인"},
    )
    assert reviewed.status_code == 200
    assert reviewed.json()["status"] == "approved"


def test_agent_action_block_returns_403(client):
    response = client.post(
        "/api/agent/actions",
        json={"agent_id": "personal-agent", "action": "disable_gate", "resource": "gate:main"},
    )
    assert response.status_code == 403
    assert response.json()["decision"] == "BLOCK"


def test_agent_action_with_raw_secret_returns_422_and_is_logged(client):
    response = client.post(
        "/api/agent/actions",
        json={
            "agent_id": "personal-agent",
            "action": "read_task",
            "resource": "task:abc",
            "parameters": {"password": "hunter2"},
        },
    )
    assert response.status_code == 422
    logs = client.get("/api/audit-logs").json()
    assert logs["events"][0]["decision"] == "BLOCK"
    assert "credential" in logs["events"][0]["reason"]


def test_audit_log_endpoint_reports_the_chain(client):
    client.post(
        "/api/agent/actions",
        json={"agent_id": "personal-agent", "action": "read_task", "resource": "task:abc"},
    )
    body = client.get("/api/audit-logs").json()
    assert body["ok"] is True
    assert body["total"] == 1
    assert body["chain"]["ok"] is True
    assert body["events"][0]["action"] == "read_task"
    verify = client.get("/api/audit-logs/verify").json()
    assert verify["ok"] is True and verify["entries"] == 1


def test_audit_log_requires_the_token_when_auth_is_on(client):
    settings.auth_token = "s3cret-token-value"
    assert client.get("/api/audit-logs").status_code == 401
    assert client.get("/api/agent/approvals").status_code == 401
    ok = client.get("/api/audit-logs", headers={"Authorization": "Bearer s3cret-token-value"})
    assert ok.status_code == 200


def test_task_approval_lands_on_the_same_chain(client, sample_task_payload):
    created = client.post("/api/tasks", json=sample_task_payload).json()
    task = created["task"]
    decided = client.post(
        f"/api/tasks/{task['id']}/decision",
        json={"decision": "approve", "note": "좋습니다", "approver": "한열희"},
    )
    assert decided.status_code == 200
    events = client.get("/api/audit-logs").json()["events"]
    assert any(event["action"] == "decide_task" and event["decision"] == "APPROVED" for event in events)


def test_sovereignty_change_is_recorded(client):
    client.put("/api/sovereignty", json={"approval_policy": "always_confirm"})
    events = client.get("/api/audit-logs").json()["events"]
    assert events[0]["action"] == "update_sovereignty"


# --------------------------------------------------------------------------
# Naming: the gate can never shadow HAXAGON's own names
# --------------------------------------------------------------------------
def test_classes_are_namespaced_and_never_shadow_haxagon_names():
    """Every class this module defines carries the Custos prefix.

    That is what keeps `CustosDecision`, `CustosActionRequest`, `CustosAuditLog`
    and friends from ever shadowing HAXAGON's own `Task`, `Decision` or
    `AuditLog` in an import list.
    """
    import inspect

    for name in gate_module.__all__:
        value = getattr(gate_module, name)
        if inspect.isclass(value):
            assert name.startswith("Custos"), name
            if value.__module__ != "builtins":  # type aliases point at str/dict
                assert value.__module__ == gate_module.__name__, name

    for shadowed in ("Decision", "PolicyEngine", "AuditLog", "ApprovalStore", "ActionRequest"):
        assert shadowed not in gate_module.__all__
        assert not hasattr(gate_module, shadowed)
