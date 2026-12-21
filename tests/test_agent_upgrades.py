import asyncio
import json
from uuid import uuid4

import httpx

from app.agents.deep_reader import DeepReader, _format_summary, evidence
from app.agents.literature_scout import query
from app.agents.synthesis import GapFinder, ReviewWriter
from app.core.config import Settings
from app.orchestrator.planner import Task
from app.schemas.agent import AgentRequest, SourceRef
from app.tools.papers import rank, verify


def _settings():
    return Settings(_env_file=None, gemini_api_key="sk-test", gemini_base_url="https://example.test/v1")


def test_scout_query_strips_conversational_stopwords():
    t = Task(
        instruction="terkait temanya itu computer vision untuk tesis s2 informatika bingung mencari judulnya"
    )
    q, n, years = query(t)
    assert q == "computer vision"
    assert n == 5 and years is None


def test_rank_prefers_non_retracted_and_higher_citations():
    low = SourceRef(title="Computer Vision Survey", abstract="vision method", cited_by=5, year=2024, doi="10.1/a")
    high = SourceRef(title="Computer Vision Benchmark", abstract="vision dataset", cited_by=400, year=2024, doi="10.1/b")
    retracted = SourceRef(title="Computer Vision Study", abstract="vision results", cited_by=900, year=2025, doi="10.1/c", retracted=True)
    ranked = list(rank([low, retracted, high], "computer vision", None))
    assert [p.doi for p in ranked] == ["10.1/b", "10.1/a", "10.1/c"]


def test_verify_arxiv_without_doi():
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<feed xmlns="http://www.w3.org/2005/Atom">'
        "<entry>"
        "<id>http://arxiv.org/abs/1706.03762v1</id>"
        "<published>2017-06-12T17:57:34Z</published>"
        "<title>Attention Is All You Need</title>"
        "<summary>We propose the Transformer architecture.</summary>"
        "<author><name>Ashish Vaswani</name></author>"
        "</entry></feed>"
    )
    paper = SourceRef(
        origin="arXiv",
        title="Attention Is All You Need",
        url="https://arxiv.org/abs/1706.03762",
        year=2017,
    )

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, content=xml))
        ) as c:
            return await verify(c, paper)

    verified = asyncio.run(run())
    assert verified.verification == "metadata_match"
    assert "arXiv" in verified.audit_note


def test_deep_reader_structured_evidence_and_batching():
    p = SourceRef(
        title="Vision Net",
        abstract=(
            "We propose a lightweight transformer for defect detection. "
            "Our method uses a multi-scale attention architecture. "
            "Evaluated on the MVTec dataset with 5000 images. "
            "Results achieved 98.5% accuracy and outperformed CNN baselines. "
            "A key limitation is sensitivity to extreme lighting changes."
        ),
    )
    ev = evidence(p)
    joined = "\n".join(ev)
    assert "Dataset" in joined and "Metode" in joined and "Temuan" in joined and "Batasan" in joined
    formatted = _format_summary(
        {"tujuan": "Deteksi cacat", "metode": "Transformer", "dataset": "MVTec", "summary": "Bagus"}
    )
    assert "Tujuan: Deteksi cacat" in formatted and "Dataset: MVTec" in formatted


def test_deep_reader_batches_more_than_four_papers(monkeypatch):
    from app.agents.common import task

    seen_sizes = []

    async def fake_generate(settings, prompt, data, schema):
        seen_sizes.append(len(data))
        return [{"id": item["id"], "summary": f"Ringkasan {item['id']}"} for item in data]

    monkeypatch.setattr("app.agents.deep_reader.generate", fake_generate)
    papers = tuple(
        SourceRef(title=f"Paper {i}", abstract="The proposed method achieved strong results on benchmark data.")
        for i in range(6)
    )
    req = AgentRequest(
        session_id=uuid4(),
        agent_id="deep_reader",
        instruction="Baca",
        sources=papers,
    )
    tok = task.set(Task(instruction="Baca", execution="live", use_gemini=True, gemini_key="sk-test"))
    try:
        res = asyncio.run(DeepReader(_settings()).run(req))
    finally:
        task.reset(tok)
    assert seen_sizes == [4, 2]
    assert "Ringkasan AI: 6/6." in res.message


