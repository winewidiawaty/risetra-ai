import asyncio
import re
from time import monotonic
from typing import TypedDict
from uuid import uuid4

from langgraph.graph import END, START, StateGraph

from app.agents.common import task
from app.orchestrator.demo import DemoAgent
from app.orchestrator.planner import (
    AGENTS,
    AUDIT,
    GAP,
    READ,
    SCOUT,
    WRITE,
    Task,
    classify,
    plan,
    route,
)
from app.orchestrator.registry import AgentRegistry
from app.orchestrator.runtime import Memo, cache_scope, current_agent, emit
from app.schemas.agent import AgentRequest, AgentResponse, SourceRef
from app.tools.documents import Documents, from_arxiv


class State(TypedDict, total=False):
    request: AgentRequest
    mode: str
    execution: str
    targets: list[str]
    batches: list[list[str]]
    pending: list[str]
    index: int
    retries: int
    results: dict[str, AgentResponse]
    sources: tuple[SourceRef, ...]
    events: list[dict]
    status: str


class Supervisor:
    def __init__(self, registry, settings):
        self.live = registry
        self.documents = Documents()
        self.demo = AgentRegistry()
        for name in AGENTS:
            self.demo.register(DemoAgent(name))
        self.settings = settings
        self.memory = {}
        self.memo = Memo()
        self.active = set()
        self.restore_sources = None
        graph = StateGraph(State)
        graph.add_node("planner", self.prepare)
        graph.add_node("executor", self.execute)
        graph.add_node("evaluator", self.evaluate)
        graph.add_node("replan", self.replan)
        graph.add_edge(START, "planner")
        graph.add_conditional_edges(
            "planner", lambda s: "executor" if s["status"] == "running" else END
        )
        graph.add_edge("executor", "evaluator")
        graph.add_conditional_edges(
            "evaluator",
            lambda s: {"running": "executor", "retry": "replan"}.get(s["status"], END),
        )
        graph.add_edge("replan", "executor")
        self.graph = graph.compile()

    async def prepare(self, s):
        batches = plan(s["targets"], s["mode"] == "manual", bool(s["sources"]))
        status = "planned" if s["execution"] == "plan" else "running"
        if s["execution"] == "live" and any(
            not self.live.ready(a) for b in batches for a in b
        ):
            status = "unavailable"
        emit("plan", batches=batches)
        return dict(batches=batches, index=0, pending=batches[0], status=status)

    async def execute(self, s):
        registry = self.demo if s["execution"] == "demo" else self.live
        previous = list(s["request"].context) + [
            s["results"][a].message
            for batch in s["batches"][: s["index"]]
            for a in batch
        ]
        if SCOUT in s["pending"] and s["retries"]:
            previous.append(
                ["Gunakan sinonim kata kunci.", "Coba padanan bahasa Inggris."][
                    s["retries"] - 1
                ]
            )

        async def call(name):
            req = s["request"].model_copy(
                update={
                    "agent_id": name,
                    "sources": s["sources"],
                    "context": tuple(previous),
                }
            )
            emit("agent", agent=name, state="running")
            agent_token = current_agent.set(name)
            try:
                uses_gemini = (
                    s["execution"] == "live"
                    and task.get().use_gemini
                    and name in (SCOUT, READ, WRITE, GAP)
                )
                result = (
                    await registry.execute(
                        req, timeout=self.settings.gemini_agent_timeout
                    )
                    if uses_gemini
                    else await registry.execute(req)
                )
            except Exception:
                result = AgentResponse(
                    trace_id=req.trace_id,
                    agent_id=name,
                    status="failed",
                    message="Eksekusi gagal atau melewati batas waktu.",
                )
            finally:
                current_agent.reset(agent_token)

            emit("agent", agent=name, state=result.status)
            return result

        if (
            s["execution"] == "live"
            and task.get().use_gemini
            and set(s["pending"]) == {WRITE, GAP}
        ):
            # Avoid concurrent requests to the same Gemini model within one run.
            responses = [await call(name) for name in s["pending"]]
        else:
            responses = await asyncio.gather(*(call(name) for name in s["pending"]))
        results = {**s["results"], **{r.agent_id: r for r in responses}}
        event = {
            "step": s["index"] + 1,
            "agents": {r.agent_id: r.status for r in responses},
        }
        return dict(results=results, events=s["events"] + [event])

    def evaluate(self, s):
        failed = []
        sources = s["sources"]
        for name in s["pending"]:
            r = s["results"][name]
            if r.status != "completed" or (name == SCOUT and not r.sources):
                failed.append(name)
            elif name == SCOUT:
                sources = r.sources
        # Gabungkan hasil paralel sesuai urutan sumber masukan.
        if s["execution"] == "live" and (READ in s["pending"] or AUDIT in s["pending"]):
            for agent in (AUDIT, READ):
                if agent not in s["pending"]:
                    continue
                out = s["results"][agent].sources
                if len(out) != len(sources):
                    continue
                if agent == AUDIT:
                    sources = out
                else:
                    sources = tuple(
                        p.model_copy(
                            update={"analysis": r.analysis, "evidence": r.evidence}
                        )
                        for p, r in zip(sources, out)
                    )
        if failed:
            if s["retries"] < 2 and all(s["results"][a].retryable for a in failed):
                return dict(status="retry", pending=failed, sources=sources)
            return dict(
                sources=sources,
                status="partial"
                if any(
                    r.status != "failed" and a not in failed
                    for a, r in s["results"].items()
                )
                or any(r.status == "partial" for r in s["results"].values())
                else "failed",
            )
        index = s["index"] + 1
        if index == len(s["batches"]):
            return dict(status="completed", sources=sources)
        return dict(
            status="running", index=index, pending=s["batches"][index], sources=sources
        )

    async def replan(self, s):
        emit("retry", agents=s["pending"])
        await asyncio.sleep(0.25 * (2 ** s["retries"]))
        return dict(
            retries=s["retries"] + 1,
            events=s["events"] + [{"retry": s["pending"]}],
            status="running",
        )

    async def run(self, t: Task):
        sid = t.session_id
        if sid in self.active:
            return {"status": "busy", "session_id": sid}
        self.active.add(sid)
        token = task.set(t)
        scope = cache_scope.set((self.memo, sid, t.execution))
        try:
            return await self._run(t)
        finally:
            cache_scope.reset(scope)
            task.reset(token)
            self.active.discard(sid)

    async def _run(self, t):
        key = (t.session_id, t.execution)
        now = monotonic()
        self.memory = {k: v for k, v in self.memory.items() if v[0] > now}
        sources = self.memory.get(key, (0, ()))[1] if t.follow_up else ()
        prior = self.memory[key][2] if t.follow_up and key in self.memory else ()
        if t.follow_up and not sources and self.restore_sources:
            sources = self.restore_sources(t.session_id, t.execution)
        arxiv = re.search(
            r"https://arxiv\.org/(?:abs|pdf)/(\d{4}\.\d{4,5}(?:v\d+)?)", t.instruction
        )
        if t.execution == "live" and not t.follow_up:
            if t._library_sources:
                sources = t._library_sources
            elif t.document_ids:
                sources = self.documents.get(t)
            elif arxiv:
                sources = (await from_arxiv(arxiv[1]),)
            else:
                found = re.search(r"10\.\d{4,9}/[^\s<>]+", t.instruction)
                doi = t.doi or (found[0].rstrip(".,;") if found else None)
                if doi:
                    sources = (
                        SourceRef(
                            origin="DOI", title=t.expected_title.strip() or doi, doi=doi
                        ),
                    )
        base = dict(
            trace_id=uuid4(),
            session_id=t.session_id,
            execution=t.execution,
            reused_messages=len(prior),
            reused_sources=len(sources) if t.follow_up else 0,
            router=t.mode,
            notice="",
        )
        if t.follow_up and not sources:
            return dict(base, status="needs_context")
        if t.mode == "full":
            targets = list(AGENTS)
        elif t.mode == "manual":
            targets = [t.agent]
        else:
            targets = []
            if t.use_gemini:
                targets, base["notice"] = await classify(t, self.settings)
            base["router"] = "gemini" if targets else "local"
            targets = targets or route(t.instruction)
            if base["router"] == "local" and targets and base["notice"]:
                base["notice"] = f"Dialihkan ke router lokal ({base['notice']})."
        if (
            t.mode == "auto"
            and sources
            and not t.follow_up
            and (not targets or targets == [SCOUT])
        ):
            targets = [READ] if sources[0].origin == "PDF" else [AUDIT]
        if not targets:
            return dict(base, status="clarify")
        request = AgentRequest(
            session_id=t.session_id,
            trace_id=base["trace_id"],
            agent_id=targets[0],
            instruction=t.instruction,
            context=prior,
        )
        state = await self.graph.ainvoke(
            dict(
                request=request,
                targets=targets,
                mode=t.mode,
                execution=t.execution,
                sources=sources,
                events=[],
                results={},
                retries=0,
            ),
            config={"recursion_limit": 24},
        )
        if state["status"] in {"completed", "partial"} and state["sources"]:
            if len(self.memory) >= 128 and key not in self.memory:
                del self.memory[min(self.memory, key=lambda k: self.memory[k][0])]
            summary = tuple(
                f"{a} · {r.message[:700]}"
                for a, r in state["results"].items()
                if r.status == "completed"
            )
            self.memory[key] = (
                monotonic() + 1800,
                state["sources"],
                (prior + summary)[-8:],
            )
        return dict(
            base,
            status=state["status"],
            plan=state["batches"],
            events=state["events"],
            retries=state["retries"],
            results=state["results"],
            papers=state["sources"],
        )
