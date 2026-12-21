import asyncio
import json
from dataclasses import dataclass, field
from time import monotonic
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Header, HTTPException, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse

from app.database.store import History
from app.orchestrator.planner import Task
from app.orchestrator.runtime import observer
from app.report import markdown

Session = Annotated[UUID, Header(alias="X-Session-ID")]


@dataclass
class Job:
    sid: UUID
    started: float = field(default_factory=monotonic)
    id: UUID = field(default_factory=uuid4)
    events: list = field(default_factory=list)
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    agents: dict = field(default_factory=dict)
    notes: dict = field(default_factory=dict)
    usage: dict = field(default_factory=dict)
    revision: int = 0
    worker: asyncio.Task | None = None
    cancelled: bool = False
    finished: bool = False

    def emit(self, event):
        self.revision += 1
        if event["kind"] == "note":
            self.notes[event["agent"]] = event["message"]
            self.changed.set()
            return
        if event["kind"] == "usage":
            agent = event["agent"]
            prev = self.usage.get(
                agent,
                {
                    "model": event["model"],
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                    "seconds": 0.0,
                    "calls": 0,
                },
            )
            self.usage[agent] = {
                "model": event["model"],
                "prompt_tokens": prev["prompt_tokens"] + event["prompt_tokens"],
                "completion_tokens": prev["completion_tokens"] + event["completion_tokens"],
                "total_tokens": prev["total_tokens"] + event["total_tokens"],
                "seconds": round(prev["seconds"] + event["seconds"], 2),
                "calls": prev["calls"] + 1,
            }
            self.changed.set()
            return
        if event["kind"] == "plan":
            self.agents = {
                agent: "waiting" for batch in event["batches"] for agent in batch
            }
        if event["kind"] == "agent":
            self.agents[event["agent"]] = event["state"]
            if event["state"] != "running":
                self.notes.pop(event["agent"], None)
        if event["kind"] == "retry":
            for name in event["agents"]:
                self.agents[name] = "retrying"
                self.notes.pop(name, None)
        if event["kind"] == "end":
            self.finished = True
            self.notes.clear()
            for name, state in self.agents.items():
                if state in {"running", "waiting", "retrying"}:
                    self.agents[name] = "cancelled" if self.cancelled else "skipped"
        done = sum(state == "completed" for state in self.agents.values())
        self.events.append(
            dict(
                event,
                seconds=round(monotonic() - self.started, 2),
                agents_state=self.agents.copy(),
                done=done,
                total=len(self.agents),
            )
        )
        self.changed.set()


