"""Task deletion goes through the gate, in the right order (P0-1b).

The bug: ``DELETE /api/tasks/{id}`` deleted the row first and *then* wrote a
``DELETED`` audit event. The gate was never asked, even though ``delete_task``
is a human-approval action in its policy, and a failed delete could leave an
audit trail claiming a deletion that never happened.

The fixed order is: gate approval -> delete -> spend the grant -> record it.
"""

from __future__ import annotations

import pytest


@pytest.fixture
def a_task(client) -> str:
    response = client.post(
        "/api/tasks",
        json={"title": "삭제될 과업", "description": "게이트 테스트용", "auto_run": False},
    )
    assert response.status_code == 201
    return response.json()["task"]["id"]


def _approve(client, approval_id: str, approve: bool = True) -> None:
    response = client.post(
        f"/api/agent/approvals/{approval_id}/review",
        json={"reviewer": "operator", "approve": approve, "note": "테스트 결정"},
    )
    assert response.status_code == 200, response.text


def test_delete_without_approval_is_refused_and_deletes_nothing(client, a_task):
    response = client.delete(f"/api/tasks/{a_task}")

    assert response.status_code == 403
    detail = response.json()["detail"]
    assert detail["code"] == "approval_required"
    assert detail["decision"] == "HUMAN_APPROVAL"
    assert detail["approval_id"], "the caller needs the id a person can approve"
    assert client.get(f"/api/tasks/{a_task}").status_code == 200


def test_approval_then_delete_removes_the_task_and_spends_the_grant(client, a_task):
    first = client.delete(f"/api/tasks/{a_task}")
    approval_id = first.json()["detail"]["approval_id"]
    _approve(client, approval_id)

    response = client.delete(f"/api/tasks/{a_task}", params={"approval_id": approval_id})
    assert response.status_code == 204
    assert client.get(f"/api/tasks/{a_task}").status_code == 404

    grants = client.get("/api/agent/grants").json()["grants"]
    delete_grants = [grant for grant in grants if grant["action"] == "delete_task"]
    assert delete_grants and delete_grants[0]["status"] == "consumed"
    assert delete_grants[0]["consumer"] == "operator"

    events = client.get("/api/audit-logs", params={"action": "delete_task"}).json()["events"]
    decisions = {event["decision"] for event in events}
    assert {"ALLOW", "CONSUMED", "DELETED"} <= decisions
    assert client.get("/api/audit-logs/verify").json()["ok"] is True


def test_a_rejected_approval_cannot_delete(client, a_task):
    first = client.delete(f"/api/tasks/{a_task}")
    approval_id = first.json()["detail"]["approval_id"]
    _approve(client, approval_id, approve=False)

    response = client.delete(f"/api/tasks/{a_task}", params={"approval_id": approval_id})
    assert response.status_code == 409
    assert client.get(f"/api/tasks/{a_task}").status_code == 200


def test_the_approval_is_bound_to_this_task_only(client, a_task):
    other = client.post(
        "/api/tasks",
        json={"title": "다른 과업", "description": "게이트 테스트용", "auto_run": False},
    ).json()["task"]["id"]
    approval_id = client.delete(f"/api/tasks/{a_task}").json()["detail"]["approval_id"]
    _approve(client, approval_id)

    response = client.delete(f"/api/tasks/{other}", params={"approval_id": approval_id})
    assert response.status_code == 409
    assert client.get(f"/api/tasks/{other}").status_code == 200


def test_an_unknown_approval_id_is_a_404(client, a_task):
    response = client.delete(f"/api/tasks/{a_task}", params={"approval_id": "apr_nope"})
    assert response.status_code == 404
    assert client.get(f"/api/tasks/{a_task}").status_code == 200
