import asyncio
import html
import json
import re
from functools import partial
from time import monotonic
from uuid import UUID, uuid4

import httpx
import markdown2
from fastapi import HTTPException
from fastapi.staticfiles import StaticFiles
from nicegui import ui
from pydantic import SecretStr, ValidationError

from app.database.store import Library
from app.orchestrator.planner import AGENTS, SCOUT, Task
from app.report import apa, bibtex, csv_matrix, ieee, markdown
from app.schemas.agent import SourceRef
from app.ui.visual import ASSETS, icon, logo, wave
from scripts.check_ready import probe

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
    "Susun tinjauan dengan Model AI dari sumber yang telah diperiksa dan dibaca.",
    "Bandingkan minimal dua sumber terverifikasi (DOI atau arXiv) menggunakan Model AI.",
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


def render_md(value):
    safe = html.escape(str(value or ""), quote=False)
    safe = re.sub(r"(?m)^(&gt;)", ">", safe)
    rendered = markdown2.markdown(
        safe, extras=["tables", "fenced-code-blocks", "break-on-newline"]
    )
    return re.sub(
        r"""(href|src)=["']\s*(?:javascript|data|vbscript):[^"']*["']""",
        r'\1="#"',
        rendered,
        flags=re.IGNORECASE,
    )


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
        self.history_query = ""
        self.library_query = ""
        self.limit = 5
        self.name = "Peneliti"
        self.dark = True
        self.watch = None
        self.source = "Semua sumber"
        self.sort = "Relevansi"
        self.thread = []
        self.selected = set()
        self.elapsed = None
        self.conn_status = ""
        self.projects = []

    async def init(self):
        values = await ui.run_javascript(
            """const sid = localStorage.risetraSession || sessionStorage.risetra || crypto.randomUUID();
localStorage.risetraSession = sid;
sessionStorage.risetra = sid;
let projects = [];
try { projects = JSON.parse(localStorage.risetraProjects || '[]'); } catch { projects = []; }
if (!projects.some(p => p.id === sid)) {
  projects.unshift({id: sid, name: 'Proyek Utama'});
  localStorage.risetraProjects = JSON.stringify(projects);
}
return [sid, localStorage.risetraTheme||'dark', localStorage.risetraName||'Peneliti', location.hash.slice(1), localStorage.risetraUseAI ?? null, projects];"""
        )
        self.sid = UUID(values[0])
        self.dark = values[1] != "light"
        self.name = values[2][:40].strip() or "Peneliti"
        has_env_key = bool(self.jobs.supervisor.settings.gemini_api_key)
        self.use_ai = (
            values[4] == "1" if values[4] is not None else has_env_key
        )
        self.projects = values[5] if isinstance(values[5], list) else []
        self.conn_status = ""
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
        sig = (job.id, job.revision) if job else None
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
            with box("line wrap"):
                for label, tpl, mode in [
                    (
                        "Ide judul tesis S2",
                        "Cari 8 paper terbaru tentang <topik>, analisis celah riset dan rekomendasikan judul tesis S2",
                        "full",
                    ),
                    (
                        "Tinjauan pustaka + tabel",
                        "Cari 8 paper tentang <topik>, verifikasi DOI dan buat tinjauan pustaka dengan tabel perbandingan",
                        "full",
                    ),
                    (
                        "Analisis research gap",
                        "Cari 8 paper tentang <topik>, bandingkan metode dan temukan celah risetnya",
                        "full",
                    ),
                    (
                        "Cek DOI",
                        "Periksa DOI 10.1038/nature12373",
                        "auto",
                    ),
                ]:

                    def use_template(prompt_text=tpl, target_mode=mode):
                        self.prompt = prompt_text
                        self.mode = target_mode
                        self.execution = "live"
                        self.follow = False
                        self.go("orchestrator")

                    button(label, use_template, "sparkles", "outline")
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
            entry.on("keydown.meta.enter", self.submit)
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
            cfg = self.jobs.supervisor.settings
            label = f"AI aktif · {cfg.gemini_model}" if self.use_ai else "Atur Model AI"
            button(
                label,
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
                    elif row["status"] == "pending":
                        with box("panel line"):
                            icon("loader-circle", "spinning bright")
                            with box("grow"):
                                text("Sub-agen sedang bekerja…", "strong")
                                text(
                                    "Pantau progres berpikir dan menulis di panel kanan atau tab Monitor Agen.",
                                    "tiny muted",
                                )
                    else:
                        text("Proses terputus.", "danger")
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
                        note = job.notes.get(name) if job else None
                        text(note or STATUS.get(status, status), "tiny muted")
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
                        "progress": event.get("message", "Memproses"),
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
            cls = "tiny muted" if d.get("status") == "completed" else "danger"
            text(d["notice"], cls)
        if d["status"] == "needs_context":
            text("Belum ada sumber terbaru. Jalankan pencarian dahulu.", "muted")
        if d["status"] == "clarify":
            text("Gunakan kata kerja seperti cari, baca, atau bandingkan.", "muted")
        if d["status"] == "planned":
            for i, b in enumerate(d.get("plan", []), 1):
                text(f"{i}. " + " + ".join(NAMES[a] for a in b), "panel")
        usage = d.get("usage") or {}
        for key, r in d.get("results", {}).items():
            status = r["status"]
            tag_cls = (
                "tag success"
                if status == "completed"
                else "tag danger"
                if status == "failed"
                else "tag"
            )
            with box("panel stack"):
                with box("between wrap"):
                    with box("line"):
                        badge(AGENTS.index(key)) if key in AGENTS else icon("bot", "bright")
                        text(NAMES[key], "big")
                        text(STATUS.get(status, status), tag_cls)
                        if key in usage:
                            u = usage[key]
                            u_label = f"{u.get('seconds', 0)} dtk"
                            if u.get("total_tokens"):
                                u_label = f"{u['total_tokens']:,} token · {u_label}"
                            text(u_label, "tiny muted")
                    button(
                        "Salin",
                        partial(self.copy_text, r["message"], f"Hasil {NAMES[key]}"),
                        "file-text",
                        "outline",
                    )
                ui.html(render_md(r["message"]), sanitize=False).classes("readable prose-md")
        if d.get("papers"):
            with box("panel rows"):
                with box("between wrap"):
                    section("Paper terpilih")
                    if row["execution"] == "live":

                        def save_all(items=d["papers"]):
                            added = 0
                            for item in items:
                                ref = item.get("doi") or item.get("url") or item["title"]
                                if ref not in self.saved:
                                    self.bookmarks.toggle(item)
                                    added += 1
                            self.refresh()
                            ui.notify(f"{added} paper baru disimpan ke Pustaka.")
                            self.render()

                        button("Simpan semua", save_all, "bookmark", "link")
                text(self.paper_stats(d["papers"]), "tiny muted")
                for i, p in enumerate(d["papers"], 1):
                    with (
                        ui.element("button")
                        .classes("item")
                        .on("click", partial(self.detail, p, row["execution"], i))
                    ):
                        icon("file-text", "bright")
                        with box("grow"):
                            text(f"[{i}] " + p["title"], "strong")
                            text(self.meta(p), "tiny muted")
                        icon("chevron-right", "small")
        with box("line wrap"):
            button(
                "Salin semua hasil",
                partial(self.copy_text, markdown(row), "Laporan Markdown"),
                "file-text",
                "outline",
            )
            button(
                "Unduh laporan Markdown",
                partial(self.export, row),
                "download",
                "outline",
            )
            if d.get("papers"):
                button(
                    "Unduh BibTeX (.bib)",
                    partial(self.export_bib, d["papers"], f"Risetra-{row['id']}.bib"),
                    "download",
                    "outline",
                )
                button(
                    "Unduh Matriks CSV",
                    partial(self.export_csv, d["papers"], f"Risetra-matriks-{row['id']}.csv"),
                    "download",
                    "outline",
                )
            if not self.active():
                button(
                    "Jalankan ulang",
                    partial(self.rerun, row),
                    "play",
                    "outline",
                )
        if d.get("papers") and not self.active() and row["execution"] == "live":
            with box("line wrap"):
                for label, instr, target_mode in [
                    (
                        "Buat tabel perbandingan",
                        "Buat tinjauan pustaka lengkap dengan tabel perbandingan metode, dataset, hasil, dan batasan dari sumber sebelumnya.",
                        "review_writer",
                    ),
                    (
                        "Cari ide judul tesis",
                        "Dari sumber sebelumnya, rekomendasikan 3-5 judul tesis S2 beserta celah riset, novelty, metode, dan datasetnya.",
                        "gap_finder",
                    ),
                    (
                        "Ulangi Gap Finder",
                        "Analisis celah riset mendalam dari sumber sebelumnya.",
                        "gap_finder",
                    ),
                ]:
                    button(
                        label,
                        partial(self.followup, instr, target_mode),
                        "arrow-right",
                        "link",
                    )

    def paper_stats(self, papers):
        verified = sum(p.get("verification") == "metadata_match" for p in papers)
        cited = sum(p.get("cited_by") is not None for p in papers)
        full_pdf = sum(
            any("hlm. " in e for e in (p.get("evidence") or ())) for p in papers
        )
        retracted = sum(bool(p.get("retracted")) for p in papers)
        parts = [
            f"{len(papers)} paper",
            f"{verified} terverifikasi",
            f"{cited} punya sitasi",
            f"{full_pdf} PDF penuh",
        ]
        if retracted:
            parts.append(f"{retracted} peringatan retracted")
        return " · ".join(parts)

    def rerun(self, row):
        self.prompt = row["instruction"]
        self.execution = row["execution"]
        self.mode = "full" if self.use_ai and row["execution"] == "live" else "auto"
        self.follow = False
        self.files = {}
        self.submit()

    def followup(self, instruction, target_mode):
        self.prompt = instruction
        self.execution = "live"
        self.mode = target_mode
        self.follow = True
        self.files = {}
        self.submit()

    def export_bib(self, papers, filename="Risetra-library.bib"):
        ui.download.content(bibtex(papers), filename, "application/x-bibtex")

    def export_csv(self, papers, filename="Risetra-matriks.csv"):
        ui.download.content(csv_matrix(papers), filename, "text/csv; charset=utf-8")

    def copy_text(self, value, label):
        ui.run_javascript(f"navigator.clipboard.writeText({json.dumps(value)})")
        ui.notify(f"{label} disalin.")

    def meta(self, p):
        ev = p.get("evidence") or ()
        ev_label = "PDF penuh" if any("hlm. " in e for e in ev) else ("Abstrak" if ev else None)
        parts = [p["origin"], p["year"], VER[p["verification"]], ev_label]
        if p.get("venue"):
            parts.append(p["venue"])
        if p.get("cited_by") is not None:
            parts.append(f"{p['cited_by']} sitasi")
        if p.get("retracted"):
            parts.append("Ditarik (retracted)")
        return " · ".join(str(i) for i in parts if i)

    def detail(self, p, mode="live", index=1):
        with ui.dialog() as dlg, box("modal panel stack"):
            with box("between"):
                text("Detail paper", "title")
                button("", dlg.close, "x", "iconbtn", "Tutup")
            text(p["title"], "big")
            text(self.meta(p), "danger" if p.get("retracted") else "bright")
            if p.get("audit_note"):
                text(p["audit_note"], "tiny muted")
            if p["authors"]:
                text(", ".join(p["authors"]), "muted")
            if p["doi"]:
                text("DOI " + p["doi"])
            if p["url"]:
                ui.link("Buka sumber ↗", p["url"], new_tab=True).classes("bright")
            with box("line wrap"):
                button("Salin APA", partial(self.copy_text, apa(p), "Sitasi APA"), cls="outline")
                button("Salin IEEE", partial(self.copy_text, ieee(p, index), "Sitasi IEEE"), cls="outline")
                button("Unduh .bib", partial(self.export_bib, [p], "paper.bib"), "download", "outline")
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
                text("Ringkasan AI", "strong")
                ui.html(render_md(p["analysis"]), sanitize=False).classes("readable prose-md")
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
                ui.select([3, 5, 8, 10, 15, 20], label="Jumlah").bind_value(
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
                with box("between wrap section"):
                    with box("line wrap"):
                        for src in ["Semua sumber", *sorted({p["origin"] for p in papers})]:

                            def match(value=src):
                                self.source = value
                                self.render()

                            button(
                                src,
                                match,
                                cls="primary" if self.source == src else "outline",
                            )
                    def resort(e):
                        if e.value != self.sort:
                            self.sort = e.value
                            self.render()

                    ui.select(
                        ["Relevansi", "Sitasi terbanyak", "Terbaru"],
                        label="Urutkan",
                        value=self.sort,
                        on_change=resort,
                    ).props("outlined dense").style("max-width:170px")
            filtered = [p for p in papers if self.source in ("Semua sumber", p["origin"])]
            if self.sort == "Sitasi terbanyak":
                filtered.sort(key=lambda p: p.get("cited_by") or 0, reverse=True)
            elif self.sort == "Terbaru":
                filtered.sort(key=lambda p: p.get("year") or 0, reverse=True)
            self.papers(filtered)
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
                text(self.paper_stats(list(self.saved.values())), "tiny muted")
                with box("line wrap"):
                    button(
                        "Unduh semua .bib",
                        partial(self.export_bib, list(self.saved.values())),
                        "download",
                        "outline",
                    )
                    button(
                        "Unduh Matriks CSV",
                        partial(self.export_csv, list(self.saved.values())),
                        "download",
                        "outline",
                    )
                    button("Analisis pilihan", self.compare, "network", "primary")
            def on_lib_filter(e):
                self.library_query = e.value or ""
                draw_library()

            field("Filter judul, penulis, atau venue…", self.library_query).on_value_change(
                on_lib_filter
            )
            list_box = box("stack")

            def draw_library():
                list_box.clear()
                lq = self.library_query.strip().lower()
                items = [
                    p
                    for p in self.saved.values()
                    if not lq
                    or lq
                    in (
                        p.get("title", "")
                        + " "
                        + " ".join(p.get("authors") or [])
                        + " "
                        + p.get("venue", "")
                    ).lower()
                ]
                with list_box:
                    if items:
                        self.papers(items)
                    else:
                        text("Tidak ada paper yang cocok dengan filter.", "muted")

            draw_library()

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

    def history_rows(self, rows, allow_delete=False):
        with box("panel rows"):
            for r in rows:
                with box("between line"):
                    with (
                        ui.element("button")
                        .classes("item grow")
                        .on("click", partial(self.reopen, r["id"]))
                    ):
                        with box("badge t2"):
                            icon("file-text")
                        with box("grow"):
                            text(short(r["instruction"], 77), "strong")
                            text(EXEC[r["execution"]], "tiny muted")
                        st_cls = (
                            "tag success"
                            if r["status"] == "completed"
                            else "tag danger"
                            if r["status"] in ("failed", "cancelled", "interrupted")
                            else "tag"
                        )
                        text(STATUS.get(r["status"], r["status"]), st_cls)
                        text(r["created"].strftime("%d/%m · %H:%M UTC"), "wide muted tiny")
                        icon("chevron-right", "small")
                    if allow_delete and (not self.active() or str(self.active().id) != r["id"]):

                        def delete_one(jid=r["id"]):
                            self.jobs.history.delete(self.sid, jid)
                            if self.current == jid:
                                self.current = None
                            if self.search_id == jid:
                                self.search_id = None
                            self.refresh()
                            self.render()

                        button("", delete_one, "trash-2", "iconbtn danger", "Hapus riwayat")

    def history(self):
        text("Riwayat riset", "title")
        text("Buka tugas untuk membaca hasil atau mengunduh laporannya.", "muted")
        with box("line section wrap"):
            for k, name in {"Semua": "Semua", **EXEC}.items():

                def choose(value=k):
                    self.filter = value
                    self.render()

                button(name, choose, cls="primary" if self.filter == k else "outline")
        def on_hist_filter(e):
            self.history_query = e.value or ""
            draw_history()

        field("Cari instruksi di riwayat…", self.history_query).on_value_change(
            on_hist_filter
        )
        list_box = box("stack")

        def draw_history():
            list_box.clear()
            hq = self.history_query.strip().lower()
            rows = [
                r
                for r in self.rows
                if self.filter in ("Semua", r["execution"])
                and (not hq or hq in r["instruction"].lower())
            ]
            with list_box:
                if rows:
                    self.history_rows(rows, allow_delete=True)
                else:
                    text("Belum ada riset pada kategori ini.", "panel muted")

        draw_history()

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
                    cfg = self.jobs.supervisor.settings
                    endpoint = cfg.gemini_base_url or "Google Gemini native"
                    text("Model AI", "big")
                    fb = f" · Cadangan: {cfg.gemini_fallback_model}" if cfg.gemini_fallback_model else ""
                    text(
                        f"Endpoint aktif: {endpoint} · Model: {cfg.gemini_model}{fb}",
                        "tiny bright",
                    )
                    text(
                        "Status API key .env: terisi"
                        if cfg.gemini_api_key
                        else "Status API key .env: kosong",
                        "tiny muted",
                    )
                    text(
                        "Jika aktif, instruksi dan cuplikan dikirim ke endpoint AI di atas. Hindari data sensitif. Kunci manual hanya disimpan di memori tab.",
                        "muted",
                    )
                    key = ui.input(
                        placeholder="API key manual (opsional, menimpa .env)",
                        password=True,
                        password_toggle_button=True,
                    ).props("outlined autocomplete=off maxlength=256")

                    def save_toggle(e):
                        ui.run_javascript(
                            f"localStorage.risetraUseAI={'1' if e.value else '0'}"
                        )

                    ui.switch("Aktifkan AI").bind_value(self, "use_ai").on_value_change(
                        save_toggle
                    )
                    text(
                        "Kunci manual tersimpan di memori."
                        if self.key
                        else "Tanpa kunci manual, sistem memakai GEMINI_API_KEY dari .env.",
                        "tiny muted",
                    )
                    status_label = text(
                        getattr(self, "conn_status", ""),
                        "tiny success"
                        if getattr(self, "conn_status", "").startswith("OK")
                        else "tiny muted",
                    )

                    async def test_conn():
                        status_label.set_text("Menguji koneksi…")
                        effective = (
                            cfg.model_copy(update={"gemini_api_key": SecretStr(self.key)})
                            if self.key
                            else cfg
                        )

                        def run_probe():
                            with httpx.Client(timeout=10, follow_redirects=False) as client:
                                return probe(client, "Gemini", effective)

                        result = await asyncio.to_thread(run_probe)
                        self.conn_status = f"{result} ({endpoint})"
                        status_label.set_text(self.conn_status)
                        status_label.classes(
                            replace="tiny success" if result == "OK" else "tiny danger"
                        )

                    def apply():
                        if not key.value.strip():
                            return ui.notify("Masukkan kunci dahulu.")
                        self.key = key.value.strip()
                        self.use_ai = True
                        key.value = ""
                        self.conn_status = "Kunci manual diterapkan. Klik Uji koneksi untuk mengecek."
                        ui.run_javascript("localStorage.risetraUseAI='1'")
                        self.render()

                    def clear():
                        self.key = ""
                        self.use_ai = False
                        key.value = ""
                        self.conn_status = ""
                        ui.run_javascript("localStorage.risetraUseAI='0'")
                        self.render()

                    with box("line wrap"):
                        button("Terapkan kunci", apply, "key-round", "primary")
                        button("Uji koneksi", test_conn, "shield-check", "outline")
                        button("Hapus kunci", clear, "x", "outline")
            with box("panel stack"):
                text("Proyek riset (tersimpan permanen)", "big")
                text(
                    "ID sesi sekarang disimpan di browser ini sehingga riwayat dan Pustaka tetap bisa diakses meski tab ditutup.",
                    "muted",
                )
                new_proj = field("Nama proyek baru (mis. Tesis CV)")

                def save_projects():
                    ui.run_javascript(
                        f"localStorage.risetraProjects={json.dumps(json.dumps(self.projects))};"
                        f"localStorage.risetraSession={json.dumps(str(self.sid))};"
                        f"sessionStorage.risetra={json.dumps(str(self.sid))};"
                    )

                def switch_project(pid):
                    if self.active():
                        return ui.notify("Hentikan tugas aktif sebelum ganti proyek.")
                    self.sid = UUID(pid)
                    self.bookmarks = Library(self.jobs.history.engine, self.sid)
                    self.current = None
                    self.search_id = None
                    self.thread = []
                    self.selected.clear()
                    save_projects()
                    self.refresh()
                    if self.rows:
                        self.current = self.rows[0]["id"]
                        self.thread = [self.current]
                    ui.notify("Berpindah ke proyek dipilih.")
                    self.render()

                def create_project():
                    if self.active():
                        return ui.notify("Hentikan tugas aktif sebelum membuat proyek baru.")
                    title = (new_proj.value or "").strip()[:40]
                    if not title:
                        return ui.notify("Isi nama proyek dahulu.")
                    pid = str(uuid4())
                    self.projects.insert(0, {"id": pid, "name": title})
                    new_proj.value = ""
                    switch_project(pid)

                button("Buat proyek baru", create_project, "plus", "outline")
                for proj in self.projects[:10]:
                    is_curr = proj["id"] == str(self.sid)
                    with box("between line"):
                        text(
                            proj["name"] + (" (aktif)" if is_curr else ""),
                            "strong bright" if is_curr else "muted",
                        )
                        if not is_curr:
                            button("Buka", partial(switch_project, proj["id"]), cls="outline")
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
                ui.run_javascript("localStorage.removeItem('risetraUseAI');location.reload()")

            with box("line"):
                button("Batal", dlg.close, cls="outline")
                button("Ya, hapus", clear, "trash-2", "danger outline")
        dlg.open()


def install(app):
    app.mount("/risetra-assets", StaticFiles(directory=ASSETS), name="risetra-assets")

    @ui.page("/")
    def home():
        ui.add_head_html(
            '<link rel="stylesheet" href="/risetra-assets/style.css?v=2"><script defer src="/risetra-assets/orb.js"></script>'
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
