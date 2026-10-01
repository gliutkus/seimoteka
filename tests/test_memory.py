from rag import memory


def turns(n: int, words: int = 10) -> list[dict]:
    history = []
    for i in range(n):
        history.append({"role": "user", "content": f"klausimas {i}"})
        history.append({"role": "assistant", "content": " ".join(["žodis"] * words)})
    return history


def test_earlier_turns_are_kept_newest_first_within_the_budget():
    history = turns(10, words=100)
    kept = memory.trimmed(history, budget=700)
    assert kept == history[-len(kept) :]
    assert 2 <= len(kept) < len(history)
    assert len(kept) % 2 == 0 and kept[0]["role"] == "user"
    assert memory.trimmed(turns(2)) == turns(2)
    assert memory.trimmed(history, budget=1) == []


def test_what_tools_resolved_is_carried_forward_and_failed_calls_are_not():
    first = [
        {"type": "tool_call", "name": "voting_record", "args": {"mp": "Baškienės"}},
        {
            "type": "tool_result",
            "name": "voting_record",
            "artifact": {"mp": "Rima Baškienė", "votes": []},
        },
    ]
    second = [
        {
            "type": "tool_call",
            "name": "find_votes",
            "args": {"bill": "XVP-436", "since": "2025-01-01", "until": "2025-01-31"},
        },
        {"type": "tool_result", "name": "find_votes", "artifact": {"votes": []}},
        {"type": "tool_call", "name": "programme_votes", "args": {"bill": "XVP-9"}},
        {"type": "tool_error", "name": "programme_votes", "content": "No party"},
        {
            "type": "tool_result",
            "name": "voting_agreement",
            "artifact": {"mp_a": "Aidas Gedvilas", "mp_b": "Rima Baškienė"},
        },
    ]
    found = memory.resolved([first, second])
    # the name as the roster gives it, not as the model wrote it; most recent last
    assert found == {
        "mps": ["Aidas Gedvilas", "Rima Baškienė"],
        "bills": ["XVP-436"],
        "dates": ["2025-01-01 – 2025-01-31"],
    }
    text = memory.note(found)
    assert text.startswith(memory.MARK) and "XVP-436" in text
    assert memory.note({}) == ""
