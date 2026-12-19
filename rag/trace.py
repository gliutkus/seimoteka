"""What a turn did and how long each step took, for whoever operates it.

A turn makes several model calls (planning, rewriting searches, answering, checking),
runs tools and screens, and any of them can be slow or fail while the turn still ends
well: a fallback model answers, or a search goes on without its rewrites. The events of
a turn say what the user may know. The trace says the rest: one entry for each step, in
the order they ended, with its time, and for a model call its model, tokens and cost.

    with trace.collecting() as steps: ...   # everything inside is recorded

LangChain reports its own runs: a handler is attached to every model and tool call made
inside `collecting`, through a context variable, so no call has to pass it along. Steps
that are not LangChain's use `step`. Entries hold no question, answer or passage text;
an error is kept as its type and the start of its message.

rag.turnlog stores the trace with the turn in query_log, also when the turn failed.
"""

from __future__ import annotations

import contextlib
import contextvars
import time
from collections.abc import Iterator

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.tracers.context import register_configure_hook

ERROR_CHARS = 200
# The structured replies rag.query and rag.support ask for, by what they are for.
# A model call that asks for none of them writes the answer or calls a tool.
PURPOSES = {"Plan": "plan", "Rewrites": "rewrite", "Verdicts": "support"}


def described(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"[:ERROR_CHARS]


class Recorder(BaseCallbackHandler):
    """Turns LangChain's callbacks into trace entries."""

    def __init__(self) -> None:
        self.started_at = time.monotonic()
        self.steps: list[dict] = []
        self._open: dict = {}

    def add(self, name: str, started: float, **more) -> None:
        self.steps.append(
            {
                "step": name,
                "at_ms": round(1000 * (started - self.started_at)),
                "ms": round(1000 * (time.monotonic() - started)),
                **{k: v for k, v in more.items() if v is not None},
            }
        )

    def on_chat_model_start(self, serialized, messages, *, run_id, **kwargs) -> None:
        params = kwargs.get("invocation_params") or {}
        choice = params.get("tool_choice")
        wanted = (
            choice.get("function", {}).get("name") if isinstance(choice, dict) else None
        )
        model = params.get("model") or params.get("model_name")
        name = f"model:{PURPOSES.get(wanted, 'answer')}"
        self._open[run_id] = (name, time.monotonic(), model)

    def on_llm_end(self, response, *, run_id, **kwargs) -> None:
        name, started, model = self._open.pop(run_id, ("model:answer", 0, None))
        message = getattr(response.generations[0][0], "message", None)
        counted = getattr(message, "usage_metadata", None) or {}
        metadata = getattr(message, "response_metadata", None) or {}
        self.add(
            name,
            started,
            model=model or metadata.get("model_name"),
            input_tokens=counted.get("input_tokens"),
            output_tokens=counted.get("output_tokens"),
            cost_usd=metadata.get("cost"),
        )

    def on_llm_error(self, error, *, run_id, **kwargs) -> None:
        name, started, model = self._open.pop(run_id, ("model:answer", 0, None))
        self.add(name, started, model=model, error=described(error))

    def on_tool_start(self, serialized, input_str, *, run_id, **kwargs) -> None:
        name = (serialized or {}).get("name") or kwargs.get("name") or "unknown"
        self._open[run_id] = (f"tool:{name}", time.monotonic(), None)

    def on_tool_end(self, output, *, run_id, **kwargs) -> None:
        name, started, _ = self._open.pop(run_id, ("tool:unknown", 0, None))
        self.add(name, started)

    def on_tool_error(self, error, *, run_id, **kwargs) -> None:
        name, started, _ = self._open.pop(run_id, ("tool:unknown", 0, None))
        self.add(name, started, error=described(error))


_RECORDER: contextvars.ContextVar[Recorder | None] = contextvars.ContextVar(
    "turn_trace", default=None
)
register_configure_hook(_RECORDER, inheritable=True)


@contextlib.contextmanager
def collecting() -> Iterator[list[dict]]:
    """Record every step taken inside, in this context; yields the list they join."""
    recorder = Recorder()
    token = _RECORDER.set(recorder)
    try:
        yield recorder.steps
    finally:
        _RECORDER.reset(token)


@contextlib.contextmanager
def step(name: str) -> Iterator[dict]:
    """Time a step that is not a LangChain call. What is put in the dict it yields is
    kept with the entry. Outside `collecting` it records nothing."""
    recorder = _RECORDER.get()
    started, more = time.monotonic(), {}
    try:
        yield more
    except Exception as exc:
        more["error"] = described(exc)
        raise
    finally:
        if recorder is not None:
            recorder.add(name, started, **more)
