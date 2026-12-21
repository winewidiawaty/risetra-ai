import html
import re


def plain(value):
    text = html.escape(str(value), quote=False)
    return re.sub(r"([\\`*_{}\[\]()#+!|>~-])", r"\\\1", " ".join(text.split()))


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
        lines.append(plain(d["notice"]))
    if d.get("plan"):
        lines += ["## Alur agen"] + [" + ".join(map(plain, b)) for b in d["plan"]]
    for name, r in d.get("results", {}).items():
        lines += [f"## {plain(name.replace('_', ' ').title())} · {r['status']}"]
        lines.extend(plain(x) for x in r["message"].splitlines() if x.strip())
    if d.get("papers"):
        lines += ["## Sumber dan bukti"]
    for i, p in enumerate(d.get("papers", []), 1):
        lines += [
            f"### [{i}] {plain(p['title'])}",
            plain(", ".join(p["authors"])),
            plain(
                f"{p['year'] or 'Tanpa tahun'} · {p['origin']} · {p['verification']}"
            ),
        ]
        if p.get("doi"):
            lines.append("DOI " + plain(p["doi"]))
        if p.get("url"):
            lines.append("<" + p["url"] + ">")
        if p.get("analysis"):
            lines.append(plain(p["analysis"]))
        lines.extend("> " + plain(e) for e in p["evidence"])
    lines.append(
        "Periksa klaim pada sumber asli. Kecocokan metadata hanya memeriksa identitas publikasi."
    )
    return "\n\n".join(filter(None, lines)) + "\n"
