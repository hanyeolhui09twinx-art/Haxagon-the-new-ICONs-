"""API surface, static UI, and the sovereignty setting."""

from __future__ import annotations


def test_health_reports_offline_engine(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["database"] == "sqlite"
    assert body["offline"] is True
    assert body["engine"] == "local"


def test_meta_declares_the_thesis_and_sovereignty(client):
    body = client.get("/api/meta").json()
    assert "Composition of Specialized ASIs" in body["thesis"]
    assert len(body["stages"]) == 9
    assert "learning" in body["stages"]  # Learning ASI owns the rule-extraction stage
    assert body["sovereignty"]["local_first"] is True
    assert body["sovereignty"]["paywall"] is False
    assert body["sovereignty"]["data_contribution"]["enabled"] is False


def test_asi_registry_has_six_specialized_modules(client):
    body = client.get("/api/asi-modules").json()
    ids = {module["id"] for module in body["modules"]}
    assert ids == {"coding", "verification", "industry", "future", "learning", "governance"}
    learning = next(module for module in body["modules"] if module["id"] == "learning")
    assert learning["stages"] == ["learning"]
    assert "승인" in learning["description"] or "사람" in learning["description"]
    assert body["orchestrator"]["id"] == "personal-agent-orchestrator"
    for module in body["modules"]:
        assert module["stages"], f"{module['id']} must own at least one stage"
        assert module["capabilities"]


def test_control_tower_page_is_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "HAXAGON" in response.text
    assert "Control Tower" in response.text


def test_static_assets_are_local(client):
    css = client.get("/static/styles.css")
    icons = client.get("/favicon.svg")
    assert css.status_code == 200
    assert icons.status_code == 200
    assert "http" not in css.text.split("url(")[0]  # no external font/CDN import


def test_openapi_schema_is_available(client):
    body = client.get("/openapi.json").json()
    assert "/api/tasks" in body["paths"]
    assert "/api/scenario-analysis/validate" in body["paths"]
    assert "/api/learning/rules" in body["paths"]
    assert "/api/learning/extract" in body["paths"]
    assert "/api/memory/search" in body["paths"]


def test_invalid_domain_is_rejected(client):
    response = client.post("/api/tasks", json={"title": "테스트 과업", "domain": "nope"})
    assert response.status_code == 422


def test_short_title_is_rejected(client):
    response = client.post("/api/tasks", json={"title": "ab"})
    assert response.status_code == 422


def test_list_and_filter(client, sample_task_payload):
    client.post("/api/tasks", json=sample_task_payload)
    client.post("/api/tasks", json={"title": "두 번째 과업", "auto_run": False})

    all_tasks = client.get("/api/tasks").json()
    assert len(all_tasks) == 2

    awaiting = client.get("/api/tasks?status=awaiting_approval").json()
    assert len(awaiting) == 1
    assert awaiting[0]["status"] == "awaiting_approval"

    pending = client.get("/api/tasks?status=pending").json()
    assert len(pending) == 1


def test_unknown_status_filter_is_a_client_error(client):
    response = client.get("/api/tasks?status=bogus")
    assert response.status_code == 400


def test_missing_task_returns_404(client):
    assert client.get("/api/tasks/tsk_missing").status_code == 404
    assert client.post("/api/tasks/tsk_missing/run").status_code == 404


def test_delete_task(client, sample_task_payload):
    task = client.post("/api/tasks", json=sample_task_payload).json()["task"]

    # delete_task is a human-approval action: the first call creates the
    # approval and deletes nothing, the retry spends it.
    refused = client.delete(f"/api/tasks/{task['id']}")
    assert refused.status_code == 403
    approval_id = refused.json()["detail"]["approval_id"]
    assert client.post(
        f"/api/agent/approvals/{approval_id}/review",
        json={"reviewer": "operator", "approve": True},
    ).status_code == 200

    assert (
        client.delete(f"/api/tasks/{task['id']}", params={"approval_id": approval_id}).status_code
        == 204
    )
    assert client.get(f"/api/tasks/{task['id']}").status_code == 404


def test_sovereignty_defaults_and_update(client):
    initial = client.get("/api/sovereignty").json()
    assert initial["local_first"] is True
    assert initial["data_contribution"]["enabled"] is False
    assert initial["data_contribution"]["transport"] == "none"

    updated = client.put("/api/sovereignty", json={"contribution_enabled": True}).json()
    assert updated["data_contribution"]["enabled"] is True
    assert "전송하지 않습니다" in " ".join(updated["notes"])

    persisted = client.get("/api/sovereignty").json()
    assert persisted["data_contribution"]["enabled"] is True

    off = client.put("/api/sovereignty", json={"contribution_enabled": False}).json()
    assert off["data_contribution"]["enabled"] is False


def test_sovereignty_rejects_unknown_fields(client):
    response = client.put("/api/sovereignty", json={"upload_everything": True})
    assert response.status_code == 422


def test_autonomy_defaults_to_asking_only_when_needed(client):
    body = client.get("/api/sovereignty").json()
    assert body["autonomy"]["approval_policy"] == "ask_when_needed"


def test_autonomy_policy_is_stored_locally(client):
    updated = client.put("/api/sovereignty", json={"approval_policy": "always_confirm"}).json()
    assert updated["autonomy"]["approval_policy"] == "always_confirm"
    assert client.get("/api/sovereignty").json()["autonomy"]["approval_policy"] == "always_confirm"

    back = client.put("/api/sovereignty", json={"approval_policy": "ask_when_needed"}).json()
    assert back["autonomy"]["approval_policy"] == "ask_when_needed"


def test_autonomy_rejects_unknown_policy(client):
    response = client.put("/api/sovereignty", json={"approval_policy": "do_whatever"})
    assert response.status_code == 422


def test_always_confirm_waits_for_the_user_before_running(client, sample_task_payload):
    client.put("/api/sovereignty", json={"approval_policy": "always_confirm"})
    body = client.post("/api/tasks", json=sample_task_payload).json()
    assert body["task"]["status"] == "pending"
    assert "확인" in body["message"]

    # An explicit tap on “계속하기” is the confirmation, so the run proceeds.
    task_id = body["task"]["id"]
    run = client.post(f"/api/tasks/{task_id}/run").json()
    assert run["task"]["status"] == "awaiting_approval"


def test_ask_when_needed_runs_straight_to_the_approval_gate(client, sample_task_payload):
    body = client.post("/api/tasks", json=sample_task_payload).json()
    assert body["task"]["status"] == "awaiting_approval"


def test_task_export_is_portable(client, sample_task_payload):
    task = client.post("/api/tasks", json=sample_task_payload).json()["task"]
    response = client.get(f"/api/tasks/{task['id']}/export")
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    body = response.json()
    assert body["schema"] == "haxagon.task.v1"
    assert body["task"]["id"] == task["id"]
    assert body["task"]["evidence"][0]["source_reference"]
    assert body["task"]["scenario_analysis"]["sources"]
    assert body["task"]["stage_log"][0]["asi_id"]
