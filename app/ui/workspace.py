import json
from functools import partial
from time import monotonic
from uuid import UUID, uuid4

from fastapi import HTTPException
from fastapi.staticfiles import StaticFiles
from nicegui import ui
from pydantic import ValidationError

from app.database.store import Library
from app.orchestrator.planner import AGENTS, SCOUT, Task
from app.report import markdown
from app.schemas.agent import SourceRef
from app.ui.visual import ASSETS, icon, logo, wave

PAGES = {
    "dashboard": ("house", "Dashboard"),
    "orchestrator": ("network", "Orkestrator AI"),
    "agents": ("bot", "Agen AI"),
    "explore": ("search", "Jelajahi Paper"),
    "library": ("library-big", "Pustaka"),
    "history": ("history", "Riwayat"),
    "monitor": ("activity", "Monitor Agen"),
    "settings": ("settings-2", "Pengaturan"),
}
NAMES = {a: a.replace("_", " ").title() for a in AGENTS}
ICONS = ["search", "shield-check", "book-open", "pen-line", "lightbulb"]
SHORT = [
    "Cari paper",
    "Verifikasi referensi",
    "Analisis dokumen",
    "Tulis tinjauan",
    "Temukan celah riset",
]
HELP = [
    "Cari publikasi di OpenAlex, Crossref dan arXiv. Masukkan topik dan rentang tahun.",
    "Periksa DOI melalui Crossref. Masukkan DOI atau gunakan hasil sebelumnya.",
    "Pilih PDF teks, tautan arXiv, atau sumber terbaru untuk menemukan cuplikan metode dan hasil.",
    "Susun tinjauan dengan Gemini dari sumber yang telah diperiksa dan dibaca.",
    "Bandingkan setidaknya dua DOI terverifikasi dengan bukti teks menggunakan Gemini.",
]
EXAMPLES = [
    "Cari 5 paper tentang machine learning, cek DOI dan bandingkan metode.",
    "Periksa DOI 10.1038/nature12373",
    "Baca PDF https://arxiv.org/pdf/1706.03762",
    "Susun tinjauan dari sumber sebelumnya.",
    "Temukan celah riset sumber sebelumnya.",
]
MODES = {"auto": "Otomatis", "full": "Riset lengkap", **NAMES}
EXEC = {"live": "Riset langsung", "demo": "Simulasi", "plan": "Rencana saja"}
STATUS = {
    "pending": "Berjalan",
    "queued": "Dalam antrean",
    "running": "Berjalan",
    "completed": "Selesai",
    "failed": "Gagal",
    "partial": "Sebagian selesai",
    "cancelled": "Dibatalkan",
    "skipped": "Dilewati",
    "waiting": "Menunggu",
    "retrying": "Mencoba lagi",
    "planned": "Rencana siap",
    "clarify": "Perjelas instruksi",
    "needs_context": "Sumber belum tersedia",
    "interrupted": "Terputus",
    "idle": "Siap",
}
VER = {
    "metadata_match": "Metadata cocok",
    "doi_found": "DOI ditemukan",
    "mismatch": "Metadata berbeda",
    "unchecked": "Belum diverifikasi",
}


def box(cls=""):
    return ui.element("div").classes(cls)


def text(label, cls=""):
    return ui.label(label).classes(cls)


def button(label, fn, ic=None, cls="", tip=None, after=False):
    b = ui.element("button").classes(cls).on("click", fn)
    if tip:
        b.props(f'aria-label="{tip}" title="{tip}"')
    with b:
        if ic and not after:
            icon(ic)
        if label:
            text(label)
        if ic and after:
            icon(ic, "small")
    return b


def badge(i):
    with box(f"badge t{i}"):
        icon(ICONS[i])


def short(s, n=88):
    return s[:n].rstrip() + "…" if len(s) > n else s


def section(title, link=None, fn=None):
    with box("between section"):
        text(title, "title")
        if link:
            button(link, fn, "arrow-right", "link", after=True)


def field(placeholder, value=""):
    return (
        ui.input(placeholder=placeholder, value=value)
        .props("outlined dense")
        .style("width:100%")
    )


