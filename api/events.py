"""The events of a turn as the API sends them: one model per "type" that
rag.agent.turn yields, plus "turn" (first, with the turn's id), "sources" (last,
after the answer) and "error" (last, when the turn failed). Every event is
validated before it is sent, so the browser gets only these shapes, and they are
in the OpenAPI schema for the web app's TypeScript types."""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, TypeAdapter


class Usage(BaseModel):
    model_calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


class TurnStarted(BaseModel):
    """First: the id under which the turn is saved and can be linked."""

    type: Literal["turn"] = "turn"
    id: UUID


class Guard(BaseModel):
    """A screen refused the question before any chat model was called. "injection"
    is the local classifier's refusal (rag.injection)."""

    type: Literal["guard"]
    reason: str


class Clarify(BaseModel):
    """A surname fits several MPs; the answer asks which, naming them."""

    type: Literal["clarify"]
    names: list[str]


class Plan(BaseModel):
    """How the question was routed and split."""

    type: Literal["plan"]
    route: str
    parts: list[str]


class PlanError(BaseModel):
    """Planning failed, so every tool is offered."""

    type: Literal["plan_error"]
    error: str


class SearchedForModel(BaseModel):
    """The model answered without a tool; code runs document search instead."""

    type: Literal["searched_for_model"]


class ToolCall(BaseModel):
    type: Literal["tool_call"]
    name: str
    args: dict[str, Any]


class ToolResult(BaseModel):
    """`content` is what the model read; `artifact` the same data for display."""

    type: Literal["tool_result"]
    name: str
    content: str
    artifact: dict[str, Any] | None = None


class ToolError(BaseModel):
    type: Literal["tool_error"]
    name: str
    content: str
    artifact: dict[str, Any] | None = None


class Preview(BaseModel):
    """The checked answer so far; replaces the last preview, and "" clears it."""

    type: Literal["preview"]
    text: str


class Recite(BaseModel):
    """The answer cited wrongly; the model rewrites it once."""

    type: Literal["recite"]
    reason: str


class Support(BaseModel):
    """A second model read the answer's statements beside the sources they cite
    (rag.support). "unchecked": the check failed, and the answer is shown without
    it. "unsupported": the model rewrites the answer once, or it is withheld."""

    type: Literal["support"]
    status: Literal["supported", "unsupported", "unchecked"]
    statements: int
    unsupported: int = Field(description="How many statements failed the check.")


class Truncated(BaseModel):
    type: Literal["truncated"]


class OverBudget(BaseModel):
    type: Literal["over_budget"]


class Ungrounded(BaseModel):
    """No tool returned anything to answer from; the model's text is withheld."""

    type: Literal["ungrounded"]
    errors: list[str]


class AnswerRejected(BaseModel):
    """The answer failed the link checks or the support check; it is withheld."""

    type: Literal["validation_error"]
    reason: str


class Answer(BaseModel):
    """The answer as shown, replacing any preview, with the turn's usage."""

    type: Literal["answer"]
    text: str
    usage: Usage


class Source(BaseModel):
    url: str
    label: str


class Sources(BaseModel):
    """Last, after "answer": the votes and documents the turn's tools returned,
    each once, for the list under the answer (rag.conversation.sources)."""

    type: Literal["sources"] = "sources"
    items: list[Source]


class Failed(BaseModel):
    """Last, when the turn could not be answered (the model provider, the
    network, the database). The details are logged, not sent."""

    type: Literal["error"] = "error"
    message: str


Event = Annotated[
    TurnStarted
    | Guard
    | Clarify
    | Plan
    | PlanError
    | SearchedForModel
    | ToolCall
    | ToolResult
    | ToolError
    | Preview
    | Recite
    | Support
    | Truncated
    | OverBudget
    | Ungrounded
    | AnswerRejected
    | Answer
    | Sources
    | Failed,
    Field(discriminator="type"),
]
EVENT = TypeAdapter(Event)