def test_synthesis_passes_instruction_and_allows_inline_citations(monkeypatch):
    seen_payload = {}

    async def fake_generate(settings, prompt, data, schema):
        seen_payload.update(data)
        return [
            {"ids": [1, 2], "text": "Pendekatan [1] lebih akurat dibanding [2] pada dataset kecil."},
            {"ids": [1, 2], "text": "Jangan lolos [9] karena rujukan palsu."},
            {"ids": [1, 2], "text": "Rekomendasi judul tanpa marker inline."},
        ]

    monkeypatch.setattr("app.agents.synthesis.generate", fake_generate)
    papers = (
        SourceRef(title="Paper A", doi="10.1/a", verification="metadata_match", evidence=("Metode · abstrak · A",), venue="CVPR", cited_by=120),
        SourceRef(title="Paper B", doi="10.1/b", verification="metadata_match", evidence=("Metode · abstrak · B",), venue="ICCV", cited_by=80),
    )
    req = AgentRequest(
        session_id=uuid4(),
        agent_id="gap_finder",
        instruction="cari judul tesis s2 computer vision",
        sources=papers,
    )
    res = asyncio.run(GapFinder(_settings()).run(req))
    assert seen_payload["instruksi_pengguna"] == "cari judul tesis s2 computer vision"
    assert seen_payload["sumber"][0]["venue"] == "CVPR"
    assert seen_payload["sumber"][0]["sitasi"] == 120
    assert "Pendekatan [1] lebih akurat dibanding [2]" in res.message
    assert "Jangan lolos" not in res.message
    assert "Rekomendasi judul tanpa marker inline. [1] [2]" in res.message
    # ReviewWriter also accepts verified arXiv without DOI.
    arxiv_only = (
        SourceRef(title="Arxiv A", url="https://arxiv.org/abs/2401.00001", verification="metadata_match", evidence=("Metode · abstrak · A",)),
    )
    rw_req = req.model_copy(update={"agent_id": "review_writer", "sources": arxiv_only})
    async def fake_rw(settings, prompt, data, schema):
        return [{"ids": [1], "text": "Sintesis preprint terverifikasi."}]
    monkeypatch.setattr("app.agents.synthesis.generate", fake_rw)
    rw_res = asyncio.run(ReviewWriter(_settings()).run(rw_req))
    assert rw_res.status == "completed" and "[1]" in rw_res.message


def test_unwrap_list_handles_wrapped_objects():
    from app.orchestrator.runtime import unwrap_list

    assert unwrap_list([{"id": 1}]) == [{"id": 1}]
    assert unwrap_list({"results": [{"id": 2}]}) == [{"id": 2}]
    assert unwrap_list({"data": [{"id": 3}]}) == [{"id": 3}]
    assert unwrap_list({"custom_key": [{"id": 4}]}) == [{"id": 4}]
    assert unwrap_list({"a": 1, "b": 2}) == {"a": 1, "b": 2}


def test_report_markdown_preserves_table_and_citations():
    from app.report import apa, bibtex, ieee, markdown

    paper = {
        "title": "Deep Vision Survey",
        "authors": ["Jane Doe", "John Smith"],
        "year": 2024,
        "origin": "OpenAlex",
        "verification": "metadata_match",
        "venue": "CVPR",
        "cited_by": 150,
        "doi": "10.1234/vision",
        "url": "https://doi.org/10.1234/vision",
        "audit_note": "Metadata cocok dengan Crossref.",
        "analysis": "Tujuan: survei",
        "evidence": ["Metode · abstrak · transformer"],
    }
    row = {
        "execution": "live",
        "created": "2026-12-21",
        "status": "completed",
        "instruction": "Survei vision",
        "result": {
            "results": {
                "review_writer": {
                    "status": "completed",
                    "message": "| Sumber | Tahun |\n| --- | --- |\n| [1] | 2024 |",
                }
            },
            "papers": [paper],
        },
    }
    md = markdown(row)
    assert "| Sumber | Tahun |" in md
    assert "```bibtex" in md
    assert "@article{" in bibtex([paper])
    assert "Jane Doe, John Smith (2024)." in apa(paper)
    assert "[1] Jane Doe, John Smith" in ieee(paper, 1)


def test_scout_limit_allows_twenty():
    t = Task(instruction="Cari 20 paper tentang computer vision", limit=20)
    q, n, _ = query(t)
    assert n == 20 and q == "computer vision"


