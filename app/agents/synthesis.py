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
            # Allow verified arXiv preprints without DOI if metadata matched.
            unique_refs = {
                (p.doi.lower() if p.doi else str(p.url or p.title))
                for p in valid.values()
            }
            if len(unique_refs) < self.minimum:
                return reply(
                    req,
                    f"Perlu minimal {self.minimum} sumber berbeda dengan metadata cocok dan bukti teks.",
                    status="failed",
                )
        sources_payload = [
            {
                "id": i,
                "judul": p.title,
                "penulis": list(p.authors[:5]),
                "tahun": p.year,
                "venue": p.venue,
                "sitasi": p.cited_by,
                "tingkat_bukti": "PDF penuh"
                if any("hlm. " in e for e in p.evidence)
                else "Abstrak",
                "ringkasan": p.analysis,
                "bukti": list(p.evidence),
            }
            for i, p in valid.items()
        ]
        full_pdf = sum(s["tingkat_bukti"] == "PDF penuh" for s in sources_payload)
        abs_only = len(sources_payload) - full_pdf
        data = {
            "instruksi_pengguna": req.instruction,
            "sumber": sources_payload,
        }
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
            unique_ids = list(dict.fromkeys(ids))
            unique_refs = {
                (valid[i].doi.lower() if valid[i].doi else str(valid[i].url or valid[i].title))
                for i in unique_ids
            }
            if len(unique_refs) < self.minimum:
                continue
            if not isinstance(text, str) or not text.strip():
                continue
            cleaned = text.strip()[:2500]
            # Strip raw URLs/DOIs to avoid unverified fabricated links in prose.
            if re.search(r"https?://|10\.\d{4,9}/", cleaned):
                continue
            # Reject prose citing numbers outside the validated ids list.
            cited_in_text = {int(m) for m in re.findall(r"\[(\d+)\]", cleaned)}
            if cited_in_text - set(valid):
                continue
            missing_tags = [i for i in unique_ids if i not in cited_in_text]
            suffix = (
                " " + " ".join(f"[{i}]" for i in missing_tags) if missing_tags else ""
            )
            line = cleaned + suffix
            if len(line) + sum(map(len, lines)) < 14000:
                lines.append(line)
        if not lines:
            return reply(
                req, "Respons tanpa rujukan yang memenuhi syarat.", status="failed"
            )
        grounding = (
            f"_Tingkat bukti sumber: {full_pdf} PDF penuh, {abs_only} abstrak saja._"
        )
        return reply(req, self.heading + "\n\n" + grounding + "\n\n" + "\n\n".join(lines))


class ReviewWriter(Synthesis):
    id = "review_writer"
    minimum = 1
    heading = "Tinjauan berdasarkan cuplikan sumber terverifikasi"
    prompt = (
        "Tulis tinjauan pustaka mendalam yang relevan dengan instruksi_pengguna. "
        "Bandingkan metode, dataset, metrik/hasil, serta keterbatasan antar sumber. "
        "Sertakan satu butir tabel perbandingan ringkas berformat teks/Markdown (Kolom: Sumber | Tahun | Metode | Dataset | Hasil/Batasan) "
        "dan tutup dengan sintesis tren penelitian. "
        "Batasi klaim pada ringkasan/bukti sumber. Untuk tiap butir isi ids dengan nomor sumber pendukung."
    )


class GapFinder(Synthesis):
    id = "gap_finder"
    minimum = 2
    heading = "Analisis celah riset dan rekomendasi berdasarkan kumpulan sumber ini"
    prompt = (
        "Analisis keterbatasan dan bandingkan minimal dua sumber per butir berdasarkan instruksi_pengguna. "
        "Jelaskan bukti, ketidakpastian, dan pertanyaan riset. "
        "Jika pengguna sedang mencari ide topik/judul/tesis/skripsi, sertakan 3-5 butir rekomendasi judul konkret "
        "(Judul, Celah yang dijawab, Kebaruan/Novelty, Usulan metode & dataset). "
        "Batasi simpulan pada sumber yang diberikan. Isi ids dengan minimal dua nomor sumber pendukung per butir."
    )
