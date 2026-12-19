"""What a turn's trace records, and how query_log says a turn ended."""

import pytest
from test_agent import VOTE_ANSWER, agent_with, call, db  # noqa: F401

from rag import agent as bot
from rag import trace
from rag.turnlog import status


def test_every_model_and_tool_call_of_a_turn_is_recorded(db):  # noqa: F811
    agent = agent_with(db, call("voting_record", mp="Rima Baškienė"), VOTE_ANSWER)
    with trace.collecting() as steps:
        list(bot.run(agent, [], "Kaip balsavo Rima Baškienė?", db))
    assert [s["step"] for s in steps] == [
        "check:question",
        "model:answer",
        "tool:voting_record",
        "model:answer",
    ]
    assert all(s["ms"] >= 0 and s["at_ms"] >= 0 for s in steps)
    assert "Baškienė" not in str(steps)  # no question or answer text


def test_a_step_that_fails_keeps_its_error_and_still_raises():
    with trace.collecting() as steps, pytest.raises(TimeoutError):
        with trace.step("search"):
            raise TimeoutError("x" * 1000)
    assert steps[0]["error"].startswith("TimeoutError: xxx")
    assert len(steps[0]["error"]) == trace.ERROR_CHARS


def test_nothing_is_recorded_outside_a_turn():
    with trace.step("search") as entry:
        entry["found"] = 1


def test_how_a_turn_ended():
    assert status([{"type": "plan"}, {"type": "tool_call"}]) == "answered"
    assert status([{"type": "guard"}]) == "refused"
    assert status([{"type": "clarify"}]) == "clarified"
    assert status([{"type": "validation_error"}]) == "withheld"
    assert status([{"type": "guard"}], "TimeoutError: …") == "failed"
