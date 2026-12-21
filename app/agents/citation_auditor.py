import asyncio

import httpx

from app.agents.base_agent import BaseAgent
from app.agents.common import reply
from app.tools.papers import verify


class CitationAuditor(BaseAgent):
    id = "citation_auditor"

    async def run(self, req):
        if not req.sources:
            return reply(
                req, "Masukkan DOI atau gunakan sumber sebelumnya.", (), "failed"
            )
        async with httpx.AsyncClient(
            timeout=7, limits=httpx.Limits(max_connections=3)
        ) as c:
            rows = await asyncio.gather(*(verify(c, p) for p in req.sources))
        counts = [
            sum(p.verification == v for p in rows)
            for v in ("metadata_match", "doi_found", "mismatch", "unchecked")
        ]
        summary = (
            "Metadata cocok %d · DOI ditemukan %d · berbeda %d · belum terverifikasi %d"
            % tuple(counts)
        )
        notes = [
            f"[{i}] {p.title[:80]} — {p.audit_note}"
            for i, p in enumerate(rows, 1)
            if p.retracted or p.verification in ("mismatch", "unchecked") and p.audit_note
        ]
        if notes:
            summary += "\n\nCatatan pemeriksaan:\n" + "\n".join(notes)
        return reply(req, summary, rows)
