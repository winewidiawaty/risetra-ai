import asyncio
import sqlite3
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.agents.base_agent import BaseAgent
from app.api import create_app
from app.core.config import Settings
from app.orchestrator.registry import AgentRegistry, AgentUnavailable
from app.schemas.agent import AgentRequest, AgentResponse
from scripts.check_ready import probe


@pytest.fixture
def settings(tmp_path):
    return Settings(
        _env_file=None,
        database_path=tmp_path / "db.sqlite",
        gemini_api_key=None,
        openalex_api_key=None,
    )


@pytest.fixture
def payload():
    return dict(
        session_id=str(uuid4()), agent_id="literature_scout", instruction="PRIVATE_TEXT"
    )


def test_restart(settings, payload):
    for _ in range(2):
        with TestClient(create_app(settings)) as client:
            assert client.get("/health").json() == {
                "database": "ok",
                "registered": 5,
                "ready": 5,
            }
            assert len(client.get("/agents").json()) == 5
            result = client.post("/contracts/check", json=payload)
            assert result.status_code == 200 and not result.json()["executed"]
            assert result.headers["X-Request-ID"]
    with sqlite3.connect(settings.db_file) as db:
        assert db.execute("select count(*) from sessions").fetchone()[0] == 1
        assert db.execute("select count(*) from contract_checks").fetchone()[0] == 2
        assert "PRIVATE_TEXT" not in "".join(db.iterdump())


@pytest.mark.parametrize(
    "extra,code",
    [
        ({"agent_id": "unknown"}, 404),
        ({"instruction": " "}, 422),
        ({"document_ids": ["bad"]}, 422),
        ({"debug": True}, 422),
    ],
)
def test_invalid(settings, payload, extra, code):
    with TestClient(create_app(settings)) as client:
        result = client.post("/contracts/check", json=payload | extra)
        assert result.status_code == code
        assert "PRIVATE_TEXT" not in result.text


def test_db_failure(settings, monkeypatch):
    def fail():
        raise SQLAlchemyError("PRIVATE_TEXT")

    with TestClient(create_app(settings)) as client:
        monkeypatch.setattr(client.app.state.store, "ping", fail)
        response = client.get("/health")
        assert response.status_code == 503 and "PRIVATE_TEXT" not in response.text


def test_duplicate(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text("- {id: test, name: Test, capabilities: [test]}\n" * 2)
    with pytest.raises(ValueError):
        AgentRegistry(path)


class FixtureAgent(BaseAgent):
    id = "literature_scout"

    async def run(self, request):
        return AgentResponse(
            trace_id=request.trace_id,
            agent_id=self.id,
            status="completed",
            message="OK",
        )


def test_registry(payload):
    registry = AgentRegistry()
    request = AgentRequest(**payload)
    with pytest.raises(AgentUnavailable):
        asyncio.run(registry.execute(request))
    registry.register(FixtureAgent())
    assert asyncio.run(registry.execute(request)).trace_id == request.trace_id
    with pytest.raises(ValueError):
        registry.register(FixtureAgent())


def test_keys(settings):
    with httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(429))
    ) as client:
        assert probe(client, "Gemini", settings).startswith("DILEWATI")
        settings.gemini_api_key = Settings(
            _env_file=None, gemini_api_key="secret-demo"
        ).gemini_api_key
        assert "secret-demo" not in repr(settings)
        assert probe(client, "Gemini", settings) == "GAGAL (HTTP 429)"


def test_invalid_port():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, port=99999)
