from contextvars import ContextVar

from app.orchestrator.planner import Task
from app.schemas.agent import AgentResponse

task: ContextVar[Task] = ContextVar("task")


def reply(req, message, sources=None, status="completed", retryable=False):
    return AgentResponse(
        trace_id=req.trace_id,
        agent_id=req.agent_id,
        message=message[:16000],
        sources=req.sources if sources is None else tuple(sources),
        status=status,
        retryable=retryable,
    )
