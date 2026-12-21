"""Uji koneksi tanpa menjalankan inferensi atau mengirim data penelitian."""

from xml.etree import ElementTree

import httpx

from app.core.config import Settings

URLS = {
    "Crossref": "https://api.crossref.org/works/10.1038/nature12373",
    "OpenAlex": "https://api.openalex.org/works?per_page=1",
    "arXiv": "https://export.arxiv.org/api/query?id_list=1706.03762",
    "Gemini": "https://generativelanguage.googleapis.com/v1beta/models",
}


def probe(client: httpx.Client, name: str, settings: Settings) -> str:
    url = URLS[name]
    headers = {}
    params = None
    openai_compat = False
    if name == "Gemini":
        if not settings.gemini_api_key:
            return "DILEWATI (tanpa kunci)"
        if settings.gemini_base_url:
            openai_compat = True
            url = f"{settings.gemini_base_url.rstrip('/')}/models"
            headers["Authorization"] = f"Bearer {settings.gemini_api_key.get_secret_value()}"
        else:
            headers["x-goog-api-key"] = settings.gemini_api_key.get_secret_value()
    if name == "OpenAlex" and settings.openalex_api_key:
        params = {
            "per_page": 1,
            "api_key": settings.openalex_api_key.get_secret_value(),
        }
    try:
        response = client.get(url, headers=headers, params=params)
        if response.status_code != 200:
            return f"GAGAL (HTTP {response.status_code})"
        if name == "arXiv":
            valid = (
                ElementTree.fromstring(response.content).find(
                    "{http://www.w3.org/2005/Atom}entry"
                )
                is not None
            )
        elif name == "Crossref":
            valid = response.json()["message"]["DOI"].lower() == "10.1038/nature12373"
        elif openai_compat:
            valid = bool(response.json().get("data"))
        else:
            valid = bool(response.json()["models" if name == "Gemini" else "results"])
        return "OK" if valid else "GAGAL (hasil kosong)"
    except (
        httpx.HTTPError,
        ValueError,
        ElementTree.ParseError,
        KeyError,
        TypeError,
        AttributeError,
    ) as exc:
        return f"GAGAL ({type(exc).__name__})"


def main():
    settings = Settings()
    failed = False
    with httpx.Client(timeout=10, follow_redirects=False) as client:
        for name in URLS:
            status = probe(client, name, settings)
            print(name, status, flush=True)
            failed |= status.startswith("GAGAL")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
