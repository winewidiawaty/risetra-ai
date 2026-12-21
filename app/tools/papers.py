import asyncio
import html
import re
from difflib import SequenceMatcher
from urllib.parse import quote
from xml.etree import ElementTree as ET

import httpx

from app.schemas.agent import SourceRef

CROSS = "https://api.crossref.org/works"
OPEN = "https://api.openalex.org/works"
ARX = "https://export.arxiv.org/api/query"
errors = (
    httpx.HTTPError,
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    AttributeError,
    ET.ParseError,
)


def clean(s):
    return " ".join(html.unescape(re.sub("<[^>]*>", " ", s or "")).split())[:4000]


def norm(s):
    return re.sub(r"[\W_]+", "", s.casefold())


def cross(x):
    title = clean(x["title"][0])
    updates = x.get("update-to") or []
    retracted = title.lower().startswith("retracted:") or any(
        (u.get("type") or "").lower() == "retraction" for u in updates if isinstance(u, dict)
    )
    venues = x.get("container-title") or []
    cited = x.get("is-referenced-by-count")
    return SourceRef(
        origin="Crossref",
        title=title,
        doi=x["DOI"].lower(),
        url=x.get("URL"),
        year=x.get("published", {}).get("date-parts", [[None]])[0][0],
        authors=tuple(
            clean(a.get("given", "") + " " + a.get("family", a.get("name", "")))
            for a in x.get("author", [])[:20]
        ),
        abstract=clean(x.get("abstract")),
        venue=clean(venues[0]) if venues else "",
        cited_by=cited if isinstance(cited, int) else None,
        retracted=retracted,
    )


def alex(x):
    words = sorted(
        (i, w)
        for w, idx in (x.get("abstract_inverted_index") or {}).items()
        for i in idx
    )
    loc = x.get("primary_location") or {}
    source = loc.get("source") or {}
    cited = x.get("cited_by_count")
    return SourceRef(
        origin="OpenAlex",
        title=clean(x["title"]),
        doi=(x.get("doi") or "").lower().removeprefix("https://doi.org/") or None,
        url=x.get("doi") or x["id"],
        year=x.get("publication_year"),
        authors=tuple(
            a["author"]["display_name"] for a in x.get("authorships", [])[:20]
        ),
        abstract=clean(" ".join(w for i, w in words)),
        venue=clean(source.get("display_name")),
        cited_by=cited if isinstance(cited, int) else None,
        retracted=bool(x.get("is_retracted")),
    )


def arxiv(x):
    title = clean(x.findtext("{*}title"))
    if title.lower() == "error":
        raise ValueError()
    return SourceRef(
        origin="arXiv",
        title=title,
        doi=x.findtext("{*}doi"),
        year=int(x.findtext("{*}published")[:4]),
        url=x.findtext("{*}id").replace("http://", "https://"),
        authors=tuple(a.text for a in x.findall("{*}author/{*}name")[:20]),
        abstract=clean(x.findtext("{*}summary")),
        venue="arXiv preprint",
    )


async def search(client, q, n, key):
    async def fetch(url, params, parse):
        r = await client.get(url, params=params)
        r.raise_for_status()
        rows = (
            ET.fromstring(r.content).findall("{*}entry")
            if url == ARX
            else (r.json()["results"] if url == OPEN else r.json()["message"]["items"])
        )
        out = []
        for row in rows:
            try:
                out.append(parse(row))
            except errors:
                continue
        return out

    params = {"search": q, "per_page": n}
    if key:
        params["api_key"] = key.get_secret_value()
    groups = await asyncio.gather(
        fetch(OPEN, params, alex),
        fetch(CROSS, {"query": q, "rows": n}, cross),
        fetch(ARX, {"search_query": "all:" + q, "max_results": n}, arxiv),
        return_exceptions=True,
    )
    failed = [
        name
        for name, g in zip(("OpenAlex", "Crossref", "arXiv"), groups)
        if isinstance(g, Exception)
    ]
    return [p for g in groups if isinstance(g, list) for p in g], failed


STOPWORDS = {
    "dan", "yang", "di", "ke", "dari", "untuk", "ini", "itu", "atau", "dengan",
    "pada", "tentang", "mengenai", "terkait", "tema", "temanya", "tesis", "skripsi",
    "informatika", "s1", "s2", "judul", "judulnya", "bingung", "mencari", "cari",
    "carikan", "buat", "buatin", "saya", "tolong", "paper", "papers", "jurnal",
    "artikel", "penelitian", "the", "and", "for", "with", "of", "in", "on", "to",
    "an", "by", "from", "about", "find", "search",
}


