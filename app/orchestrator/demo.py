import asyncio

from app.agents.base_agent import BaseAgent
from app.orchestrator.planner import AUDIT, GAP, READ, SCOUT, WRITE
from app.schemas.agent import AgentResponse, SourceRef


class DemoAgent(BaseAgent):
    """Simulasi kontrak. Tidak melakukan pencarian maupun validasi DOI nyata."""

    def __init__(self, name):
        self.id = name

    async def run(self, request):
        await asyncio.sleep(0.8)
        sources = request.sources
        if self.id == SCOUT:
            sources = tuple(
                SourceRef(title=f"Dokumen simulasi {i}") for i in ("A", "B", "C")
            )
        messages = {
            SCOUT: "Tiga dokumen contoh disiapkan.",
            AUDIT: "Pemeriksaan metadata disimulasikan.",
            READ: "Contoh metode untuk perbandingan: survei dan wawancara.",
            WRITE: "Contoh sintesis dari hasil pembacaan dan pemeriksaan.",
            GAP: "Contoh celah riset untuk menguji alur.",
        }
        return AgentResponse(
            trace_id=request.trace_id,
            agent_id=self.id,
            status="completed",
            sources=sources,
            message=messages[self.id],
        )
