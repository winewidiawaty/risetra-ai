import json
from uuid import uuid4

import httpx
import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.api import create_app
from app.core.config import Settings
from app.orchestrator.planner import GAP, READ, SCOUT, WRITE
from app.schemas.agent import SourceRef
from app.tools.papers import rank


@pytest.fixture
def client(tmp_path):
    with TestClient(
        create_app(
            Settings(
                _env_file=None,
                database_path=tmp_path / "db",
                gemini_api_key=None,
                openalex_api_key=None,
            )
        )
    ) as c:
        yield c


def pdf(i):
    with pymupdf.open() as doc:
        doc.new_page().insert_text(
            (50, 50),
            f"Study {i}\n10.1234/test{i}\nThe survey method included 25 participants.",
        )
        doc.new_page().insert_text(
            (50, 50), "Results showed more participants completed the course."
        )
        return doc.tobytes()


def send(c, **kw):
    return c.post(
        "/orchestrate", json={"execution": "live", "instruction": "Baca PDF", **kw}
    )


def test_pdf(client):
    sid = str(uuid4())
    url = f"/documents/{sid}"
    assert client.post(url, content=b"oops").status_code == 422
    ids = [client.post(url, content=pdf(1)).json()["document_id"]]
    assert send(client, document_ids=ids).status_code == 404
    d = send(client, document_ids=ids, session_id=sid).json()
    assert d["status"] == "completed" and d["plan"] == [[READ]]
    assert "pages" not in d["papers"][0]
    assert "hlm. 2" in str(d["papers"][0]["evidence"])


def test_dedup():
    p = SourceRef(title="Research on AI", year=2024, doi="10.1234/test")
    assert list(
        rank(
            [
                p,
                p.model_copy(update={"title": "AI study"}),
                p.model_copy(update={"doi": None}),
            ],
            "AI",
            (2023, 2024),
        )
    ) == [p]
    assert not list(rank([p], "AI", (2019, 2020)))


@pytest.fixture
def mockcross(monkeypatch):
    async def get(self, url, **kwargs):
        i = url[-1]
        return httpx.Response(
            200,
            request=httpx.Request("GET", url),
            json={"message": {"DOI": f"10.1234/test{i}", "title": [f"Study {i}"]}},
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", get)


def test_direct(client, mockcross):
    for title, status in [
        ("", "doi_found"),
        ("Study 1", "metadata_match"),
        ("Wrong", "mismatch"),
    ]:
        d = send(
            client, instruction="Periksa DOI 10.1234/test1", expected_title=title
        ).json()
        assert d["papers"][0]["verification"] == status


def test_chain(client, mockcross, monkeypatch):
    calls = []

    async def post(self, url, headers, **kw):
        calls.append(headers["x-goog-api-key"])
        rows = (
            [{"id": 1, "summary": "Analisis"}]
            if "Ringkas" in str(kw)
            else [
                {"ids": [1, 2], "text": "Contoh sintesis"},
                {"ids": [9], "text": "JANGAN"},
            ]
        )
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": json.dumps(rows)}]}}]},
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    sid = str(uuid4())
    ids = [
        client.post(f"/documents/{sid}", content=pdf(i)).json()["document_id"]
        for i in [1, 2]
    ]
    args = dict(session_id=sid, mode="full", document_ids=ids)
    d = send(client, **args).json()
    assert d["status"] == "partial" and not calls
    d = send(client, **args, use_gemini=True, gemini_key="secret-token").json()
    assert d["status"] == "completed" and calls == ["secret-token"] * 3
    assert d["papers"][0]["analysis"] == "Analisis"
    assert "secret-token" not in str(d) and "JANGAN" not in str(d)
    for key in (WRITE, GAP):
        assert "[1] [2]" in d["results"][key]["message"]


def test_outage(client, monkeypatch):
    async def fail(*args, **kwargs):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx.AsyncClient, "get", fail)
    d = send(client, instruction="Cari paper tentang machine learning").json()
    assert d["status"] == "failed" and not d["papers"]
    assert "Crossref" in d["results"][SCOUT]["message"]


def test_heading_and_references():
    from app.agents.deep_reader import evidence
    from app.tools.documents import extract

    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((50, 50), "Copyright notice", fontsize=9)
        page.insert_text((50, 100), "Heading example", fontsize=17)
        page.insert_text(
            (50, 150),
            "The survey included thirty participants.\nReferences\n[1] Aims of the study by author.",
        )
        paper = extract(doc.tobytes())
    assert paper.title == "Heading example"
    assert "Aims" not in str(evidence(paper))
