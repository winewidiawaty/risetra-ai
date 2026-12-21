import re
from typing import Literal
from uuid import UUID, uuid4

import httpx
from pydantic import Field, PrivateAttr, SecretStr, TypeAdapter, model_validator

from app.orchestrator.runtime import (
    GeminiResponseError,
    gemini_call,
    gemini_http_message,
    gemini_json,
)
from app.schemas.agent import Contract, SourceRef, Text

SCOUT, AUDIT, READ, WRITE, GAP = AGENTS = (
    "literature_scout",
    "citation_auditor",
    "deep_reader",
    "review_writer",
    "gap_finder",
)
Agent = Literal[
    "literature_scout", "citation_auditor", "deep_reader", "review_writer", "gap_finder"
]


class Task(Contract):
    _library_sources: tuple[SourceRef, ...] = PrivateAttr(default=())
    topic: str = Field(default="", max_length=300)
    limit: int | None = Field(default=None, ge=1, le=20)
    document_ids: tuple[UUID, ...] = Field(default=(), max_length=5)
    doi: str | None = Field(
        default=None, pattern=r"^10\.\d{4,9}/[^\s]+$", max_length=250
    )
    expected_title: str = Field(default="", max_length=500)
    session_id: UUID = Field(default_factory=uuid4)
    instruction: Text
    mode: Literal["auto", "manual", "full"] = "auto"
    agent: Agent | None = None
    execution: Literal["plan", "demo", "live"] = "plan"
    use_gemini: bool = False
    gemini_key: SecretStr | None = Field(
        default=None, exclude=True, repr=False, max_length=256
    )
    follow_up: bool = False

    @model_validator(mode="after")
    def check_mode(self):
        if (self.mode == "manual") != (self.agent is not None):
            raise ValueError("Pilih satu agen hanya dalam mode manual")
        return self


PATTERNS = {
    AUDIT: r"doi|sitasi|referensi|verifik|validasi|citation|verify",
    READ: r"metod|method|baca|ringkas|banding|analisis|analyse|analyze|read|summari|extract|pdf|compare",
    WRITE: r"tinjauan|review|sintesis|synthesi|(kajian|studi|daftar) pustaka",
    GAP: r"\bgaps?\b|celah|kesenjangan",
    SCOUT: r"cari|temukan|telusuri|search|find|look up",
}


def route(text):
    lower = text.lower()
    if re.search("riset lengkap|full research", lower):
        return list(AGENTS)
    matches = [a for a, p in PATTERNS.items() if re.search(p, lower)]
    if not matches and re.search(r"paper|jurnal|artikel|penelitian|publikasi", lower):
        matches.append(SCOUT)
    return matches


def plan(targets, manual, reuse):
    if manual:
        return [targets]
    needed = set(targets)
    if needed & {WRITE, GAP}:
        needed.update((AUDIT, READ))
    if reuse and len(needed) > 1:
        needed.discard(SCOUT)
    if not reuse:
        needed.add(SCOUT)
    groups = [[SCOUT], [AUDIT, READ], [WRITE, GAP]]
    return [batch for group in groups if (batch := [a for a in group if a in needed])]


async def classify(task, settings):
    """Kunci hanya digunakan di luar state LangGraph."""
    key = task.gemini_key or settings.gemini_api_key
    if not key:
        return [], "Kunci Gemini belum diisi"
    body = {
        "systemInstruction": {
            "parts": [
                {
                    "text": "Classify research request. Return only a JSON array of requested agent IDs: "
                    + ", ".join(AGENTS)
                    + ". Use [] for unrelated input."
                }
            ]
        },
        "contents": [{"parts": [{"text": task.instruction}]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": {
                "type": "ARRAY",
                "items": {"type": "STRING", "enum": list(AGENTS)},
            },
        },
    }
    try:
        timeout = httpx.Timeout(10.0, read=settings.gemini_read_timeout)
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
            response = await gemini_call(
                client,
                settings.gemini_model,
                key,
                body,
                base_url=settings.gemini_base_url,
            )
        if response.status_code != 200:
            return [], gemini_http_message(response.status_code)
        targets = TypeAdapter(list[Agent]).validate_python(gemini_json(response))
        return list(
            dict.fromkeys(targets)
        ), "" if targets else "Tujuan belum dikenali Gemini"
    except GeminiResponseError as exc:
        return [], str(exc)
    except (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError):
        return [], "Koneksi atau respons Gemini bermasalah"
