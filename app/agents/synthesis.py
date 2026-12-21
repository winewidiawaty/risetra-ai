import re

from app.agents.base_agent import BaseAgent
from app.agents.common import reply
from app.tools.gemini import AIError, generate


class Synthesis(BaseAgent):
    def __init__(self, settings):
        self.settings = settings

    async def run(self, req):
        valid = {
            i: p
            for i, p in enumerate(req.sources, 1)
            if p.verification == "metadata_match" and p.evidence
        }
        if len({p.doi.lower() for p in valid.values() if p.doi}) < self.minimum:
            return reply(
                req,
                f"Perlu minimal {self.minimum} DOI berbeda dengan metadata cocok dan bukti teks.",
                status="failed",
            )
        data = [
            {"id": i, "judul": p.title, "bukti": p.evidence} for i, p in valid.items()
        ]
        try:
            rows = await generate(
                self.settings,
                self.prompt,
                data,
                {
                    "type": "ARRAY",
                    "items": {
                        "type": "OBJECT",
                        "properties": {
                            "text": {"type": "STRING"},
                            "ids": {"type": "ARRAY", "items": {"type": "INTEGER"}},
                        },
                        "required": ["ids", "text"],
                    },
                },
            )
        except AIError as e:
            return reply(req, str(e) + ". Sintesis belum tersedia.", status="failed")
        lines = []
        for row in rows:
            ids = row.get("ids")
            text = row.get("text")
            if (
                not isinstance(ids, list)
                or not ids
                or not all(type(i) == int and i in valid for i in ids)
            ):
                continue
            if len({valid[i].doi.lower() for i in ids}) < self.minimum:
                continue
            if (
                not isinstance(text, str)
                or not text.strip()
                or re.search(r"https?://|10\.\d{4,9}/|\[\d", text)
            ):
                continue
            line = (
                text.strip()[:800]
                + " "
                + " ".join(f"[{i}]" for i in dict.fromkeys(ids))
            )
            if len(line) + sum(map(len, lines)) < 3500:
                lines.append(line)
        if not lines:
            return reply(
                req, "Respons tanpa rujukan yang memenuhi syarat.", status="failed"
            )
        return reply(req, self.heading + "\n" + "\n\n".join(lines))


class ReviewWriter(Synthesis):
    id = "review_writer"
    minimum = 1
    heading = "Tinjauan berdasarkan cuplikan sumber terverifikasi"
    prompt = "Tulis tinjauan pustaka singkat. Bandingkan metode dan temuan. Untuk tiap paragraf isi ids dengan nomor sumber pendukung saja."


class GapFinder(Synthesis):
    id = "gap_finder"
    minimum = 2
    heading = "Potensi celah dalam kumpulan sumber ini"
    prompt = "Bandingkan keterbatasan minimal dua sumber per butir. Usulkan pertanyaan riset, jelaskan bukti dan ketidakpastian. Batasi simpulan pada cuplikan ini. Isi ids dengan minimal dua nomor sumber pendukung per butir."