def test_deep_reader_auto_enriches_arxiv_pdf(monkeypatch):
    from app.agents.deep_reader import _enrich_arxiv_pdfs

    async def fake_from_arxiv(identifier):
        assert identifier == "2401.00001"
        return SourceRef(title="Paper", pages=("Page 1 method uses ViT.", "Page 2 results 95% accuracy."))

    monkeypatch.setattr("app.agents.deep_reader.from_arxiv", fake_from_arxiv)
    src = [
        SourceRef(title="Paper", url="https://arxiv.org/abs/2401.00001", abstract="Short abstract"),
        SourceRef(title="Non-arXiv", url="https://example.com/p", abstract="Other"),
    ]
    out, fetched = asyncio.run(_enrich_arxiv_pdfs(src))
    assert fetched == 1
    assert len(out[0].pages) == 2
    assert not out[1].pages


def test_status_endpoint_returns_non_secret_diagnostics(tmp_path):
    from fastapi.testclient import TestClient

    from app.api import create_app

    cfg = Settings(
        _env_file=None,
        database_path=tmp_path / "db.sqlite",
        gemini_api_key="sk-super-secret",
        gemini_base_url="https://example.test/v1",
        gemini_model="deepseek-v4.1-flash",
        gemini_fallback_model="gpt-5.6-luna",
    )
    with TestClient(create_app(cfg)) as client:
        res = client.get("/status")
    assert res.status_code == 200
    body = res.json()
    assert body["ai_provider"] == "openai_compatible"
    assert body["ai_model"] == "deepseek-v4.1-flash"
    assert body["fallback_model"] == "gpt-5.6-luna"
    assert body["ai_key_configured"] is True
    assert "sk-super-secret" not in res.text


def test_rank_dedups_preprint_and_prefers_journal_version():
    preprint = SourceRef(
        origin="arXiv",
        title="Lightweight Vision Transformer for Defect Detection",
        abstract="vision transformer defect detection",
        year=2024,
        url="https://arxiv.org/abs/2401.12345",
    )
    journal = SourceRef(
        origin="OpenAlex",
        title="Lightweight Vision Transformer for Defect Detection!",
        abstract="vision transformer defect detection",
        doi="10.1000/j.vision.2024",
        year=2024,
        cited_by=45,
        venue="IEEE TIP",
    )
    ranked = list(rank([preprint, journal], "vision transformer defect", None))
    assert len(ranked) == 1
    assert ranked[0].doi == "10.1000/j.vision.2024"


def test_gemini_call_retries_429_and_switches_to_fallback(monkeypatch):
    from pydantic import SecretStr

    from app.orchestrator.runtime import gemini_call

    models_seen = []

    async def no_sleep(_):
        return None

    monkeypatch.setattr("app.orchestrator.runtime.asyncio.sleep", no_sleep)

    def handler(request: httpx.Request):
        payload = json.loads(request.content.decode())
        models_seen.append(payload["model"])
        if payload["model"] == "primary":
            return httpx.Response(429, headers={"retry-after": "1"}, json={"error": "rate"})
        return httpx.Response(
            200,
            json={"choices": [{"finish_reason": "stop", "message": {"content": '["ok"]'}}]},
        )

    body = {"contents": [{"parts": [{"text": "Hi"}]}]}

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await gemini_call(
                client,
                "primary",
                SecretStr("sk-test"),
                body,
                base_url="https://example.test/v1",
                retry_429=True,
                fallback_model="backup",
            )

    resp = asyncio.run(run())
    assert resp.status_code == 200
    assert models_seen == ["primary", "primary", "backup"]


def test_stream_openai_captures_usage_and_job_accumulates():
    from pydantic import SecretStr

    from app.jobs import Job
    from app.orchestrator.runtime import current_agent, gemini_call, observer

    sse = "\n".join(
        [
            'data: {"choices":[{"delta":{"content":"[]"},"finish_reason":"stop"}]}',
            'data: {"choices":[],"usage":{"prompt_tokens":100,"completion_tokens":20,"total_tokens":120}}',
            "data: [DONE]",
            "",
        ]
    ).encode("utf-8")

    job = Job(uuid4())

    async def run():
        obs = observer.set(job.emit)
        ag = current_agent.set("review_writer")
        try:
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(
                    lambda req: httpx.Response(
                        200,
                        headers={"content-type": "text/event-stream"},
                        content=sse,
                    )
                )
            ) as client:
                await gemini_call(
                    client,
                    "deepseek-v4.1-flash",
                    SecretStr("sk-test"),
                    {"contents": [{"parts": [{"text": "x"}]}]},
                    base_url="https://example.test/v1",
                )
        finally:
            current_agent.reset(ag)
            observer.reset(obs)

    asyncio.run(run())
    assert job.usage["review_writer"]["total_tokens"] == 120
    assert job.usage["review_writer"]["calls"] == 1


