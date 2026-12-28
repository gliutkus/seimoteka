"""The server's own updates: agendas, new bills, the explanations' budget, the clock."""

import json
from datetime import datetime

import psycopg
import pytest
from psycopg import conninfo

from deploy import publish
from ingest import agenda, bills, daily, http, seimas
from ingest.config import DATABASE_URL
from rag import explain_batch as batch

NAME = "daily_test"
VOTE = (
    "id, term_id, voted_at, total_for, total_against, total_abstain, total_voted, "
    "total_members, source_url, page_url"
)
HEAD = '<?xml version="1.0" encoding="UTF-8"?><SeimoInformacija>'
SESSIONS = (
    HEAD + '<SeimoKadencija kadencijos_id="10"><SeimoSesija sesijos_id="145" '
    'numeris="62" pavadinimas="5 eilinė" data_nuo="2026-09-10" data_iki=""/>'
    "</SeimoKadencija></SeimoInformacija>"
)


def listing(*sittings: str) -> str:
    rows = "".join(sittings)
    return (
        f'{HEAD}<SeimoSesija sesijos_id="145">{rows}</SeimoSesija></SeimoInformacija>'
    )


def sitting(number: int, start: str = "") -> str:
    return (
        f'<SeimoPosėdis posėdžio_id="{-number}" numeris="{number}" '
        f'tipas="Rytinis posėdis" pradžia="{start}" pabaiga=""></SeimoPosėdis>'
    )


def planned(number: int, start: str, *items: tuple[int, str]) -> str:
    rows = "".join(
        f'<DarbotvarkėsKlausimas numeris="1" laikas_nuo="10:00" laikas_iki="10:10" '
        f'pavadinimas="{title}"><KlausimoStadija darbotvarkės_klausimo_id="{i}" '
        f'pavadinimas="Priėmimas" dokumento_nuoroda="https://e-seimas.lrs.lt/portal/'
        f'legalAct/lt/TAP/{abs(i):032x}"/></DarbotvarkėsKlausimas>'
        for i, title in items
    )
    return (
        f'{HEAD}<SeimoPosėdis posėdžio_id="{-number}" laikas_nuo="{start}" '
        f'laikas_iki="">{rows}</SeimoPosėdis></SeimoInformacija>'
    )


@pytest.fixture
def db():
    """An empty database with the schema and a term."""
    try:
        admin = psycopg.connect(DATABASE_URL, autocommit=True)
    except psycopg.OperationalError:
        pytest.skip("no database")
    with admin:
        admin.execute(f"DROP DATABASE IF EXISTS {NAME} WITH (FORCE)")
        admin.execute(f"CREATE DATABASE {NAME}")
        try:
            url = conninfo.make_conninfo(DATABASE_URL, dbname=NAME)
            with psycopg.connect(url, autocommit=True) as conn:
                conn.execute((publish.ROOT / "db" / "schema.sql").read_text("utf-8"))
                conn.execute("INSERT INTO terms (id, label) VALUES (10, 'term')")
                yield conn
        finally:
            admin.execute(f"DROP DATABASE IF EXISTS {NAME} WITH (FORCE)")


