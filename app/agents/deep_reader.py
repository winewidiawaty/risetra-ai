import re

from app.agents.base_agent import BaseAgent
from app.agents.common import reply
from app.tools.gemini import AIError, generate


def evidence(p):
    sentences = []
    for num, page in enumerate(p.pages or [p.abstract], 1):
        section = re.split(
            r"(?im)^\s*(?:references|bibliography|daftar pustaka)\s*$", page, maxsplit=1
        )
        page = " ".join(section[0].split())
        label = f"hlm. {num}" if p.pages else "abstrak"
        for sentence in re.split(r"(?<=[.!?])\s+", page):
            if len(sentence) > 25:
                sentences.append((label, sentence[:450]))
        if len(section) > 1:
            break
    quotes = []
    for title, pattern in [
        ("Tujuan", r"\b(aims?|objectives?|purpose|tujuan|bertujuan)\b"),
        (
            "Metode",
            r"method|metod|sample|sampel|dataset|survey|survei|experiment|interview|wawancara",
        ),
        ("Temuan", r"\b(found|results?|findings?|hasil|shows?|showed|menunjukkan)\b"),
        ("Batasan", r"limitation|keterbatasan|future work|further research"),
    ]:
        match = next(
            ((loc, s) for loc, s in sentences if re.search(pattern, s, re.I)), None
        )
        if match:
            quotes.append(f"{title} · {match[0]} · {match[1]}")
    return tuple(quotes or [f"{loc} · {sentence}" for loc, sentence in sentences[:2]])


class DeepReader(BaseAgent):
    id = "deep_reader"

    def __init__(self, settings):
        self.settings = settings

    async def run(self, req):
        papers = [
            p.model_copy(update={"evidence": p.evidence or evidence(p), "analysis": ""})
            for p in req.sources
        ]
        data = [
            {"id": i, "bukti": p.evidence}
            for i, p in enumerate(papers, 1)
            if p.evidence
        ]
        if not data:
            return reply(
                req,
                "Tidak ada teks yang dapat dibaca. Unggah PDF teks.",
                papers,
                "failed",
            )
        msg = f"Cuplikan lokal tersedia untuk {len(data)}/{len(papers)} sumber."
        try:
            rows = await generate(
                self.settings,
                "Ringkas tujuan, metode, temuan dan batasan per id hanya jika didukung cuplikan.",
                data,
                {
                    "type": "ARRAY",
                    "items": {
                        "type": "OBJECT",
                        "properties": {
                            "id": {"type": "INTEGER"},
                            "summary": {"type": "STRING"},
                        },
                        "required": ["id", "summary"],
                    },
                },
            )
            count = 0
            for row in rows:
                i = row.get("id")
                if (
                    type(i) == int
                    and 1 <= i <= len(papers)
                    and papers[i - 1].evidence
                    and isinstance(row.get("summary"), str)
                ):
                    papers[i - 1] = papers[i - 1].model_copy(
                        update={"analysis": row["summary"][:1500]}
                    )
                    count += 1
            msg += f" Ringkasan Gemini: {count}."
        except AIError as e:
            msg += f" {e}."
        return reply(req, msg, papers)
