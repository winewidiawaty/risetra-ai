import re

import httpx

from app.agents.base_agent import BaseAgent
from app.agents.common import reply, task
from app.orchestrator.runtime import lookup
from app.tools.papers import rank, search


def query(t):
    text = t.instruction.lower()
    count = re.search(r"\b(\d{1,2})\s*(paper|jurnal|artikel|publikasi)", text)
    n = t.limit or (max(1, min(10, int(count[1]))) if count else 5)
    years = [int(x) for x in re.findall(r"\b(?:19|20)\d{2}\b", text)]
    topic = re.split(r"\b(?:tentang|mengenai|about|on)\b", text, maxsplit=1)[-1]
    topic = re.split(
        r",|;|\b(?:lalu|kemudian|tahun|dan bandingkan|dan analisis|dari tahun)\b", topic
    )[0]
    topic = re.sub(
        r"\b(?:cari(?:kan)?|saya|tolong|find|search|for|paper[s]?|jurnal|artikel|penelitian|\d{4}|\d{1,2}|di)\b",
        " ",
        topic,
    )
    return (
        t.topic.strip() or " ".join(topic.strip(" -–.").split())[:300],
        n,
        (min(years), max(years)) if years else None,
    )


class LiteratureScout(BaseAgent):
    id = "literature_scout"

    def __init__(self, settings):
        self.settings = settings

    async def run(self, req):
        q, n, years = query(task.get())
        if not q:
            return reply(req, "Isi topik pencarian.", (), "failed")
        if req.context:
            for a, b in {
                "pendidikan": "education",
                "kecerdasan buatan": "artificial intelligence",
                "kesehatan": "health",
                "pembelajaran": "learning",
                "energi": "energy",
            }.items():
                q = q.lower().replace(a, b)
        memo, key, cached = lookup("Literatur", q, n, years)
        if cached:
            rows, failed = cached
        else:
            async with httpx.AsyncClient(timeout=9) as c:
                rows, failed = await search(
                    c, q, 10 if years else n, self.settings.openalex_api_key
                )
            if memo and rows and not failed:
                memo.put(key, (rows, failed))
        papers = list(rank(rows, q, years))[:n]
        msg = f"{len(papers)} dari target {n} paper untuk “{q}”."
        if failed:
            msg += " Tidak terjangkau: " + ", ".join(failed)
        return reply(
            req,
            msg,
            papers,
            "completed" if papers else "failed",
            not papers and not req.context,
        )
