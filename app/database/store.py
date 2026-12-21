from pathlib import Path
from uuid import uuid4

from sqlalchemy import (
    JSON,
    URL,
    Column,
    DateTime,
    ForeignKey,
    MetaData,
    String,
    Table,
    create_engine,
    delete,
    event,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.schemas.agent import AgentRequest

metadata = MetaData()
sessions = Table(
    "sessions",
    metadata,
    Column("id", String, primary_key=True),
    Column("created_at", DateTime, server_default=func.current_timestamp()),
)
checks = Table(
    "contract_checks",
    metadata,
    Column("id", String, primary_key=True),
    Column("session_id", ForeignKey("sessions.id"), nullable=False),
    Column("trace_id", String, nullable=False, index=True),
    Column("agent_id", String, nullable=False),
    Column("created_at", DateTime, server_default=func.current_timestamp()),
)


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(URL.create("sqlite", database=str(path)))

        @event.listens_for(self.engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _):
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()

        metadata.create_all(self.engine)

    def ping(self):
        with self.engine.connect() as connection:
            connection.execute(select(checks.c.id).limit(1))

    def record(self, request: AgentRequest):
        # Simpan metadata diagnostik saja, tanpa instruksi atau konten dokumen.
        session_id = str(request.session_id)
        with self.engine.begin() as connection:
            connection.execute(
                sqlite_insert(sessions).values(id=session_id).on_conflict_do_nothing()
            )
            connection.execute(
                insert(checks).values(
                    id=str(uuid4()),
                    session_id=session_id,
                    trace_id=str(request.trace_id),
                    agent_id=request.agent_id,
                )
            )


# Payloads never include the Task object, Gemini key or full PDF pages.


research = Table(
    "research_runs",
    metadata,
    Column("id", String, primary_key=True),
    Column("sid", String, index=True, nullable=False),
    Column("instruction", String, nullable=False),
    Column("execution", String, nullable=False),
    Column("status", String, nullable=False),
    Column("result", JSON),
    Column("created", DateTime, server_default=func.current_timestamp()),
)


class History:
    def __init__(self, store):
        self.engine = store.engine
        with self.engine.begin() as conn:
            conn.execute(
                update(research)
                .where(research.c.status == "pending")
                .values(status="interrupted")
            )

    def begin(self, jid, t):
        with self.engine.begin() as conn:
            conn.execute(
                insert(research).values(
                    id=str(jid),
                    sid=str(t.session_id),
                    instruction=t.instruction,
                    execution=t.execution,
                    status="pending",
                )
            )

    def finish(self, jid, result):
        with self.engine.begin() as conn:
            conn.execute(
                update(research)
                .where(research.c.id == str(jid))
                .values(result=result, status=result["status"])
            )

    def list(self, sid):
        c = research.c
        with self.engine.connect() as conn:
            return [
                dict(row)
                for row in conn.execute(
                    select(c.id, c.instruction, c.execution, c.status, c.created)
                    .where(c.sid == str(sid))
                    .order_by(c.created.desc(), research.c.id.desc())
                    .limit(100)
                ).mappings()
            ]

    def get(self, sid, jid):
        with self.engine.connect() as conn:
            return (
                conn.execute(select(research).filter_by(id=str(jid), sid=str(sid)))
                .mappings()
                .first()
            )

    def delete(self, sid, jid):
        with self.engine.begin() as conn:
            conn.execute(
                delete(research).where(
                    research.c.id == str(jid), research.c.sid == str(sid)
                )
            )

    def latest_sources(self, sid, execution):
        c = research.c
        with self.engine.connect() as conn:
            rows = conn.execute(
                select(c.result)
                .where(
                    c.sid == str(sid),
                    c.execution == execution,
                    c.status.in_(("completed", "partial")),
                )
                .order_by(c.created.desc(), c.id.desc())
                .limit(10)
            ).scalars()
            for result in rows:
                papers = (result or {}).get("papers") or []
                if papers:
                    return papers
        return []

    def clear(self, sid):
        with self.engine.begin() as conn:
            conn.execute(delete(research).where(research.c.sid == str(sid)))


bookmarks = Table(
    "bookmarks",
    metadata,
    Column("sid", String, primary_key=True),
    Column("ref", String, primary_key=True),
    Column("paper", JSON, nullable=False),
    Column("created", DateTime, server_default=func.current_timestamp()),
)


class Library:
    def __init__(self, engine, sid):
        self.engine = engine
        self.sid = str(sid)

    def list(self):
        with self.engine.connect() as conn:
            return dict(
                conn.execute(
                    select(bookmarks.c.ref, bookmarks.c.paper)
                    .filter_by(sid=self.sid)
                    .order_by(bookmarks.c.created.desc())
                ).all()
            )

    def toggle(self, paper):
        ref = paper.get("doi") or paper.get("url") or paper["title"]
        with self.engine.begin() as conn:
            deleted = conn.execute(delete(bookmarks).filter_by(sid=self.sid, ref=ref))
            if not deleted.rowcount:
                conn.execute(
                    insert(bookmarks).values(sid=self.sid, ref=ref, paper=paper)
                )
            return not deleted.rowcount

    def clear(self):
        with self.engine.begin() as conn:
            conn.execute(delete(bookmarks).filter_by(sid=self.sid))