class Jobs:
    def __init__(self, supervisor, store):
        self.supervisor = supervisor
        self.history = History(store)
        self.supervisor.restore_sources = self._restore_sources
        self.slots = asyncio.Semaphore(3)
        self.active = {}
        self.runners = set()

    def _restore_sources(self, sid, execution):
        from app.schemas.agent import SourceRef

        raw = self.history.latest_sources(sid, execution)
        out = []
        for item in raw:
            try:
                out.append(SourceRef.model_validate(item))
            except Exception:
                continue
        return tuple(out)

    def reserve(self, sid):
        if sid in self.active:
            raise HTTPException(409, "Sesi ini masih menjalankan tugas.")
        if len(self.active) >= 12:
            raise HTTPException(429, "Antrean penuh. Coba lagi nanti.")

    async def direct(self, t):
        self.reserve(t.session_id)
        self.active[t.session_id] = None
        try:
            async with self.slots:
                return await self.supervisor.run(t)
        finally:
            self.active.pop(t.session_id, None)

    def start(self, t):
        self.reserve(t.session_id)
        job = Job(t.session_id)
        self.history.begin(job.id, t)
        self.active[job.sid] = job
        job.emit({"kind": "queued"})
        runner = asyncio.create_task(self.run(job, t))
        self.runners.add(runner)
        runner.add_done_callback(self.runners.discard)
        return job

    def job_timeout(self, task):
        if task.execution == "live" and task.use_gemini:
            if task.mode == "manual":
                return max(180, self.supervisor.settings.gemini_agent_timeout + 30)
            return 3 * self.supervisor.settings.gemini_agent_timeout + 80
        return 180

    async def work(self, job, t):
        async with self.slots:
            job.emit({"kind": "running"})
            token = observer.set(job.emit)
            try:
                async with asyncio.timeout(self.job_timeout(t)):
                    return await self.supervisor.run(t)
            finally:
                observer.reset(token)

    async def run(self, job, t):
        result = {"status": "cancelled"}
        try:
            if not job.cancelled:
                job.worker = asyncio.create_task(self.work(job, t))
                result = jsonable_encoder(await job.worker)
        except asyncio.CancelledError:
            job.cancelled = True
        except HTTPException as exc:
            result = {"status": "failed", "notice": str(exc.detail)}
        except TimeoutError:
            result = {
                "status": "failed",
                "notice": f"Batas waktu tugas {self.job_timeout(t):g} detik tercapai.",
            }
        except Exception:
            result = {"status": "failed", "notice": "Gagal memproses tugas."}
        finally:
            if job.cancelled:
                result = {"status": "cancelled"}
            job.emit({"kind": "end", "status": result["status"]})
            result.update(
                job_id=str(job.id),
                execution=t.execution,
                activity=job.events,
                usage=job.usage,
            )
            # Simpan daftar sumber gabungan satu kali saja.
            for entry in result.get("results", {}).values():
                entry.pop("sources", None)
            try:
                self.history.finish(job.id, result)
            finally:
                self.active.pop(job.sid, None)

    def stop(self, job):
        job.cancelled = True
        if job.worker:
            job.worker.cancel()

    async def close(self):
        for job in list(self.active.values()):
            if job:
                self.stop(job)
        if self.runners:
            await asyncio.gather(*self.runners, return_exceptions=True)

    def get(self, sid, jid):
        row = self.history.get(sid, jid)
        if not row:
            raise HTTPException(404, "Tugas tidak ditemukan.")
        return row

    def clear(self, sid):
        if sid in self.active:
            raise HTTPException(409, "Hentikan tugas dahulu.")
        self.history.clear(sid)
        sup = self.supervisor
        sup.memo.clear(sid)
        for items in (sup.memory, sup.documents.items):
            for key in list(items):
                if key[0] == sid:
                    del items[key]


async def stream(job, events, offset):
    while True:
        while offset < len(events):
            payload = json.dumps(events[offset], ensure_ascii=False)
            offset += 1
            yield f"id: {offset}\ndata: {payload}\n\n"
        if not job or job.finished:
            return
        job.changed.clear()
        try:
            await asyncio.wait_for(job.changed.wait(), 10)
        except TimeoutError:
            yield ": ping\n\n"


def mount(app):
    @app.post("/jobs", status_code=202)
    async def start(payload: Task):
        j = app.state.jobs.start(payload)
        return {"id": j.id, "session_id": j.sid}

    @app.get("/history")
    async def history(session: Session):
        return app.state.jobs.history.list(session)

    @app.delete("/history")
    async def clear(session: Session):
        app.state.jobs.clear(session)
        return {"cleared": True}

    @app.get("/jobs/{jid}")
    async def result(jid: UUID, session: Session):
        row = app.state.jobs.get(session, jid)
        return row["result"] or {"status": row["status"]}

    @app.get("/jobs/{jid}/events")
    async def events(
        jid: UUID, session: Session, last_event_id: int = Header(default=0, ge=0)
    ):
        jobs = app.state.jobs
        row = jobs.get(session, jid)
        job = jobs.active.get(session)
        if not job or job.id != jid:
            job = None
        log = (
            job.events
            if job
            else (row["result"] or {}).get(
                "activity", [{"kind": "end", "status": row["status"]}]
            )
        )
        return StreamingResponse(
            stream(job, log, last_event_id),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @app.post("/jobs/{jid}/cancel")
    async def cancel(jid: UUID, session: Session):
        jobs = app.state.jobs
        jobs.get(session, jid)
        job = jobs.active.get(session)
        if not job or job.id != jid or (job.worker and job.worker.done()):
            raise HTTPException(409, "Tugas sudah berakhir.")
        jobs.stop(job)
        return {"status": "cancelling"}

    @app.get("/jobs/{jid}/report")
    async def report(jid: UUID, session: Session):
        row = app.state.jobs.get(session, jid)
        if row["status"] == "pending":
            raise HTTPException(409, "Tugas belum selesai.")
        return Response(
            markdown(row),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="Risetra-{jid}.md"'},
        )