class Workspace:
    def __init__(self, jobs):
        self.jobs = jobs
        self.sid = uuid4()
        self.page = "dashboard"
        self.mode = "auto"
        self.execution = "live"
        self.files = {}
        self.prompt = ""
        self.key = ""
        self.use_ai = False
        self.follow = False
        self.current = None
        self.search_id = None
        self.query = ""
        self.year = ""
        self.filter = "Semua"
        self.limit = 5
        self.name = "Peneliti"
        self.dark = True
        self.watch = None
        self.source = "Semua sumber"
        self.thread = []
        self.selected = set()
        self.elapsed = None

    async def init(self):
        values = await ui.run_javascript(
            """return [sessionStorage.risetra ||= crypto.randomUUID(),localStorage.risetraTheme||'dark',localStorage.risetraName||'Peneliti',location.hash.slice(1)]"""
        )
        self.sid = UUID(values[0])
        self.dark = values[1] != "light"
        self.name = values[2][:40].strip() or "Peneliti"
        self.bookmarks = Library(self.jobs.history.engine, self.sid)
        self.page = values[3] if values[3] in PAGES else "dashboard"
        self.theme()
        self.refresh()
        if self.rows:
            self.current = self.rows[0]["id"]
            self.thread = [self.current]
        if self.active():
            self.current = str(self.active().id)
            self.watch = (self.active().id, 0)
            self.thread = [self.current]
            if self.page == "explore":
                self.search_id = self.current
        self.render()
        ui.timer(0.25, self.tick)
        ui.on("hashchange", self.hashchange)

    async def hashchange(self):
        name = await ui.run_javascript("return location.hash.slice(1)")
        if name in PAGES and name != self.page:
            self.go(name)

    def refresh(self):
        self.rows = self.jobs.history.list(self.sid)
        self.saved = self.bookmarks.list()
        self.selected.intersection_update(self.saved)

    def active(self):
        return self.jobs.active.get(self.sid)

    def go(self, name):
        self.page = name
        ui.run_javascript(
            f"""if(location.hash!='#{name}')location.hash='{name}';document.body.classList.remove('collapsed');window.scrollTo(0,0)"""
        )
        self.refresh()
        self.render()

    def theme(self):
        val = "dark" if self.dark else "light"
        ui.run_javascript(
            f"localStorage.risetraTheme='{val}';document.documentElement.dataset.theme='{val}'"
        )
        self.dark_control.value = self.dark

    def toggle(self):
        self.dark = not self.dark
        self.theme()
        self.render()

    def render(self):
        self.root.clear()
        with self.root:
            with box("sidebar"):
                with box("brand"):
                    logo()
                    text("Risetra AI")
                for k, (ic, name) in PAGES.items():
                    if k in ("dashboard", "explore"):
                        text("RUANG KERJA" if k == "dashboard" else "RISET", "group")
                    if k == "monitor":
                        box("rule")
                    button(
                        name,
                        partial(self.go, k),
                        ic,
                        "nav" + (" active" if self.page == k else ""),
                    )
                box("grow")
                with box("user line"):
                    text("".join(w[0].upper() for w in self.name.split()[:2]), "avatar")
                    with box("grow"):
                        text(short(self.name, 19), "strong")
                        text("Ruang pribadi", "muted tiny")
                    button(
                        "",
                        partial(self.go, "settings"),
                        "settings-2",
                        "iconbtn",
                        "Preferensi",
                    )
            menu = lambda: ui.run_javascript(
                "document.body.classList.toggle('collapsed')"
            )
            box("shade").on("click", menu)
            with box("top between"):
                with box("line"):
                    button("", menu, "panel-left", "iconbtn", "Navigasi")
                    box("divider")
                    text(PAGES[self.page][1], "title")
                    with box("status"):
                        box("dot")
                        text("Sistem aktif")
                with box("line"):
                    button(
                        "",
                        self.toggle,
                        "sun" if self.dark else "moon",
                        "iconbtn",
                        "Ganti tema",
                    )
                    box("divider")
                    button(
                        "",
                        partial(self.go, "monitor"),
                        "activity",
                        "iconbtn",
                        "Pantau tugas",
                    )
            with box("body"), box("inner"):
                getattr(self, self.page)()

    def tick(self):
        job = self.active()
        if (
            job
            and self.elapsed is not None
            and self.page in ("monitor", "orchestrator")
        ):
            self.elapsed.set_text(self.duration(monotonic() - job.started))
        sig = (job.id, len(job.events)) if job else None
        if sig == self.watch:
            return
        self.watch = sig
        if job:
            if self.page in ("monitor", "orchestrator"):
                self.progress()
        else:
            self.refresh()
            if self.page in (
                "monitor",
                "orchestrator",
                "explore",
                "history",
                "dashboard",
            ):
                self.render()

    def dashboard(self):
        with box("hero"):
            ui.html(wave(), sanitize=False).classes("wave")
            with box("hello"):
                icon("sparkles")
                text("Selamat datang, " + self.name.split()[0])
            text("Apa yang ingin kamu teliti?", "headline")
            self.composer(True)
        section("Agen AI", "Lihat semua", partial(self.go, "agents"))
        with box("cards"):
            for i in range(5):
                self.card(i)
        if self.rows:
            section("Riset terbaru", "Lihat riwayat", partial(self.go, "history"))
            self.history_rows(self.rows[:4])
        else:
            section("Coba contoh riset", "Lihat simulasi", self.simulate)
            with box("panel rows"):
                for i, (ic, title, desc) in enumerate(
                    [
                        (
                            "flask-conical",
                            "Machine learning",
                            "Cari paper dan bandingkan metode",
                        ),
                        (
                            "shield-check",
                            "Verifikasi DOI",
                            "Periksa metadata di Crossref",
                        ),
                        (
                            "file-text",
                            "Attention Is All You Need",
                            "Baca PDF dari arXiv",
                        ),
                    ]
                ):
                    with (
                        ui.element("button")
                        .classes("item")
                        .on("click", partial(self.example, i))
                    ):
                        with box(f"badge t{i}"):
                            icon(ic)
                        text(title, "grow strong")
                        text(desc, "wide muted")
                        icon("arrow-up-right", "muted small")

    def simulate(self):
        self.execution = "demo"
        self.mode = "full"
        self.prompt = EXAMPLES[0]
        self.follow = False
        self.files = {}
        self.current = None
        self.thread = []
        self.go("orchestrator")

    def example(self, i):
        self.mode = "auto"
        self.execution = "live"
        self.prompt = EXAMPLES[i]
        self.follow = False
        self.files = {}
        self.current = None
        self.thread = []
        self.go("orchestrator")

    def card(self, i, large=False):
        with ui.element("button").classes("agent").on("click", partial(self.select, i)):
            with box("between"):
                badge(i)
                icon("arrow-up-right", "quiet small")
            text(NAMES[AGENTS[i]], "big")
            text(HELP[i] if large else SHORT[i], "muted")
            if large:
                text("Gunakan agen →", "bright strong")

    def select(self, i):
        self.mode = AGENTS[i]
        self.prompt = EXAMPLES[i] if i else "Cari paper tentang "
        self.follow = i >= 3
        self.files = {}
        self.current = None
        self.thread = []
        self.go("orchestrator")

    def agents(self):
        text("Pilih agen untuk tugasmu", "title")
        text(
            "Jalankan satu agen atau serahkan urutan kerja kepada Orkestrator.", "muted"
        )
        with box("trio section"):
            for i in range(5):
                self.card(i, True)
            with ui.element("button").classes("agent").on("click", self.full):
                with box("badge t2"):
                    icon("network")
                text("Riset lengkap", "big")
                text(
                    "Jalankan lima agen dari pencarian hingga analisis celah penelitian.",
                    "muted",
                )
                text("Mulai riset →", "bright strong")

    def full(self):
        self.new("full")

    def new(self, mode="auto"):
        self.current = None
        self.thread = []
        self.mode = mode
        self.files = {}
        self.follow = False
        self.prompt = ""
        self.go("orchestrator")

    def choose(self, key, options, title):
        with ui.dialog() as dlg, box("panel modal"):
            with box("between"):
                text(title, "big")
                button("", dlg.close, "x", "iconbtn", "Tutup")

            def set_option(value):
                setattr(self, key, value)
                if key == "execution":
                    self.follow = False
                dlg.close()
                self.render()

            for value, label in options.items():
                button(
                    label,
                    partial(set_option, value),
                    "check" if value == getattr(self, key) else "chevron-right",
                    "item",
                )
        dlg.open()

    def upload(self):
        with ui.dialog() as dlg, box("panel modal stack"):
            text("Unggah PDF teks", "title")
            text(
                "Maksimal 5 PDF, 10 MB dan 150 halaman per berkas. Dokumen menggantikan pencarian.",
                "muted",
            )

            async def handle(e):
                if len(self.files) >= 5:
                    return ui.notify("Maksimal 5 berkas.")
                try:
                    info = self.jobs.supervisor.documents.add(
                        self.sid, await e.file.read()
                    )
                    self.files[info["document_id"]] = e.file.name
                    self.execution = "live"
                    self.follow = False
                    if not self.prompt.strip():
                        self.prompt = "Baca PDF dan bandingkan metode penelitian."
                    ui.notify("PDF siap digunakan")
                except HTTPException as exc:
                    ui.notify(exc.detail)

            ui.upload(
                label="Pilih berkas PDF",
                auto_upload=True,
                multiple=True,
                max_files=5,
                max_file_size=10485760,
                on_upload=handle,
                on_rejected=lambda: ui.notify("Periksa ukuran dan jenis PDF."),
            ).props("accept=.pdf")
            button("Selesai", dlg.close, "check", "primary")
        dlg.on("hide", self.render)
        dlg.open()

    def remove(self, uid):
        self.files.pop(uid, None)
        self.jobs.supervisor.documents.items.pop((self.sid, uid), None)
        self.render()

    def composer(self, home=False):
        with box("composer"):
            entry = (
                ui.textarea(
                    placeholder="Tulis topik atau pertanyaan risetmu…"
                    if home
                    else "Tulis instruksi atau pertanyaan lanjutan…"
                )
                .bind_value(self, "prompt")
                .props("borderless dense rows=2 maxlength=4000")
            )
            entry.on("keydown.ctrl.enter", self.submit)
            for uid, name in self.files.items():
                button(
                    short(name, 30), partial(self.remove, uid), "x", "tag", after=True
                )
            with box("tools"):
                button("Unggah PDF", self.upload, "paperclip", "outline")
                button(
                    MODES[self.mode],
                    partial(self.choose, "mode", MODES, "Pilih cara kerja"),
                    "chevron-down",
                    after=True,
                )
                button(
                    EXEC[self.execution],
                    partial(self.choose, "execution", EXEC, "Pilih eksekusi"),
                    "chevron-down",
                    "quiet",
                    after=True,
                )
                if self.active():
                    button("Pantau", partial(self.go, "monitor"), "activity", "primary")
                else:
                    button(
                        "Mulai riset" if home else "Kirim",
                        self.submit,
                        "arrow-up-right" if home else "send-horizontal",
                        "primary",
                        after=True,
                    )
            if not home and self.execution != "plan":
                ui.checkbox("Gunakan sumber terbaru di sesi ini").bind_value(
                    self, "follow"
                ).props("dense").classes("tiny")
        if not home:
            button(
                "Gemini aktif" if self.use_ai else "Atur Gemini untuk sintesis",
                partial(self.go, "settings"),
                "key-round",
                "link",
            )

    def submit(self, exploring=False):
        if self.active():
            return ui.notify("Masih ada tugas aktif.")
        source = exploring is True
        prompt = (
            (
                "Cari paper tentang " + self.query.strip() + " " + self.year.strip()
            ).strip()
            if source
            else self.prompt.strip()
        )
        if not prompt or (source and not self.query.strip()):
            return ui.notify("Isi topik terlebih dahulu.")
        if source and self.year.strip():
            import re

            if not re.fullmatch(
                r"(?:19|20)\d{2}(?:[-–](?:19|20)\d{2})?", self.year.strip()
            ):
                return ui.notify("Contoh tahun: 2022–2026")
        mode = SCOUT if source else self.mode
        execution = "live" if source else self.execution
        follow = self.follow and not source and execution != "plan"
        docs = tuple(self.files) if not source and execution == "live" else ()
        if docs and follow:
            return ui.notify("Nonaktifkan sumber terbaru untuk membaca PDF baru.")
        try:
            task = Task(
                session_id=self.sid,
                instruction=prompt,
                execution=execution,
                mode="manual" if mode in AGENTS else mode,
                agent=mode if mode in AGENTS else None,
                topic=self.query.strip() if source else "",
                limit=self.limit if source else None,
                use_gemini=self.use_ai and not source,
                gemini_key=self.key or None,
                document_ids=docs,
                follow_up=follow,
            )
            job = self.jobs.start(task)
        except HTTPException as e:
            return ui.notify(e.detail)
        except ValidationError:
            return ui.notify("Periksa panjang instruksi, topik dan kunci.")
        self.current = str(job.id)
        self.watch = (job.id, 0)
        if source:
            self.source = "Semua sumber"
            self.search_id = self.current
            self.thread = [self.current]
        else:
            self.thread = (self.thread[-2:] if follow else []) + [self.current]
            self.prompt = ""
            self.files = {}
            self.follow = False
        self.go("explore" if source else "orchestrator")

    def record(self, uid=None):
        uid = uid or self.current
        return self.jobs.history.get(self.sid, uid) if uid else None

    def orchestrator(self):
        row = self.record()
        with box("columns"):
            with box("stack chat"):
                with box("between wrap"):
                    text(
                        "Ruang riset" if not row else short(row["instruction"], 45),
                        "title",
                    )
                    button("Riset baru", self.new, "plus", "outline bright")
                if not row:
                    if self.mode in AGENTS:
                        text(HELP[AGENTS.index(self.mode)], "panel")
                    else:
                        text(
                            "Tulis tujuan risetmu. Mode otomatis memilih agen yang diperlukan.",
                            "muted",
                        )
                for uid in self.thread[:-1]:
                    old = self.record(uid)
                    if old:
                        button(
                            short(old["instruction"], 55),
                            partial(self.reopen, uid),
                            "history",
                            "outline",
                        )
                if row:
                    text(row["instruction"], "bubble")
                    with box("line"):
                        logo()
                        text("Risetra AI", "big")
                        text(EXEC[row["execution"]], "tag")
                    if row["result"]:
                        self.results(row)
                    else:
                        text(
                            "Menyiapkan hasil…"
                            if row["status"] == "pending"
                            else "Proses terputus.",
                            "muted",
                        )
                self.composer()
            self.panel()

    def panel(self):
        self.activity = box("panel")
        self.progress()

    @staticmethod
    def duration(seconds):
        minutes, seconds = divmod(int(seconds), 60)
        return f"{minutes:02d}:{seconds:02d}"

    def progress(self):
        self.activity.clear()
        job = self.active()
        row = self.record(str(job.id) if job else None)
        result = (row["result"] or {}) if row else {}
        events = job.events if job else result.get("activity", [])
        ev = events[-1] if events else {}
        agents = ev.get("agents_state", {})
        state = ev.get("status") or (
            "queued" if ev.get("kind") == "queued" else "running" if job else "idle"
        )
        percent = round(100 * ev.get("done", 0) / (ev.get("total") or 1))
        with self.activity:
            with box("between wrap"):
                text("Aktivitas agen", "title")
                text(STATUS.get(state, state), "tag")
            with box("orb" + (" moving" if job else "")):
                ui.html(
                    '<canvas class="orbit" width="640" height="370"></canvas>',
                    sanitize=False,
                ).classes("orbwrap")
                text(f"{percent}%", "percent")
            with box("bar"):
                with box("between section"):
                    text("Agen selesai", "muted")
                    text(f"{percent}%", "strong")
                with box("track"):
                    box("fill").style(f"width:{percent}%")
            for name in agents or AGENTS:
                status = agents.get(name, "idle")
                with box("stage " + status):
                    badge(AGENTS.index(name))
                    with box("grow"):
                        text(NAMES[name], "strong")
                        text(STATUS.get(status, status), "tiny muted")
                    ic, cls = {
                        "completed": ("circle-check", "success"),
                        "running": ("loader-circle", "spinning bright"),
                        "failed": ("circle-alert", "danger"),
                    }.get(status, ("clock-3", "quiet"))
                    icon(ic, cls)
            box("rule")
            with box("between wrap"):
                text(
                    f"{ev.get('done', 0)} dari {len(agents)} agen selesai"
                    if agents
                    else "Belum ada agen berjalan",
                    "muted",
                )
                self.elapsed = (
                    text(self.duration(ev.get("seconds", 0)), "tiny muted")
                    if "seconds" in ev
                    else None
                )
                if job:
                    button("Hentikan", self.cancel, "square", "outline danger")
                elif row:
                    button("Unduh .md", partial(self.export, row), "download", "link")
                else:
                    button("Coba simulasi", self.simulate, "play", "link")
            if self.page == "monitor":
                section("Log aktivitas")
                for event in events:
                    name = event.get("agent", "")
                    label = NAMES.get(name, event.get("service", "Supervisor"))
                    kind = event.get("kind")
                    detail = {
                        "queued": "Dalam antrean",
                        "running": "Memulai tugas",
                        "plan": "Rencana siap",
                        "end": "Proses berakhir",
                        "cache": "Menggunakan cache",
                        "recovery": "Menyambung kembali",
                        "retry": "Mengulang langkah",
                    }.get(kind, STATUS.get(event.get("state"), kind))
                    text(f"{label} · {detail}", "muted")

    def cancel(self):
        if job := self.active():
            self.jobs.stop(job)

    def export(self, row):
        ui.download.content(markdown(row), f"Risetra-{row['id']}.md", "text/markdown")

    def results(self, row):
        d = row["result"]
        if d.get("notice"):
            text(d["notice"], "danger")
        if d["status"] == "needs_context":
            text("Belum ada sumber terbaru. Jalankan pencarian dahulu.", "muted")
        if d["status"] == "clarify":
            text("Gunakan kata kerja seperti cari, baca, atau bandingkan.", "muted")
        if d["status"] == "planned":
            for i, b in enumerate(d.get("plan", []), 1):
                text(f"{i}. " + " + ".join(NAMES[a] for a in b), "panel")
        for key, r in d.get("results", {}).items():
            with box("stack"):
                text(
                    NAMES[key],
                    "strong" + (" danger" if r["status"] == "failed" else ""),
                )
                text(r["message"], "readable")
        if d.get("papers"):
            with box("panel rows"):
                section("Paper terpilih")
                for i, p in enumerate(d["papers"], 1):
                    with (
                        ui.element("button")
                        .classes("item")
                        .on("click", partial(self.detail, p, row["execution"]))
                    ):
                        icon("file-text", "bright")
                        with box("grow"):
                            text(f"[{i}] " + p["title"], "strong")
                            text(self.meta(p), "tiny muted")
                        icon("chevron-right", "small")
        button(
            "Unduh laporan Markdown", partial(self.export, row), "download", "outline"
        )

    def meta(self, p):
        return " · ".join(
            str(i) for i in [p["origin"], p["year"], VER[p["verification"]]] if i
        )

    def detail(self, p, mode="live"):
        with ui.dialog() as dlg, box("modal panel stack"):
            with box("between"):
                text("Detail paper", "title")
                button("", dlg.close, "x", "iconbtn", "Tutup")
            text(p["title"], "big")
            text(self.meta(p), "bright")
            if p["authors"]:
                text(", ".join(p["authors"]), "muted")
            if p["doi"]:
                text("DOI " + p["doi"])
            if p["url"]:
                ui.link("Buka sumber ↗", p["url"], new_tab=True).classes("bright")
            if mode == "live":
                saved = (p["doi"] or p["url"] or p["title"]) in self.saved

                def toggle():
                    self.bookmarks.toggle(p)
                    dlg.close()
                    self.refresh()
                    self.render()

                button(
                    "Hapus dari Pustaka" if saved else "Simpan ke Pustaka",
                    toggle,
                    "bookmark-check" if saved else "bookmark",
                    "outline",
                )
            if p["abstract"]:
                text("Abstrak", "strong")
                text(p["abstract"], "readable")
            if p["analysis"]:
                text(p["analysis"], "readable")
            for line in p["evidence"]:
                text(line, "panel readable")
        dlg.open()

    def explore(self):
        text("Jelajahi publikasi", "title")
        text("Cari melalui OpenAlex, Crossref dan arXiv.", "muted")
        with box("panel stack section"):
            field("Topik atau kata kunci").bind_value(self, "query").on(
                "keydown.enter", partial(self.submit, True)
            )
            with box("line wrap"):
                with box("grow"):
                    field("2022–2026").bind_value(self, "year")
                ui.select([3, 5, 8, 10], label="Jumlah").bind_value(
                    self, "limit"
                ).props("outlined dense").style("max-width:94px")
                button("Cari", partial(self.submit, True), "search", "primary")
        row = self.record(self.search_id) if self.search_id else None
        if row and row["status"] == "pending":
            text("Mencari publikasi…", "bright")
            button("Pantau", partial(self.go, "monitor"), "activity", "link")
        elif row and row["result"]:
            r = row["result"]
            text(
                r.get("results", {})
                .get(SCOUT, {})
                .get("message", STATUS.get(row["status"], "")),
                "strong",
            )
            papers = r.get("papers", [])
            if papers:
                with box("line wrap section"):
                    for src in ["Semua sumber", *sorted({p["origin"] for p in papers})]:

                        def match(value=src):
                            self.source = value
                            self.render()

                        button(
                            src,
                            match,
                            cls="primary" if self.source == src else "outline",
                        )
            self.papers(
                [p for p in papers if self.source in ("Semua sumber", p["origin"])]
            )
        else:
            text(
                "Hasil pencarian akan muncul di sini. Buka detail paper untuk menyimpannya.",
                "muted",
            )

    def papers(self, papers):
        for p in papers:
            with box("panel paper stack"):
                ref = p["doi"] or p["url"] or p["title"]
                if self.page == "library":

                    def select_item(e, key=ref):
                        if e.value:
                            self.selected.add(key)
                        else:
                            self.selected.discard(key)

                    ui.checkbox(
                        p["title"], value=ref in self.selected, on_change=select_item
                    ).classes("big")
                else:
                    text(p["title"], "big")
                text(self.meta(p), "muted")
                if p["abstract"]:
                    text(short(p["abstract"], 280))
                with box("line wrap"):
                    button("Lihat detail", partial(self.detail, p), "file-text", "link")
                    if p["url"]:
                        ui.link("Buka sumber ↗", p["url"], new_tab=True).classes(
                            "bright"
                        )
                    saved = (p["doi"] or p["url"] or p["title"]) in self.saved

                    def toggle(item=p):
                        self.bookmarks.toggle(item)
                        self.refresh()
                        self.render()

                    button(
                        "Tersimpan" if saved else "Simpan",
                        toggle,
                        "bookmark-check" if saved else "bookmark",
                        "outline",
                    )

    def library(self):
        with box("between wrap"):
            text(f"Pustaka pribadi · {len(self.saved)}", "title")
            button("Jelajahi paper", partial(self.go, "explore"), "search", "outline")
        if not self.saved:
            text("Belum ada paper tersimpan di sesi ini.", "muted section")
        else:
            with box("between wrap section"):
                text("Pilih hingga 10 paper untuk diperiksa dan dibandingkan.", "muted")
                button("Analisis pilihan", self.compare, "network", "primary")
        self.papers(self.saved.values())

    def compare(self):
        selected = [p for ref, p in self.saved.items() if ref in self.selected]
        if not 1 <= len(selected) <= 10:
            return ui.notify("Pilih 1 hingga 10 paper.")
        if self.active():
            return ui.notify("Tunggu tugas aktif selesai.")
        # Only server-side bookmarks from this session may become inputs.
        t = Task(
            session_id=self.sid,
            execution="live",
            mode="full" if self.use_ai else "auto",
            instruction=f"Periksa DOI dan bandingkan metode {len(selected)} paper dari Pustaka.",
            use_gemini=self.use_ai,
            gemini_key=self.key or None,
        )
        t._library_sources = tuple(SourceRef.model_validate(p) for p in selected)
        try:
            job = self.jobs.start(t)
        except HTTPException as exc:
            return ui.notify(exc.detail)
        self.watch = (job.id, 0)
        self.current = str(job.id)
        self.thread = [self.current]
        self.execution = "live"
        self.prompt = ""
        self.mode = "auto"
        self.files = {}
        self.follow = False
        self.go("orchestrator")

    def reopen(self, uid):
        self.current = uid
        self.files = {}
        self.mode = "auto"
        self.thread = [uid]
        self.follow = False
        self.execution = self.record()["execution"]
        self.go("orchestrator")

    def history_rows(self, rows):
        with box("panel rows"):
            for r in rows:
                with (
                    ui.element("button")
                    .classes("item")
                    .on("click", partial(self.reopen, r["id"]))
                ):
                    with box("badge t2"):
                        icon("file-text")
                    with box("grow"):
                        text(short(r["instruction"], 77), "strong")
                        text(EXEC[r["execution"]], "tiny muted")
                    text(
                        STATUS.get(r["status"], r["status"]),
                        "tag" + (" success" if r["status"] == "completed" else ""),
                    )
                    text(r["created"].strftime("%d/%m · %H:%M UTC"), "wide muted tiny")
                    icon("chevron-right", "small")

    def history(self):
        text("Riwayat riset", "title")
        text("Buka tugas untuk membaca hasil atau mengunduh laporannya.", "muted")
        with box("line section wrap"):
            for k, name in {"Semua": "Semua", **EXEC}.items():

                def choose(value=k):
                    self.filter = value
                    self.render()

                button(name, choose, cls="primary" if self.filter == k else "outline")
        rows = [r for r in self.rows if self.filter in ("Semua", r["execution"])]
        if rows:
            self.history_rows(rows)
        else:
            text("Belum ada riset pada kategori ini.", "panel muted")

    def monitor(self):
        with box("columns"):
            with box("stack"):
                text("Tugas yang dipantau", "title")
                job = self.active()
                row = self.record(str(job.id) if job else None)
                if row:
                    text(row["instruction"], "panel")
                    button(
                        "Buka percakapan",
                        partial(self.reopen, row["id"]),
                        "arrow-right",
                        "outline",
                    )
                else:
                    text("Mulai riset untuk melihat aktivitas agen.", "muted")
                if self.rows:
                    section("Tugas terbaru")
                    self.history_rows(self.rows[:4])
            self.panel()

    def settings(self):
        text("Preferensi ruang riset", "title")
        with box("columns section"):
            with box("stack"):
                with box("panel stack"):
                    text("Profil dan tampilan", "big")
                    name = field("Nama tampilan", self.name).props("maxlength=40")

                    def save():
                        self.name = name.value.strip()[:40] or "Peneliti"
                        ui.run_javascript(
                            "localStorage.risetraName=" + json.dumps(self.name)
                        )
                        ui.notify("Profil tersimpan")
                        self.render()

                    with box("between wrap"):
                        button("Simpan nama", save, "check", "primary")
                        button(
                            "Mode terang" if self.dark else "Mode gelap",
                            self.toggle,
                            "sun" if self.dark else "moon",
                            "outline",
                        )
                with box("panel stack"):
                    text("Gemini", "big")
                    text(
                        "Jika aktif, instruksi dan cuplikan dapat dikirim ke Google. Hindari data sensitif. Kunci berlaku hingga halaman dimuat ulang.",
                        "muted",
                    )
                    key = ui.input(
                        placeholder="Gemini API key",
                        password=True,
                        password_toggle_button=True,
                    ).props("outlined autocomplete=off maxlength=256")
                    ui.switch("Gunakan Gemini").bind_value(self, "use_ai")
                    text(
                        "Kunci manual tersimpan di memori."
                        if self.key
                        else "Tanpa kunci manual, sistem memeriksa .env saat Gemini aktif.",
                        "tiny muted",
                    )

                    def apply():
                        if not key.value.strip():
                            return ui.notify("Masukkan kunci dahulu.")
                        self.key = key.value.strip()
                        self.use_ai = True
                        key.value = ""
                        ui.notify("Kunci diterapkan. Koneksi belum diuji.")
                        self.render()

                    def clear():
                        self.key = ""
                        self.use_ai = False
                        key.value = ""
                        self.render()

                    with box("line wrap"):
                        button("Terapkan kunci", apply, "key-round", "primary")
                        button("Hapus kunci", clear, "x", "outline")
            with box("panel stack"):
                text("Data sesi", "big")
                text(
                    "Instruksi, hasil dan cuplikan disimpan di SQLite lokal. Akses mengikuti sesi tab. Tutup tab hanya setelah mengunduh laporan penting.",
                    "muted",
                )
                text(
                    "Hapus data untuk membersihkan riwayat, pustaka, cache, unggahan dan kunci manual sesi ini.",
                    "muted",
                )
                button(
                    "Hapus data sesi", self.confirm_clear, "trash-2", "outline danger"
                )
                ui.link("Dokumentasi API ↗", "/docs", new_tab=True).classes("bright")
                ui.link("Konsol teknis ↗", "/console").classes("bright")

    def confirm_clear(self):
        with ui.dialog() as dlg, box("panel modal stack"):
            text("Hapus seluruh data sesi ini?", "big")
            text("Riwayat dan paper tersimpan tidak bisa dipulihkan.")

            def clear():
                if self.active():
                    return ui.notify("Hentikan tugas dahulu.")
                self.jobs.clear(self.sid)
                self.bookmarks.clear()
                self.key = ""
                self.use_ai = False
                dlg.close()
                ui.run_javascript("location.reload()")

            with box("line"):
                button("Batal", dlg.close, cls="outline")
                button("Ya, hapus", clear, "trash-2", "danger outline")
        dlg.open()


def install(app):
    app.mount("/risetra-assets", StaticFiles(directory=ASSETS), name="risetra-assets")

    @ui.page("/")
    def home():
        ui.add_head_html(
            '<link rel="stylesheet" href="/risetra-assets/style.css"><script defer src="/risetra-assets/orb.js"></script>'
        )
        ui.colors(primary="#7651ec")
        workspace = Workspace(app.state.jobs)
        workspace.dark_control = ui.dark_mode(True)
        workspace.root = box("workspace")
        ui.timer(0.01, workspace.init, once=True)

    ui.run_with(
        app,
        title="Risetra AI",
        language="id",
        dark=True,
        tailwind=False,
        show_welcome_message=False,
    )