def rank(papers, q, years):
    terms = {
        t
        for t in re.findall(r"\w+", q.lower())
        if len(t) > 1 and t not in STOPWORDS
    }

    def score(p):
        haystack = set(re.findall(r"\w+", (p.title + " " + p.abstract).lower()))
        overlap = len(terms & haystack)
        is_preprint = p.origin == "arXiv" and not p.doi
        return (
            not p.retracted,
            overlap,
            not is_preprint,
            bool(p.doi and p.abstract),
            bool(p.abstract),
            bool(p.doi),
            min(p.cited_by or 0, 5000),
            p.year or 0,
        )

    seen_dois = set()
    seen_titles = []
    for p in sorted(papers, key=score, reverse=True):
        if years and not (p.year and years[0] <= p.year <= years[1]):
            continue
        if terms and not score(p)[1]:
            continue
        ntitle = norm(p.title)
        doi = p.doi.lower() if p.doi else None
        if doi and doi in seen_dois:
            continue
        # Detect preprint vs published journal duplicates with slightly different titles.
        if any(
            (ntitle == st or (len(ntitle) >= 16 and len(st) >= 16 and SequenceMatcher(None, ntitle, st).ratio() >= 0.90))
            and (not p.year or not sy or abs(p.year - sy) <= 1)
            for st, sy in seen_titles
        ):
            continue
        if doi:
            seen_dois.add(doi)
        seen_titles.append((ntitle, p.year))
        yield p


async def verify_arxiv(client, p):
    match = re.search(
        r"arxiv\.org/(?:abs|pdf)/(\d{4}\.\d{4,5}(?:v\d+)?)", str(p.url or "")
    )
    if not match:
        return p.model_copy(
            update={"audit_note": "Tidak memiliki DOI maupun ID arXiv untuk diverifikasi."}
        )
    try:
        r = await client.get(ARX, params={"id_list": match[1]})
        r.raise_for_status()
        entry = ET.fromstring(r.content).find("{*}entry")
        if entry is None:
            return p.model_copy(
                update={"audit_note": f"ID arXiv {match[1]} tidak ditemukan."}
            )
        ref = arxiv(entry)
    except errors:
        return p.model_copy(
            update={"audit_note": "Gagal menghubungi arXiv saat memverifikasi preprint."}
        )
    ratio = SequenceMatcher(None, norm(p.title), norm(ref.title)).ratio()
    if ratio >= 0.90:
        return p.model_copy(
            update={
                "verification": "metadata_match",
                "title": ref.title,
                "year": ref.year or p.year,
                "authors": ref.authors or p.authors,
                "abstract": p.abstract or ref.abstract,
                "venue": ref.venue,
                "audit_note": f"Preprint terverifikasi di arXiv ({match[1]}, kemiripan judul {ratio:.0%}).",
            }
        )
    return p.model_copy(
        update={
            "verification": "mismatch",
            "audit_note": f"Judul berbeda dari catatan arXiv {match[1]} (kemiripan {ratio:.0%}).",
        }
    )


async def verify(client, p):
    if not p.doi:
        return await verify_arxiv(client, p)
    try:
        r = await client.get(CROSS + "/" + quote(p.doi, safe="/"))
        r.raise_for_status()
        ref = cross(r.json()["message"])
    except errors:
        return p.model_copy(
            update={"audit_note": f"Gagal memverifikasi DOI {p.doi} di Crossref."}
        )
    check = p.title if p.origin != "PDF" else " ".join(p.pages[:1])[:1800]
    ratio = SequenceMatcher(None, norm(check), norm(ref.title)).ratio()
    title_ok = norm(ref.title) in norm(check) if p.origin == "PDF" else ratio >= 0.94
    family = lambda a: set(re.findall(r"\w{3,}", a.lower()))
    authors_ok = (
        not p.authors
        or not ref.authors
        or bool(family(p.authors[0]) & family(ref.authors[0]))
    )
    year_ok = not p.year or not ref.year or abs(p.year - ref.year) <= 1
    same = authors_ok and ref.doi == p.doi.lower() and title_ok and year_ok
    retract_note = " PERINGATAN: paper ditandai ditarik (retracted)." if ref.retracted else ""
    if p.origin == "DOI" and p.title == p.doi and ref.doi == p.doi.lower():
        return ref.model_copy(
            update={
                "verification": "doi_found",
                "audit_note": f"DOI ditemukan di Crossref (tanpa judul pembanding).{retract_note}",
            }
        )
    if not same:
        reasons = []
        if not title_ok:
            reasons.append(f"judul berbeda (kemiripan {ratio:.0%})")
        if not authors_ok:
            reasons.append("penulis pertama berbeda")
        if not year_ok:
            reasons.append(f"tahun berbeda ({p.year} vs {ref.year})")
        if ref.doi != p.doi.lower():
            reasons.append("DOI tidak cocok")
        return p.model_copy(
            update={
                "verification": "mismatch",
                "retracted": ref.retracted,
                "audit_note": "Ketidakcocokan Crossref: "
                + ", ".join(reasons or ["metadata tidak sesuai"])
                + "."
                + retract_note,
            }
        )
    return p.model_copy(
        update={
            "verification": "metadata_match",
            "title": ref.title,
            "year": ref.year or p.year,
            "authors": ref.authors or p.authors,
            "url": ref.url or p.url,
            "abstract": p.abstract or ref.abstract,
            "venue": p.venue or ref.venue,
            "cited_by": ref.cited_by if ref.cited_by is not None else p.cited_by,
            "retracted": p.retracted or ref.retracted,
            "audit_note": f"Metadata cocok dengan Crossref.{retract_note}",
        }
    )
