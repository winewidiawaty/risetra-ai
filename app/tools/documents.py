import re
from time import monotonic
from uuid import UUID, uuid4

import pymupdf
from fastapi import HTTPException, Request

from app.schemas.agent import SourceRef


def extract(data):
    if not data.startswith(b"%PDF-"):
        raise ValueError()
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        if doc.needs_pass or len(doc) > 150:
            raise ValueError()
        lines = [
            line["spans"]
            for block in doc[0].get_text("dict", flags=0)["blocks"]
            for line in block.get("lines", [])
        ]
        candidates = [
            (
                max(span["size"] for span in spans),
                "".join(span["text"] for span in spans).strip(),
            )
            for spans in lines
            if spans
        ]
        heading = max(
            (
                x
                for x in candidates
                if 6 <= len(x[1]) <= 300
                and not x[1].lower().startswith(("arxiv:", "copyright", "doi:"))
            ),
            key=lambda x: x[0],
            default=(0, ""),
        )[1]
        pages = tuple(page.get_text()[:8000].strip() for page in doc)
        if not any(pages):
            raise ValueError()
        doi = re.search(r"\b10\.\d{4,9}/[^\s<>]+", pages[0][:2000], re.I)
        return SourceRef(
            origin="PDF",
            title=doc.metadata.get("title", "").strip()[:300]
            or heading
            or next(p[:120] for p in pages if p),
            doi=doi[0].rstrip(".,;)") if doi else None,
            pages=pages,
        )


class Documents:
    def __init__(self):
        self.items = {}

    def expire(self):
        self.items = {k: v for k, v in self.items.items() if v[0] > monotonic()}

    async def upload(self, session_id: UUID, request: Request):
        self.expire()
        if len(self.items) >= 20:
            raise HTTPException(429, "Penyimpanan sementara penuh")
        data = bytearray()
        async for chunk in request.stream():
            if len(chunk) + len(data) > 10 * 1024**2:
                raise HTTPException(413, "Batas 10 MB per PDF")
            data.extend(chunk)
        return self.add(session_id, data)

    def add(self, session_id, data):
        self.expire()
        if len(self.items) >= 20 or len(data) > 10 * 1024**2:
            raise HTTPException(413, "Batas ukuran atau jumlah PDF terlampaui.")
        try:
            source = extract(bytes(data))
        except Exception:
            raise HTTPException(
                422, "Gunakan PDF teks tanpa sandi, maksimal 150 halaman."
            )
        uid = uuid4()
        self.items[session_id, uid] = (monotonic() + 1800, source)
        return {"document_id": uid, "title": source.title, "pages": len(source.pages)}

    def get(self, t):
        self.expire()
        try:
            return tuple(self.items[t.session_id, i][1] for i in t.document_ids)
        except KeyError:
            raise HTTPException(404, "Dokumen tidak ditemukan dalam sesi ini")


async def from_arxiv(identifier):
    import httpx

    if not re.fullmatch(r"\d{4}\.\d{4,5}(?:v\d+)?", identifier):
        raise HTTPException(422, "ID arXiv tidak sesuai.")
    try:
        async with httpx.AsyncClient(follow_redirects=False, timeout=15) as client:
            url = f"https://arxiv.org/pdf/{identifier}"
            async with client.stream("GET", url) as response:
                response.raise_for_status()
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > 10 * 1024**2:
                        raise ValueError()
            return extract(bytes(data)).model_copy(
                update={"url": SourceRef(title="arXiv", url=url).url}
            )
    except Exception:
        raise HTTPException(422, "PDF arXiv tidak dapat dibaca. Coba unggah PDF lokal.")
