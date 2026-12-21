import csv
import html
import io
import re


def plain(value):
    text = html.escape(str(value), quote=False)
    return re.sub(r"([\\`*_{}\[\]()#+!|>~-])", r"\\\1", " ".join(text.split()))


def safe_md(value):
    return html.escape(str(value), quote=False).strip()


def apa(p):
    authors = ", ".join(p.get("authors") or []) or "Tanpa penulis"
    year = f"({p['year']})" if p.get("year") else "(n.d.)"
    title = p.get("title", "")
    venue = f" *{p['venue']}*." if p.get("venue") else ""
    link = f" https://doi.org/{p['doi']}" if p.get("doi") else (f" {p['url']}" if p.get("url") else "")
    return f"{authors} {year}. {title}.{venue}{link}".strip()


def ieee(p, index):
    authors = ", ".join(p.get("authors") or []) or "Anon."
    title = f'"{p.get("title", "")},"'
    venue = f" *{p['venue']}*," if p.get("venue") else ""
    year = f" {p['year']}." if p.get("year") else ""
    doi = f" doi: {p['doi']}." if p.get("doi") else ""
    return f"[{index}] {authors}, {title}{venue}{year}{doi}".strip()


def _bib_value(text):
    return str(text or "").replace("{", "(").replace("}", ")").replace("\n", " ").strip()


def _analysis_fields(text):
    fields = {
        "Tujuan": "",
        "Metode": "",
        "Dataset": "",
        "Hasil/Metrik": "",
        "Batasan": "",
        "Ringkasan": "",
    }
    if not text:
        return fields
    unmatched = []
    for line in str(text).splitlines():
        matched = False
        for key in fields:
            prefix = f"{key}:"
            if line.startswith(prefix):
                fields[key] = line[len(prefix) :].strip()
                matched = True
                break
        if not matched and line.strip():
            unmatched.append(line.strip())
    if not fields["Ringkasan"] and unmatched:
        fields["Ringkasan"] = " ".join(unmatched)
    return fields


def csv_matrix(papers):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "No",
            "Judul",
            "Penulis",
            "Tahun",
            "Venue",
            "Sitasi",
            "Verifikasi",
            "Tingkat Bukti",
            "Retracted",
            "DOI",
            "URL",
            "Tujuan",
            "Metode",
            "Dataset",
            "Hasil/Metrik",
            "Batasan",
            "Ringkasan",
            "Catatan Audit",
        ]
    )
    for i, p in enumerate(papers, 1):
        ev = p.get("evidence") or ()
        ev_level = "PDF penuh" if any("hlm. " in e for e in ev) else ("Abstrak" if ev else "")
        parsed = _analysis_fields(p.get("analysis", ""))
        writer.writerow(
            [
                i,
                p.get("title", ""),
                "; ".join(p.get("authors") or []),
                p.get("year") or "",
                p.get("venue", ""),
                "" if p.get("cited_by") is None else p["cited_by"],
                p.get("verification", ""),
                ev_level,
                "Ya" if p.get("retracted") else "Tidak",
                p.get("doi") or "",
                p.get("url") or "",
                parsed["Tujuan"],
                parsed["Metode"],
                parsed["Dataset"],
                parsed["Hasil/Metrik"],
                parsed["Batasan"],
                parsed["Ringkasan"],
                p.get("audit_note", ""),
            ]
        )
    return "\ufeff" + buf.getvalue()


def bibtex(papers):
    entries = []
    for i, p in enumerate(papers, 1):
        authors = p.get("authors") or []
        first = re.sub(r"[^a-zA-Z0-9]", "", (authors[0].split()[-1] if authors else "paper"))[:18] or "paper"
        year = p.get("year") or "nd"
        key = f"{first.lower()}{year}_{i}"
        entry_type = "article" if p.get("venue") and "arxiv" not in p["venue"].lower() else "misc"
        fields = [
            f"  title = {{{_bib_value(p.get('title'))}}}",
            f"  author = {{{_bib_value(' and '.join(authors))}}}" if authors else None,
            f"  year = {{{year}}}" if p.get("year") else None,
            f"  journal = {{{_bib_value(p.get('venue'))}}}" if p.get("venue") and entry_type == "article" else None,
            f"  howpublished = {{{_bib_value(p.get('venue'))}}}" if p.get("venue") and entry_type == "misc" else None,
            f"  doi = {{{_bib_value(p.get('doi'))}}}" if p.get("doi") else None,
            f"  url = {{{_bib_value(p.get('url'))}}}" if p.get("url") else None,
        ]
        entries.append(
            f"@{entry_type}{{{key},\n" + ",\n".join(f for f in fields if f) + "\n}"
        )
    return "\n\n".join(entries) + ("\n" if entries else "")


def markdown(row):
    d = row["result"] or {}
    labels = {
        "demo": "SIMULASI · data contoh",
        "live": "Riset langsung",
        "plan": "Rencana saja",
    }
    lines = [
        "# Risetra AI",
        labels[row["execution"]],
        f"{row['created']} UTC · {row['status']}",
        "## Instruksi",
        plain(row["instruction"]),
    ]
    if d.get("notice"):
        lines.append(safe_md(d["notice"]))
    if d.get("plan"):
        lines += ["## Alur agen"] + [" + ".join(map(plain, b)) for b in d["plan"]]
    usage = d.get("usage") or {}
    for name, r in d.get("results", {}).items():
        lines += [f"## {plain(name.replace('_', ' ').title())} · {r['status']}"]
        if name in usage:
            u = usage[name]
            u_text = f"{u.get('model', '')} · {u.get('seconds', 0)} dtk"
            if u.get("total_tokens"):
                u_text = f"{u['total_tokens']} token · {u_text}"
            lines.append(plain(f"Pemakaian AI: {u_text}"))
        lines.append(safe_md(r["message"]))
    if d.get("papers"):
        lines += ["## Sumber dan bukti"]
    for i, p in enumerate(d.get("papers", []), 1):
        ev_level = (
            "PDF penuh"
            if any("hlm. " in e for e in (p.get("evidence") or ()))
            else "Abstrak"
        )
        meta_parts = [
            str(p["year"] or "Tanpa tahun"),
            p["origin"],
            p["verification"],
            ev_level,
        ]
        if p.get("venue"):
            meta_parts.append(p["venue"])
        if p.get("cited_by") is not None:
            meta_parts.append(f"{p['cited_by']} sitasi")
        if p.get("retracted"):
            meta_parts.append("RETRACTED")
        lines += [
            f"### [{i}] {plain(p['title'])}",
            plain(", ".join(p["authors"])),
            plain(" · ".join(meta_parts)),
        ]
        if p.get("audit_note"):
            lines.append("Audit: " + plain(p["audit_note"]))
        if p.get("doi"):
            lines.append("DOI " + plain(p["doi"]))
        if p.get("url"):
            lines.append("<" + p["url"] + ">")
        if p.get("analysis"):
            lines.append(safe_md(p["analysis"]))
        lines.extend("> " + plain(e) for e in p["evidence"])
    if d.get("papers"):
        lines += ["## Referensi (BibTeX)", f"```bibtex\n{bibtex(d['papers']).strip()}\n```"]
    lines.append(
        "Periksa klaim pada sumber asli. Kecocokan metadata hanya memeriksa identitas publikasi."
    )
    return "\n\n".join(filter(None, lines)) + "\n"
