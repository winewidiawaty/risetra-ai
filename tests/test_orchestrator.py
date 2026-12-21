import asyncio
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.core.config import Settings
from app.orchestrator.planner import AUDIT, GAP, READ, SCOUT, WRITE, Task
from app.orchestrator.registry import AgentRegistry
from app.orchestrator.supervisor import Supervisor
from app.schemas.agent import AgentResponse


@pytest.fixture
def settings(tmp_path):
    return Settings(
        _env_file=None, database_path=tmp_path / "test.sqlite", gemini_api_key=None
    )


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


def submit(c, text="Cari paper", **args):
    res = c.post("/orchestrate", json={"instruction": text, **args})
    assert res.status_code == 200
    return res.json()


def test_demo(client):
    assert client.get("/console").status_code == 200
    data = submit(
        client, "Cari paper, tinjauan pustaka dan analisis gap", execution="demo"
    )
    assert data["plan"] == [[SCOUT], [AUDIT, READ], [WRITE, GAP]]
    assert data["status"] == "completed" and len(data["results"]) == 5
    assert all(r["trace_id"] == data["trace_id"] for r in data["results"].values())
    assert client.get("/health").json()["ready"] == 5


def test_context(client):
    sid = submit(client, execution="demo")["session_id"]
    args = dict(execution="demo", follow_up=True)
    assert submit(client, "cari celah riset", session_id=sid, **args)["plan"] == [
        [AUDIT, READ],
        [GAP],
    ]
    assert submit(client, **args)["status"] == "needs_context"
    assert (
        submit(client, session_id=sid, execution="live", follow_up=True)["status"]
        == "needs_context"
    )


def test_modes(client):
    assert submit(client)["results"] == {}
    assert submit(client, "Cari paper", execution="live")["status"] == "failed"
    assert submit(client, mode="manual", agent=WRITE)["plan"] == [[WRITE]]
    assert submit(client, "halo")["status"] == "clarify"
    assert submit(client, mode="full")["plan"] == [[SCOUT], [AUDIT, READ], [WRITE, GAP]]
    assert (
        client.post(
            "/orchestrate", json={"mode": "manual", "instruction": "test"}
        ).status_code
        == 422
    )


@pytest.mark.parametrize(
    "code,answer,router",
    [
        (200, '["gap_finder"]', "gemini"),
        (429, "", "local"),
        (200, '["other"]', "local"),
    ],
)
def test_secret(client, monkeypatch, caplog, code, answer, router):
    key = "fake-private-token"
    calls = []

    async def post(self, url, headers, json):
        calls.append(headers["x-goog-api-key"])
        assert key not in str(json)
        return httpx.Response(
            code, json={"candidates": [{"content": {"parts": [{"text": answer}]}}]}
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    submit(client, gemini_key=key)
    assert not calls
    data = submit(client, gemini_key=key, use_gemini=True)
    assert data["router"] == router and calls == [key]
    assert key not in str(data) + caplog.text


def test_parallel_retry(settings, monkeypatch):
    sup = Supervisor(AgentRegistry(), settings)
    started = set()
    gate = asyncio.Event()
    original = sup.demo.execute
    calls = []

    async def run(req):
        calls.append(req.agent_id)
        if req.agent_id in (AUDIT, READ):
            started.add(req.agent_id)
            if len(started) == 2:
                gate.set()
            await asyncio.wait_for(gate.wait(), 1)
        if req.agent_id == AUDIT and calls.count(AUDIT) == 1:
            raise TimeoutError()
        if req.agent_id == WRITE:
            assert len(req.context) == 3 and len(req.sources) == 3
        return await original(req)

    monkeypatch.setattr(sup.demo, "execute", run)
    result = asyncio.run(sup.run(Task(instruction="review", execution="demo")))
    assert result["status"] == "completed" and result["retries"] == 1
    assert calls.count(READ) == 1 and calls.count(AUDIT) == 2


def test_empty(settings, monkeypatch):
    sup = Supervisor(AgentRegistry(), settings)
    contexts = []

    async def empty(req):
        contexts.append(req.context)
        return AgentResponse(
            trace_id=req.trace_id,
            agent_id=req.agent_id,
            status="completed",
            message="Kosong",
        )

    monkeypatch.setattr(sup.demo, "execute", empty)
    result = asyncio.run(sup.run(Task(instruction="gap", execution="demo")))
    assert result["status"] == "failed" and result["retries"] == 2
    assert len(set(contexts)) == 3 and list(result["results"]) == [SCOUT]


def test_busy(settings):
    sup = Supervisor(AgentRegistry(), settings)
    t = Task(instruction="search", execution="demo", session_id=uuid4())

    async def go():
        return await asyncio.gather(sup.run(t), sup.run(t))

    assert sorted(r["status"] for r in asyncio.run(go())) == ["busy", "completed"]