@pytest.fixture
def source(tmp_path, monkeypatch):
    """Answers by URL, in place of the network."""
    pages: dict[str, str] = {}
    monkeypatch.setattr(http, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(agenda, "LOCK", tmp_path / "lock")
    monkeypatch.setattr(bills, "LOCK", tmp_path / "lock")

    class Answer:
        encoding = "utf-8"

        def __init__(self, text):
            self.text = text

    monkeypatch.setattr(
        http, "_get", lambda url, timeout: Answer(pages[url]) if url in pages else None
    )
    return pages


def test_a_planned_sitting_takes_its_time_from_its_agenda(db, source):
    source[seimas.sessions_url()] = SESSIONS
    source[seimas.sittings_url(145)] = listing(sitting(1), sitting(2), sitting(3))
    source[seimas.agenda_url(-1)] = planned(1, "2099-01-12 10:00", (-5, "Vienas"))
    source[seimas.agenda_url(-2)] = planned(2, "2099-01-12 14:00", (-6, "Du"))
    # the third sitting's agenda does not answer: it is left out, not stored empty
    found = agenda.refresh(db)
    assert (found["sittings"], found["items"], len(found["failed"])) == (2, 2, 1)
    times = (
        "SELECT id, starts_at AT TIME ZONE 'Europe/Vilnius' FROM sittings ORDER BY 1"
    )
    assert db.execute(times).fetchall() == [
        (-2, datetime(2099, 1, 12, 14)),
        (-1, datetime(2099, 1, 12, 10)),
    ]

    # One item is replaced, one sitting's agenda is emptied, one sitting cancelled.
    source[seimas.sittings_url(145)] = listing(sitting(1))
    source[seimas.agenda_url(-1)] = planned(1, "2099-01-12 11:00", (-7, "Kitas"))
    agenda.refresh(db)
    items = "SELECT id, sitting_id, title FROM agenda_items"
    assert db.execute(items).fetchall() == [(-7, -1, "Kitas")]
    assert [r[0] for r in db.execute("SELECT id FROM sittings")] == [-1]
    source[seimas.agenda_url(-1)] = planned(1, "2099-01-12 11:00")
    agenda.refresh(db)
    assert db.execute(items).fetchall() == [(-7, -1, "Kitas")]


def test_an_item_with_a_vote_is_never_withdrawn(db, source):
    source[seimas.sessions_url()] = SESSIONS
    source[seimas.sittings_url(145)] = listing(sitting(1, "2026-12-17 10:00"))
    source[seimas.agenda_url(-1)] = planned(1, "2026-12-17 10:00", (-5, "a"), (-6, "b"))
    agenda.refresh(db)
    db.execute(
        f"INSERT INTO votes ({VOTE}, agenda_item_id) "
        "VALUES (-9, 10, '2026-12-17 11:00', 0, 0, 0, 0, 0, 'u', 'p', -5)"
    )
    source[seimas.agenda_url(-1)] = planned(1, "2026-12-17 10:00", (-7, "c"))
    rec, listed = agenda.read(seimas.Harvest())
    rec.agenda = [a for a in rec.agenda if a["id"] != -5]
    agenda.store(db, rec, listed)
    assert -5 in {r[0] for r in db.execute("SELECT id FROM agenda_items")}


def test_only_new_bills_are_added(db, source):
    source[seimas.sessions_url()] = SESSIONS
    source[seimas.sittings_url(145)] = listing(
        sitting(1, "2026-12-17 10:00"), sitting(2)
    )
    source[seimas.agenda_url(-1)] = planned(
        1, "2026-12-17 10:00", (-5, "Įstatymo projektas (Nr. XVP-1)")
    )
    source[seimas.agenda_url(-2)] = planned(
        2, "2099-01-12 10:00", (-6, "Būsimas (Nr. XVP-2)")
    )
    agenda.refresh(db)
    assert bills.load_new(db) == {"waiting": 0, "failed": 1}
    source[
        bills.text_url(f"https://e-seimas.lrs.lt/portal/legalAct/lt/TAP/{5:032x}")
    ] = (
        "<html><body><p>Vilnius</p><p><b>1 straipsnis. Pakeitimas</b></p>"
        "<p>Pakeisti 1 dalį.</p></body></html>"
    )
    found = bills.load_new(db)
    assert (found["added"], found["chunks"]) == (1, 1)
    assert db.execute("SELECT bill_number, section FROM chunks").fetchall() == [
        ("XVP-1", "1 straipsnis. Pakeitimas")
    ]
    assert bills.load_new(db) == {"waiting": 0}  # nothing is asked for again


def seed_votes(db, ids) -> None:
    for i in ids:
        db.execute(
            f"INSERT INTO votes ({VOTE}) VALUES (%s, 10, "
            "now() - interval '4 days' - %s * interval '1 minute', "
            "1, 0, 0, 1, 1, 'u', 'p')",
            (i, i),
        )


def test_explanations_stop_at_the_day_s_budget_and_give_up_on_a_vote(
    db, tmp_path, monkeypatch
):
    seed_votes(db, (1, 2, 3, 4))
    asked = []

    def write(conn, vote_id):
        asked.append(vote_id)
        if vote_id == 1:
            raise ValueError("the model's explanation did not parse")
        return {"summary": "ok", "usage": {"cost_usd": 0.03}}

    monkeypatch.setattr(batch.explain, "explain", write)
    ledger = tmp_path / "ledger.json"
    first = batch.daily(db, budget=0.19, ledger=ledger)
    # 0.07 for the failure, then 0.03 each, while another 0.07 still fits
    assert asked == [1, 2, 3]
    assert first["explained"] == 2 and first["waiting"] == 1
    assert batch.daily(db, budget=0.19, ledger=ledger)["explained"] == 0
    assert asked == [1, 2, 3]  # the same day: nothing more is spent

    for _ in range(3):  # new days
        book = json.loads(ledger.read_text()) | {"day": "2000-01-01"}
        ledger.write_text(json.dumps(book))
        batch.daily(db, budget=0.19, ledger=ledger)
    assert asked.count(1) == batch.TRIES
    assert db.execute("SELECT count(*) FROM vote_explanations").fetchone() == (3,)


def test_a_new_vote_waits_for_its_transcript(db, tmp_path, monkeypatch):
    monkeypatch.setattr(
        batch.explain,
        "explain",
        lambda conn, vote_id: {"summary": "ok", "usage": {"cost_usd": 0}},
    )
    db.execute(
        "INSERT INTO sessions (id, term_id, label) VALUES (1, 10, 's');"
        "INSERT INTO sittings (id, session_id, term_id, page_url, stenogram_url)"
        " VALUES (1, 1, 10, 'p', 'st');"
        f"INSERT INTO votes ({VOTE}, sitting_id)"
        " VALUES (1, 10, now() - interval '1 minute', 1, 0, 0, 1, 1, 'u', 'p', 1)"
    )
    ledger = tmp_path / "ledger.json"
    assert batch.daily(db, budget=1, ledger=ledger)["explained"] == 0
    db.execute(
        "INSERT INTO documents (doc_type, title, source_url) "
        "VALUES ('stenogram', 't', 'st')"
    )
    assert batch.daily(db, budget=1, ledger=ledger)["explained"] == 1


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=seimas.VILNIUS)


