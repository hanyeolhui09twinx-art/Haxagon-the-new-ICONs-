"""Sovereignty preferences: local-first ownership and the opt-in data flywheel.

Honesty rules for v1:
* The core loop is free and local. There is no per-token paywall and no
  account requirement.
* Data contribution is **off by default** and stored only as a preference in
  the user's own database. This version does not transmit task traces
  anywhere; an export/contribution path would be a separate, explicit action.
* Autonomy is the user's decision: ``ask_when_needed`` runs the pipeline and
  stops at the approval gate, ``always_confirm`` asks before the pipeline
  starts at all. Both are stored locally and honoured by the task endpoint.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ..models.settings import AppSetting

SETTINGS_KEY = "sovereignty"

APPROVAL_POLICIES = ("ask_when_needed", "always_confirm")
DEFAULT_APPROVAL_POLICY = "ask_when_needed"

DEFAULTS: dict[str, Any] = {
    "local_first": True,
    "owned_by": "user",
    "paywall": False,
    "data_contribution": {
        "enabled": False,
        "anonymous": True,
        "scope": ["verification_traces"],
        "transport": "none",
    },
    "autonomy": {
        "approval_policy": DEFAULT_APPROVAL_POLICY,
    },
}


def _load(db: Session) -> dict[str, Any]:
    row = db.get(AppSetting, SETTINGS_KEY)
    if row is None:
        return {}
    return dict(row.value or {})


def get_preferences(db: Session) -> dict[str, Any]:
    stored = _load(db)
    merged = {**DEFAULTS, **stored}
    contribution = {**DEFAULTS["data_contribution"], **(stored.get("data_contribution") or {})}
    merged["data_contribution"] = contribution
    autonomy = {**DEFAULTS["autonomy"], **(stored.get("autonomy") or {})}
    if autonomy.get("approval_policy") not in APPROVAL_POLICIES:
        autonomy["approval_policy"] = DEFAULT_APPROVAL_POLICY
    merged["autonomy"] = autonomy
    merged["notes"] = [
        "핵심 루프는 무료이며 로컬에서 실행됩니다. 토큰 과금이나 계정 가입이 필요하지 않습니다.",
        "데이터 기여는 기본적으로 꺼져 있습니다. 켜더라도 이 버전은 어떤 데이터도 외부로 전송하지 않습니다.",
        "모든 과업·근거·결정은 사용자의 SQLite 파일에만 저장됩니다.",
        "자율성 수준은 사용자가 정합니다. 승인 게이트는 어떤 설정에서도 사라지지 않습니다.",
    ]
    return merged


def update_preferences(
    db: Session,
    *,
    contribution_enabled: bool | None = None,
    anonymous: bool | None = None,
    approval_policy: str | None = None,
) -> dict[str, Any]:
    current = _load(db)
    contribution = {**DEFAULTS["data_contribution"], **(current.get("data_contribution") or {})}
    if contribution_enabled is not None:
        contribution["enabled"] = bool(contribution_enabled)
    if anonymous is not None:
        contribution["anonymous"] = bool(anonymous)

    autonomy = {**DEFAULTS["autonomy"], **(current.get("autonomy") or {})}
    if approval_policy is not None:
        if approval_policy not in APPROVAL_POLICIES:
            raise ValueError(f"알 수 없는 자율성 수준: {approval_policy}")
        autonomy["approval_policy"] = approval_policy

    value = {
        "local_first": True,
        "owned_by": "user",
        "paywall": False,
        "data_contribution": contribution,
        "autonomy": autonomy,
    }
    row = db.get(AppSetting, SETTINGS_KEY)
    if row is None:
        row = AppSetting(key=SETTINGS_KEY, value=value)
        db.add(row)
    else:
        row.value = value
    db.commit()
    db.refresh(row)
    return get_preferences(db)


def contribution_enabled(db: Session) -> bool:
    return bool(get_preferences(db)["data_contribution"].get("enabled"))


def approval_policy(db: Session) -> str:
    """The user's chosen autonomy level, defaulting to the gentlest useful one."""
    return get_preferences(db)["autonomy"].get("approval_policy") or DEFAULT_APPROVAL_POLICY
