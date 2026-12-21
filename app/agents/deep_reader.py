import re

from app.agents.base_agent import BaseAgent
from app.agents.common import reply
from app.orchestrator.runtime import lookup
from app.tools.documents import from_arxiv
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
                sentences.append((label, sentence[:700]))
        if len(section) > 1:
            break
    quotes = []
    for title, pattern in [
        ("Tujuan", r"\b(aims?|objectives?|purpose|propose[sd]?|tujuan|bertujuan)\b"),
        (
            "Metode",
            r"method|metod|architecture|arsitektur|model|framework|algorithm|survey|survei|experiment|interview|wawancara",
        ),
        (
            "Dataset",
            r"\b(dataset|corpus|benchmark|sample|sampel|images?|participants?|data)\b",
        ),
        (
            "Temuan",
            r"\b(found|results?|findings?|outperform|achiev\w+|accuracy|f1|precision|recall|map|hasil|shows?|showed|menunjukkan)\b",
        ),
        (
            "Batasan",
            r"limitation|keterbatasan|future work|further research|challenge|tantangan|drawback|however",
        ),
    ]:
        matches = [
            (loc, s) for loc, s in sentences if re.search(pattern, s, re.I)
        ][:2]
        for loc, s in matches:
            entry = f"{title} · {loc} · {s}"
            if entry not in quotes:
                quotes.append(entry)
    return tuple(quotes or [f"{loc} · {sentence}" for loc, sentence in sentences[:3]])


def _format_summary(row):
    parts = []
    for key, label in [
        ("tujuan", "Tujuan"),
        ("metode", "Metode"),
        ("dataset", "Dataset"),
        ("hasil", "Hasil/Metrik"),
        ("batasan", "Batasan"),
    ]:
        val = row.get(key)
        if isinstance(val, str) and val.strip():
            parts.append(f"{label}: {val.strip()}")
    summary = row.get("summary")
    if isinstance(summary, str) and summary.strip():
        parts.append(summary.strip() if not parts else f"Ringkasan: {summary.strip()}")
    return "\n".join(parts)[:3000]


async def _enrich_arxiv_pdfs(sources, limit=2):
    out = list(sources)
    fetched = 0
    for idx, p in enumerate(out):
        if fetched >= limit or p.pages:
            continue
        match = re.search(
            r"arxiv\.org/(?:abs|pdf)/(\d{4}\.\d{4,5}(?:v\d+)?)", str(p.url or "")
        )
        if not match:
            continue
        identifier = match[1]
        memo, key, cached = lookup("ArXivPDF", identifier)
        if cached:
            out[idx] = p.model_copy(update={"pages": cached})
            fetched += 1
            continue
        try:
            pdf_src = await from_arxiv(identifier)
            if pdf_src.pages:
                if memo:
                    memo.put(key, pdf_src.pages)
                out[idx] = p.model_copy(update={"pages": pdf_src.pages})
                fetched += 1
        except Exception:
            continue
    return out, fetched


class DeepReader(BaseAgent):
    id = "deep_reader"

    def __init__(self, settings):
        self.settings = settings

    async def run(self, req):
        sources, fetched_pdfs = await _enrich_arxiv_pdfs(req.sources)
        papers = [
            p.model_copy(update={"evidence": p.evidence or evidence(p), "analysis": ""})
            for p in sources
        ]
        data = [
            {
                "id": i,
                "judul": p.title,
                "tahun": p.year,
                "venue": p.venue,
                "bukti": p.evidence,
            }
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
        full_pdf = sum(any("hlm. " in e for e in p.evidence) for p in papers if p.evidence)
        abstract_only = len(data) - full_pdf
        msg = (
            f"Cuplikan lokal tersedia untuk {len(data)}/{len(papers)} sumber "
            f"(bukti: {full_pdf} PDF penuh, {abstract_only} abstrak)."
        )
        if fetched_pdfs:
            msg += f" PDF arXiv otomatis dibaca: {fetched_pdfs}."
        schema = {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "id": {"type": "INTEGER"},
                    "tujuan": {"type": "STRING"},
                    "metode": {"type": "STRING"},
                    "dataset": {"type": "STRING"},
                    "hasil": {"type": "STRING"},
                    "batasan": {"type": "STRING"},
                    "summary": {"type": "STRING"},
                },
                "required": ["id", "summary"],
            },
        }
        count = 0
        errors = []
        # Process in small batches so reasoning models respond faster and rarely drop items.
        for start in range(0, len(data), 4):
            batch = data[start : start + 4]
            try:
                rows = await generate(
                    self.settings,
                    "Ringkas tujuan, metode, dataset, hasil/metrik, dan batasan per id hanya jika didukung cuplikan. "
                    "Tulis field yang tidak disebut di cuplikan sebagai string kosong.",
                    batch,
                    schema,
                )
            except AIError as e:
                errors.append(str(e))
                continue
            for row in rows:
                i = row.get("id")
                formatted = _format_summary(row)
                if (
                    type(i) == int
                    and 1 <= i <= len(papers)
                    and papers[i - 1].evidence
                    and formatted
                ):
                    papers[i - 1] = papers[i - 1].model_copy(
                        update={"analysis": formatted}
                    )
                    count += 1
        msg += f" Ringkasan AI: {count}/{len(data)}."
        if errors:
            msg += f" {errors[0]}"
        return reply(req, msg, papers)