def test_synthesis_reports_evidence_strength(monkeypatch):
    seen = {}

    async def fake_generate(settings, prompt, data, schema):
        seen.update(data)
        return [{"ids": [1, 2], "text": "Perbandingan berbasis sumber."}]

    monkeypatch.setattr("app.agents.synthesis.generate", fake_generate)
    papers = (
        SourceRef(title="PDF Paper", doi="10.1/p", verification="metadata_match", evidence=("Metode · hlm. 3 · CNN",)),
        SourceRef(title="Abs Paper", doi="10.1/a", verification="metadata_match", evidence=("Metode · abstrak · ViT",)),
    )
    req = AgentRequest(session_id=uuid4(), agent_id="gap_finder", instruction="gap", sources=papers)
    res = asyncio.run(GapFinder(_settings()).run(req))
    levels = [s["tingkat_bukti"] for s in seen["sumber"]]
    assert levels == ["PDF penuh", "Abstrak"]
    assert "1 PDF penuh, 1 abstrak saja" in res.message


def test_sqlite_wal_mode_and_latest_sources_recovery(tmp_path):
    from app.database.store import History, Store
    from app.jobs import Jobs
    from app.orchestrator.registry import AgentRegistry
    from app.orchestrator.supervisor import Supervisor

    store = Store(tmp_path / "wal.sqlite")
    with store.engine.connect() as conn:
        mode = conn.exec_driver_sql("PRAGMA journal_mode").scalar()
    assert mode.lower() == "wal"

    history = History(store)
    sid, jid = uuid4(), uuid4()
    history.begin(jid, Task(session_id=sid, execution="live", instruction="Cari paper"))
    history.finish(
        jid,
        {
            "status": "completed",
            "papers": [{"title": "Saved Paper", "doi": "10.1/saved", "origin": "OpenAlex"}],
        },
    )
    sup = Supervisor(AgentRegistry(), _settings())
    Jobs(sup, store)
    # Simulate empty RAM after restart: supervisor restores from SQLite.
    restored = sup.restore_sources(sid, "live")
    assert len(restored) == 1 and restored[0].title == "Saved Paper"
    store.engine.dispose()


def test_deep_reader_caches_arxiv_pdf(monkeypatch):
    from app.agents.deep_reader import _enrich_arxiv_pdfs
    from app.orchestrator.runtime import Memo, cache_scope

    calls = 0

    async def fake_from_arxiv(identifier):
        nonlocal calls
        calls += 1
        return SourceRef(title="Paper", pages=("Method CNN.", "Results 99%."))

    monkeypatch.setattr("app.agents.deep_reader.from_arxiv", fake_from_arxiv)
    memo = Memo()
    tok = cache_scope.set((memo, uuid4(), "live"))
    try:
        src = [SourceRef(title="Paper", url="https://arxiv.org/abs/2402.00001")]
        out1, f1 = asyncio.run(_enrich_arxiv_pdfs(src))
        out2, f2 = asyncio.run(_enrich_arxiv_pdfs(src))
    finally:
        cache_scope.reset(tok)
    assert calls == 1 and f1 == 1 and f2 == 1
    assert out1[0].pages == out2[0].pages


def test_csv_matrix_exports_structured_fields_with_bom():
    from app.report import csv_matrix

    content = csv_matrix(
        [
            {
                "title": "Vision Defect Net",
                "authors": ["Alice", "Bob"],
                "year": 2025,
                "venue": "CVPR",
                "cited_by": 42,
                "verification": "metadata_match",
                "retracted": False,
                "doi": "10.1/vdn",
                "url": "https://doi.org/10.1/vdn",
                "evidence": ["Metode · hlm. 2 · ViT"],
                "analysis": "Tujuan: Deteksi cacat\nMetode: ViT\nDataset: MVTec\nHasil/Metrik: 98%\nBatasan: Pencahayaan",
                "audit_note": "Cocok",
            }
        ]
    )
    assert content.startswith("\ufeffNo,Judul,Penulis")
    assert "Vision Defect Net" in content
    assert "PDF penuh" in content
    assert "MVTec" in content
