from abc import ABC, abstractmethod

from app.schemas.agent import AgentRequest, AgentResponse


class BaseAgent(ABC):
    id: str

    @abstractmethod
    async def run(self, request: AgentRequest) -> AgentResponse:
        """Kerjakan satu tugas dan pertahankan trace_id serta agent_id."""
