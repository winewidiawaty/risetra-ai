from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints

Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{1,63}$")]
Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
]
Message = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=16000)
]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AgentManifest(Contract):
    id: Identifier
    name: Text
    capabilities: tuple[Identifier, ...] = Field(min_length=1)


class SourceRef(Contract):
    origin: str = "input"
    year: int | None = None
    authors: tuple[str, ...] = ()
    abstract: str = ""
    pages: tuple[str, ...] = Field(default=(), exclude=True, repr=False)
    evidence: tuple[str, ...] = ()
    analysis: str = ""
    cited_by: int | None = None
    venue: str = ""
    audit_note: str = ""
    retracted: bool = False
    title: Text
    doi: str | None = None
    url: HttpUrl | None = None
    verification: Literal["unchecked", "doi_found", "metadata_match", "mismatch"] = (
        "unchecked"
    )


class AgentRequest(Contract):
    context: tuple[Text, ...] = ()
    trace_id: UUID = Field(default_factory=uuid4)
    session_id: UUID
    agent_id: Identifier
    instruction: Text
    document_ids: tuple[UUID, ...] = Field(default=(), max_length=5)
    sources: tuple[SourceRef, ...] = ()


class AgentResponse(Contract):
    retryable: bool = True
    trace_id: UUID
    agent_id: Identifier
    status: Literal["completed", "partial", "failed"]
    message: Message
    sources: tuple[SourceRef, ...] = ()


class StreamEvent(Contract):
    trace_id: UUID
    agent_id: Identifier
    state: Literal["queued", "running", "retrying", "completed", "partial", "failed"]
    progress: int = Field(ge=0, le=100, strict=True)
    message: Text
