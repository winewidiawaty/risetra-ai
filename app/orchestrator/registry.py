import asyncio
from pathlib import Path

import yaml
from pydantic import TypeAdapter

from app.agents.base_agent import BaseAgent
from app.core.config import ROOT
from app.schemas.agent import AgentManifest, AgentRequest, AgentResponse


class UnknownAgent(LookupError):
    pass


class AgentUnavailable(RuntimeError):
    pass


class AgentRegistry:
    def __init__(self, path: Path = ROOT / "registry/agents.yaml"):
        items = TypeAdapter(list[AgentManifest]).validate_python(
            yaml.safe_load(path.read_text(encoding="utf-8"))
        )
        self.manifests = {item.id: item for item in items}
        if not items or len(items) != len(self.manifests):
            raise ValueError("Daftar agen kosong atau ID agen berulang")
        self._agents: dict[str, BaseAgent] = {}

    def get(self, agent_id: str) -> AgentManifest:
        if agent_id not in self.manifests:
            raise UnknownAgent(agent_id)
        return self.manifests[agent_id]

    def register(self, agent: BaseAgent) -> None:
        self.get(agent.id)
        if agent.id in self._agents:
            raise ValueError("Agen sudah aktif")
        self._agents[agent.id] = agent

    def ready(self, agent_id: str) -> bool:
        return agent_id in self._agents

    async def execute(
        self, request: AgentRequest, timeout: float = 30
    ) -> AgentResponse:
        self.get(request.agent_id)
        if not self.ready(request.agent_id):
            raise AgentUnavailable(request.agent_id)
        async with asyncio.timeout(timeout):
            result = AgentResponse.model_validate(
                await self._agents[request.agent_id].run(request)
            )
        if (result.trace_id, result.agent_id) != (request.trace_id, request.agent_id):
            raise ValueError("Identitas respons berbeda dari permintaan")
        return result
