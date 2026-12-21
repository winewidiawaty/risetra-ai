import re

import httpx

from app.agents.base_agent import BaseAgent
from app.agents.common import reply, task
from app.orchestrator.runtime import lookup
from app.tools.gemini import AIError, generate
from app.tools.papers import STOPWORDS, rank, search


def query(t):
    text = t.instruction.lower()
    count = re.search(r"\b(\d{1,2})\s*(paper|jurnal|artikel|publikasi)", text)
    n = t.limit or (max(1, min(20, int(count[1]))) if count else 5)
    years = [int(x) for x in re.findall(r"\b(?:19|20)\d{2}\b", text)]
    if t.topic.strip():
        return (
            t.topic.strip()[:300],
            n,
            (min(years), max(years)) if years else None,
        )
    topic = re.split(r"\b(?:tentang|mengenai|about|on)\b", text, maxsplit=1)[-1]
    topic = re.split(
        r",|;|\b(?:lalu|kemudian|tahun|dan bandingkan|dan analisis|dari tahun)\b", topic
    )[0]
    topic = re.sub(
        r"\b(?:cari(?:kan)?|saya|tolong|find|search|for|paper[s]?|jurnal|artikel|penelitian|\d{4}|\d{1,2}|di)\b",
        " ",
        topic,
    )
    cleaned = [w for w in topic.strip(" -–.").split() if w not in STOPWORDS]
    fallback = " ".join(topic.strip(" -–.").split())[:300]
    return (
        (" ".join(cleaned) or fallback)[:300],
        n,
        (min(years), max(years)) if years else None,
    )


async def optimize_query(settings, t, fallback):
    if t.topic.strip() or not t.use_gemini or not (t.gemini_key or settings.gemini_api_key):
        return fallback
    try:
        rows = await generate(
            settings,
            "Ekstrak satu kueri pencarian akademik bahasa Inggris yang singkat (2-6 kata) "
            "dari instruksi pengguna untuk mencari paper di OpenAlex/Crossref/arXiv. "
            "Hapus kata percakapan seperti bingung mencari judul, tesis S2, carikan paper.",
            {"instruksi": t.instruction},
            {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {"query": {"type": "STRING"}},
                    "required": ["query"],
                },
            },
        )
        candidate = (rows[0].get("query") or "").strip() if rows else ""
        if 2 <= len(candidate) <= 120:
            return candidate
    except AIError:
        pass
    return fallback


class LiteratureScout(BaseAgent):
    id = "literature_scout"

    def __init__(self, settings):
        self.settings = settings

    async def run(self, req):
        current = task.get()
        q, n, years = query(current)
        if not q:
            return reply(req, "Isi topik pencarian.", (), "failed")
        q = await optimize_query(self.settings, current, q)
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
        with_abs = sum(bool(p.abstract) for p in papers)
        with_cited = sum(p.cited_by is not None for p in papers)
        msg = (
            f"{len(papers)} dari target {n} paper untuk “{q}”"
            f" (abstrak: {with_abs}, data sitasi: {with_cited})."
        )
        if failed:
            msg += " Tidak terjangkau: " + ", ".join(failed)
        return reply(
            req,
            msg,
            papers,
            "completed" if papers else "failed",
            not papers and not req.context,
        )
