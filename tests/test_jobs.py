import asyncio
import json
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.core.config import Settings
from app.orchestrator.demo import DemoAgent
from app.orchestrator.planner import Task


@pytest.fixture
def settings(tmp_path):
    return Settings(
        _env_file=None, gemini_api_key=None, database_path=tmp_path / "test.sqlite"
    )


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


def submit(c, sid, **overrides):
    payload = {
        "instruction": "Cari paper, analisis gap dan tinjauan",
        "execution": "demo",
        "session_id": sid,
    }
    r = c.post("/jobs", json=payload | overrides)
    assert r.status_code == 202, r.text
    return "/jobs/" + r.json()["id"]


def auth(sid):
    return {"X-Session-ID": sid}


def monitor(c, path, sid, start=0):
    r = c.get(path + "/events", headers=auth(sid) | {"Last-Event-ID": str(start)})
    assert r.headers["content-type"].startswith("text/event-stream")
    return [
        json.loads(line[6:])
        for line in r.text.splitlines()
        if line.startswith("data: ")
    ]


def test_stream_report_isolation(client):
    sid = str(uuid4())
    path = submit(client, sid, gemini_key="private-key")
    other = auth(str(uuid4()))
    for suffix in ("", "/events", "/report"):
        assert client.get(path + suffix, headers=other).status_code == 404
    assert client.post(path + "/cancel", headers=other).status_code == 404
    events = monitor(client, path, sid)
    assert events[0]["kind"] == "queued" and events[-1]["done"] == 5
    assert events[2:] == monitor(client, path, sid, 2)
    assert any(list(e["agents_state"].values()).count("running") == 2 for e in events)
    report = client.get(path + "/report", headers=auth(sid))
    assert "SIMULASI" in report.text and "Dokumen simulasi A" in report.text
    assert "attachment" in report.headers["content-disposition"]
    assert client.get("/history", headers=other).json() == []
    assert "private-key" not in client.get(path, headers=auth(sid)).text
    assert client.delete("/history", headers=auth(sid)).is_success
    assert client.get(path, headers=auth(sid)).status_code == 404


def test_restart(settings):
    sid = str(uuid4())
    with TestClient(create_app(settings)) as c:
        path = submit(c, sid, execution="plan", gemini_key="NOT-STORED")
        monitor(c, path, sid)
        c.app.state.jobs.history.begin(
            uuid4(), Task(session_id=sid, instruction="Interrupted")
        )
    assert b"NOT-STORED" not in settings.db_file.read_bytes()
    with TestClient(create_app(settings)) as c:
        assert c.get(path, headers=auth(sid)).json()["status"] == "planned"
        assert {
            row["status"] for row in c.get("/history", headers=auth(sid)).json()
        } == {"planned", "interrupted"}


def test_capacity_and_cancellation(client, monkeypatch):
    async def hold(*args):
        await asyncio.sleep(60)

    monkeypatch.setattr(DemoAgent, "run", hold)
    jobs = {str(uuid4()): None for _ in range(12)}
    for sid in jobs:
        jobs[sid] = submit(client, sid)

    def post(s):
        return client.post(
            "/jobs", json={"session_id": s, "instruction": "Cari paper"}
        ).status_code

    first = next(iter(jobs))
    assert post(first) == 409
    assert post(str(uuid4())) == 429
    assert client.delete("/history", headers=auth(first)).status_code == 409
    states = [j.events for j in client.app.state.jobs.active.values()]
    assert sum(any(e["kind"] == "running" for e in es) for es in states) == 3
    for sid, path in reversed(list(jobs.items())):
        assert client.post(path + "/cancel", headers=auth(sid)).status_code == 200
        assert monitor(client, path, sid)[-1]["status"] == "cancelled"
    assert post(first) == 202


def test_gemini_cache_retry(client, monkeypatch):
    attempts = []

    async def post(self, url, headers, json):
        attempts.append(1)
        if len(attempts) == 1:
            return httpx.Response(503)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": '["literature_scout"]'}]}}
                ]
            },
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)

    def call(sid, key):
        path = submit(client, sid, use_gemini=True, execution="plan", gemini_key=key)
        return [e["kind"] for e in monitor(client, path, sid)]

    sid = str(uuid4())
    assert "recovery" in call(sid, "example")
    assert "cache" in call(sid, "example")
    assert len(attempts) == 2
    assert "cache" not in call(str(uuid4()), "example")
    assert "cache" not in call(sid, "new")
    client.delete("/history", headers=auth(sid))
    assert "cache" not in call(sid, "new")


def test_cache_shared_state(client, monkeypatch):
    from app.agents import literature_scout
    from app.schemas.agent import SourceRef

    seen = []

    async def search(*args):
        seen.append(1)
        return [
            SourceRef(
                title="Machine Learning",
                abstract="We found that machine learning has many uses in education.",
            )
        ], []

    monkeypatch.setattr(literature_scout, "search", search)
    sid = str(uuid4())

    def run(instruction, follow_up=False):
        path = submit(
            client, sid, execution="live", instruction=instruction, follow_up=follow_up
        )
        monitor(client, path, sid)
        return client.get(path, headers=auth(sid)).json()

    run("Cari paper tentang machine learning")
    d = run("Cari paper tentang machine learning")
    assert len(seen) == 1 and any(e["kind"] == "cache" for e in d["activity"])
    d = run("Baca metode", True)
    assert d["reused_messages"] == 1 and d["papers"][0]["evidence"]
    client.delete("/history", headers=auth(sid))
    assert run("Baca metode", True)["status"] == "needs_context"