def test_runs_three_times_a_day_and_catches_up():
    assert daily.due({}, at("2026-12-21T03:00"))
    ran = {"started_at": at("2026-12-21T06:00:30").isoformat()}
    assert not daily.due(ran, at("2026-12-21T12:59"))
    assert daily.due(ran, at("2026-12-21T13:00"))
    late = {"started_at": at("2026-12-20T20:01").isoformat()}
    assert not daily.due(late, at("2026-12-21T05:59"))
    assert daily.due(late, at("2026-12-21T06:00"))


def test_a_refusal_is_not_asked_again_that_day(monkeypatch):
    asked = []

    def refuse(conn):
        asked.append(1)
        raise http.Blocked("no")

    monkeypatch.setattr(daily.agenda, "refresh", refuse)
    state = {}
    with pytest.raises(http.Blocked):
        daily.agendas(None, state)
    assert "skipped" in daily.agendas(None, state)
    assert len(asked) == 1


def test_agendas_that_did_not_answer_are_asked_for_again_in_an_hour(
    tmp_path, monkeypatch
):
    state = {
        "started_at": at("2026-12-28T06:00").isoformat(),
        "steps": {"agendas": {"error": "503"}},
    }
    assert not daily.agendas_due(state, at("2026-12-28T06:59"))
    assert daily.agendas_due(state, at("2026-12-28T07:00"))
    assert not daily.agendas_due(state | {"refused_at": "x"}, at("2026-12-28T07:00"))
    assert not daily.agendas_due({}, at("2026-12-28T07:00"))

    class Conn:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, *args):
            return self

    answers = [SystemExit("still away"), {"items": 1}]

    def refresh(conn):
        answer = answers.pop(0)
        if isinstance(answer, SystemExit):
            raise answer
        return dict(answer)

    exported = []
    monkeypatch.setattr(daily, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(daily, "now", lambda: at("2026-12-28T07:00"))
    monkeypatch.setattr(daily.psycopg, "connect", lambda *a, **k: Conn())
    monkeypatch.setattr(daily.agenda, "refresh", refresh)
    monkeypatch.setattr(daily, "export", lambda: exported.append(1))
    daily.save_state(state)
    daily.retry_agendas()
    assert not exported
    assert not daily.agendas_due(daily.read_state(), at("2026-12-28T07:59"))
    assert daily.agendas_due(daily.read_state(), at("2026-12-28T08:00"))
    daily.retry_agendas()
    assert exported == [1]
    assert not daily.agendas_due(daily.read_state(), at("2026-12-28T09:00"))


def test_votes_are_asked_for_twice_and_the_rest_is_embedded_anyway(monkeypatch):
    modes = []

    def run(mode="update", conn=None):
        modes.append(mode)
        return {"state": "failed", "failed_step": "votes_download", "error": "slow"}

    monkeypatch.setattr(daily.update, "run", run)
    monkeypatch.setattr(daily, "RETRY_AFTER", 0)
    with pytest.raises(RuntimeError, match="votes_download: slow"):
        daily.record(None)
    assert modes == ["update", "update", "embed"]
