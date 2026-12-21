import httpx
import pytest

from app.orchestrator.runtime import GeminiResponseError, gemini_json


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
