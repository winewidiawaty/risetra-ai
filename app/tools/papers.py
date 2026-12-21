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
    return SourceRef(
        origin="Crossref",
        title=clean(x["title"][0]),
        doi=x["DOI"].lower(),
        url=x.get("URL"),
        year=x.get("published", {}).get("date-parts", [[None]])[0][0],
        authors=tuple(
            clean(a.get("given", "") + " " + a.get("family", a.get("name", "")))
            for a in x.get("author", [])[:20]
        ),
        abstract=clean(x.get("abstract")),
    )


def alex(x):
    words = sorted(
        (i, w)
        for w, idx in (x.get("abstract_inverted_index") or {}).items()
        for i in idx
    )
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


def rank(papers, q, years):
    terms = {t for t in re.findall(r"\w+", q.lower()) if len(t) > 1}

    def score(p):
        overlap = len(
            terms & set(re.findall(r"\w+", (p.title + " " + p.abstract).lower()))
        )
        return (overlap, bool(p.doi and p.abstract), bool(p.abstract), bool(p.doi))

    seen = set()
    for p in sorted(papers, key=score, reverse=True):
        if years and not (p.year and years[0] <= p.year <= years[1]):
            continue
        if terms and not score(p)[0]:
            continue
        keys = {norm(p.title)}
        if p.doi:
            keys.add(p.doi.lower())
        if keys & seen:
            continue
        seen.update(keys)
        yield p


async def verify(client, p):
    if not p.doi:
        return p
    try:
        r = await client.get(CROSS + "/" + quote(p.doi, safe="/"))
        r.raise_for_status()
        ref = cross(r.json()["message"])
    except errors:
        return p
    check = p.title if p.origin != "PDF" else " ".join(p.pages[:1])[:1800]
    title_ok = (
        norm(ref.title) in norm(check)
        if p.origin == "PDF"
        else SequenceMatcher(None, norm(check), norm(ref.title)).ratio() >= 0.94
    )
    family = lambda a: set(re.findall(r"\w{3,}", a.lower()))
    authors_ok = (
        not p.authors
        or not ref.authors
        or bool(family(p.authors[0]) & family(ref.authors[0]))
    )
    same = (
        authors_ok
        and ref.doi == p.doi.lower()
        and title_ok
        and (not p.year or not ref.year or abs(p.year - ref.year) <= 1)
    )
    if p.origin == "DOI" and p.title == p.doi and ref.doi == p.doi.lower():
        return ref.model_copy(update={"verification": "doi_found"})
    if not same:
        return p.model_copy(update={"verification": "mismatch"})
    return p.model_copy(
        update={
            "verification": "metadata_match",
            "title": ref.title,
            "year": ref.year or p.year,
            "authors": ref.authors or p.authors,
            "url": ref.url or p.url,
            "abstract": p.abstract or ref.abstract,
        }
    )
