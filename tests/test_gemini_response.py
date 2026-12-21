import asyncio

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.orchestrator.runtime import GeminiResponseError, gemini_call, gemini_json
from scripts.check_ready import probe


def test_reads_answer_parts_without_model_thoughts():
    response = httpx.Response(
        200,
        json={
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {
                        "parts": [
                            {"thought": True, "text": "draft"},
                            {"text": "["},
                            {"text": "]"},
                        ]
                    },
                }
            ]
        },
    )
    assert gemini_json(response) == []


def test_reports_truncated_response():
    response = httpx.Response(
        200, json={"candidates": [{"finishReason": "MAX_TOKENS"}]}
    )
    with pytest.raises(GeminiResponseError, match="batas token"):
        gemini_json(response)


def test_reads_openai_compatible_response_and_code_fence():
    response = httpx.Response(
        200,
        json={
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"content": '```json\n["gap_finder"]\n```'},
                }
            ]
        },
    )
    assert gemini_json(response) == ["gap_finder"]


def test_reports_truncated_openai_compatible_response():
    response = httpx.Response(
        200, json={"choices": [{"finish_reason": "length", "message": {"content": "["}}]}
    )
    with pytest.raises(GeminiResponseError, match="batas token"):
        gemini_json(response)


def test_gemini_call_uses_openai_compatible_endpoint():
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["goog"] = request.headers.get("x-goog-api-key")
        seen["body"] = request.content.decode()
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": '["review_writer"]'},
                    }
                ]
            },
        )

    body = {
        "systemInstruction": {"parts": [{"text": "Classify request."}]},
        "contents": [{"parts": [{"text": "Susun tinjauan"}]}],
        "generationConfig": {"temperature": 0, "responseSchema": {"type": "ARRAY"}},
    }

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await gemini_call(
                client,
                "gpt-4o-mini",
                SecretStr("sk-test-123"),
                body,
                base_url="https://example.test/v1/",
            )

    response = asyncio.run(run())
    assert seen["url"] == "https://example.test/v1/chat/completions"
    assert seen["auth"] == "Bearer sk-test-123"
    assert seen["goog"] is None
    assert "Classify request." in seen["body"]
    assert "Susun tinjauan" in seen["body"]
    import json

    sent = json.loads(seen["body"])
    assert sent["stream"] is True
    assert "responseSchema" not in sent
    assert gemini_json(response) == ["review_writer"]


def test_gemini_call_streams_sse_and_emits_progress():
    from app.orchestrator.runtime import current_agent, observer

    sse = "\n".join(
        [
            'data: {"choices":[{"delta":{"reasoning_content":"Let me compare..."}}]}',
            'data: {"choices":[{"delta":{"content":"```json\\n["}}]}',
            'data: {"choices":[{"delta":{"content":"\\"gap_finder\\"]\\n```"},"finish_reason":"stop"}]}',
            "data: [DONE]",
            "",
        ]
    ).encode("utf-8")

    def handler(request: httpx.Request):
        return httpx.Response(
            200,
            headers={"content-type": "text/event-stream; charset=utf-8"},
            content=sse,
        )

    events = []
    body = {
        "systemInstruction": {"parts": [{"text": "Analyze"}]},
        "contents": [{"parts": [{"text": "Compare"}]}],
        "generationConfig": {"temperature": 0},
    }

    async def run():
        obs = observer.set(events.append)
        ag = current_agent.set("gap_finder")
        try:
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(handler)
            ) as client:
                return await gemini_call(
                    client,
                    "deepseek-v4.1-flash",
                    SecretStr("sk-test-123"),
                    body,
                    base_url="https://example.test/v1",
                )
        finally:
            current_agent.reset(ag)
            observer.reset(obs)

    response = asyncio.run(run())
    assert gemini_json(response) == ["gap_finder"]
    phases = [e["message"] for e in events if e["kind"] == "progress"]
    assert any("Menghubungi deepseek-v4.1-flash" in m for m in phases)
    assert any("Sedang berpikir" in m for m in phases)
    assert any("Menyusun jawaban" in m for m in phases)
    assert all(e["agent"] == "gap_finder" for e in events)


def test_job_note_updates_revision_without_polluting_events():
    from uuid import uuid4

    from app.jobs import Job

    job = Job(uuid4())
    job.emit({"kind": "agent", "agent": "review_writer", "state": "running"})
    count_before = len(job.events)
    rev_before = job.revision
    job.emit({"kind": "note", "agent": "review_writer", "message": "Sedang berpikir…"})
    assert len(job.events) == count_before
    assert job.revision == rev_before + 1
    assert job.notes["review_writer"] == "Sedang berpikir…"
    job.emit({"kind": "agent", "agent": "review_writer", "state": "completed"})
    assert "review_writer" not in job.notes


def test_check_ready_probe_openai_compatible():
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={"data": [{"id": "model-a"}]})

    settings = Settings(
        _env_file=None,
        gemini_api_key="sk-test-123",
        gemini_base_url="https://example.test/v1/",
        gemini_model="openai/model-a",
    )
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert probe(client, "Gemini", settings) == "OK"
    assert seen["url"] == "https://example.test/v1/models"
    assert seen["auth"] == "Bearer sk-test-123"
