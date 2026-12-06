"""Test configuration.

The environment must point at a throwaway SQLite file *before* the app package
is imported, so the real database is never touched by tests.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="haxagon-tests-"))
os.environ["HAXAGON_DB_PATH"] = str(_TMP / "test.db")
os.environ["HAXAGON_TESTING"] = "1"
os.environ["HAXAGON_AUTO_RUN"] = "1"
os.environ["HAXAGON_LLM_PROVIDER"] = "none"
os.environ.pop("HAXAGON_DATABASE_URL", None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend.database import Base, SessionLocal, engine  # noqa: E402
from backend.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def clean_database():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield


@pytest.fixture
def client() -> TestClient:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def sample_task_payload() -> dict:
    return {
        "title": "JWT 로그인 기능 추가",
        "description": "FastAPI 서비스에 이메일/비밀번호 로그인과 JWT 발급을 추가한다.",
        "domain": "backend",
        "task_type": "feature",
        "priority": "high",
        "constraints": ["외부 인증 SaaS 사용 금지", "오프라인 개발 환경"],
        "success_criteria": ["로그인 성공 시 액세스 토큰 발급", "잘못된 비밀번호는 401"],
        "auto_run": True,
    }
