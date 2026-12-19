"""Routes for the record pages: one vote with every member's choice, the current
MPs, and an MP's card and profile (api/record.py). Read-only, and the same for
every MP and fraction."""

from datetime import date
from typing import Annotated

import psycopg
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from . import record


class MemberChoice(BaseModel):
    mp_id: int
    name: str
    fraction: str | None
    choice: str
    nominated_by: str | None = None
    party_at_vote: str | None = None
    portrait_url: str | None = None


class FractionTally(BaseModel):
    fraction: str | None
    listed: int
    choices: dict[str, int]


class Quote(BaseModel):
    source: int
    text: str


class Claim(BaseModel):
    lt: str
    en: str
    quotes: list[Quote]


class ExplanationSource(BaseModel):
    id: int
    kind: str  # vote, bill or debate
    title: str
    date: str
    url: str
    speaker: str | None = None
    mp_id: int | None = None
    fraction: str | None = None
    choice: str | None = None  # how the speaker voted in this vote


class VoteExplanation(BaseModel):
    """Written by a model from the cited sources (rag/explain.py)."""

    summary: Claim
    proposal: list[Claim]
    effect: list[Claim]
    voting_for: Claim | None
    voting_against: Claim | None
    next: list[Claim]
    supporters: list[Claim]
    critics: list[Claim]
    sources: list[ExplanationSource]
    gaps: list[str]
    written_at: str
    reviewed: bool


class VoteView(BaseModel):
    id: int
    voted_at: str
    subject: str | None
    formulation: str | None
    kind: str | None
    formulation_a: str | None
    formulation_b: str | None
    bill_number: str | None
    stage: str | None
    result: str | None
    total_for: int
    total_against: int
    total_abstain: int
    total_voted: int
    total_members: int
    record_source: str = "seimas"
    source: str
    members: list[MemberChoice]
    fractions: list[FractionTally]
    explanation: VoteExplanation | None = None


class RosterEntry(BaseModel):
    mp_id: int
    name: str
    fraction: str | None


class Figures(BaseModel):
    listed: int
    voted: int
    compared: int
    same: int
    with_fraction: float | None
    participation: float | None
    method: dict[str, str]


class FractionAgreement(BaseModel):
    fraction: str
    fraction_name: str | None
    compared: int
    same: int
    share: float


class RecordVote(BaseModel):
    vote_id: int
    voted_at: str
    subject: str | None
    stage: str | None
    result: str | None
    choice: str
    fraction_then: str | None
    source: str


class Speech(BaseModel):
    date: date | None
    title: str
    section: str | None
    excerpt: str
    source: str | None


class Position(BaseModel):
    body: str
    role: str
    date_from: date


class Finding(BaseModel):
    doc_type: str
    title: str
    doc_date: date | None
    source_url: str | None


class Person(BaseModel):
    mp_id: int
    name: str
    fraction: str | None
    fraction_name: str | None
    nominated_by: str | None
    elected_via: str | None
    constituency: str | None
    constituency_no: int | None
    terms_served: int | None
    date_from: date
    date_to: date | None
    source_url: str | None


class MpCard(Person):
    figures: Figures
    votes: list[RecordVote]
    speeches: list[Speech]
    interviews: list[Speech]


class MpProfile(MpCard):
    positions: list[Position]
    fractions: list[FractionAgreement]
    fractions_method: dict[str, str]
    findings: list[Finding]


def router(connection) -> APIRouter:
    """The routes, with the app's connection dependency (so tests can replace
    it in one place)."""
    Conn = Annotated[psycopg.Connection, Depends(connection)]
    api = APIRouter(prefix="/api")

    @api.get("/votes/{vote_id}")
    def get_vote(vote_id: int, conn: Conn) -> VoteView:
        """One vote with every listed member's choice and each fraction's tally.
        Fractions come largest first."""
        found = record.vote(conn, vote_id)
        if found is None:
            raise HTTPException(404, "No such vote with individual results.")
        return VoteView(**found)

    @api.get("/mps")
    def get_mps(conn: Conn) -> list[RosterEntry]:
        """The current MPs with their current fraction."""
        return [RosterEntry(**row) for row in record.roster(conn)]

    @api.get("/mps/{mp_id}/card")
    def get_card(mp_id: int, conn: Conn) -> MpCard:
        """What a hover card shows."""
        found = record.card(conn, mp_id)
        if found is None:
            raise HTTPException(404, "No such MP.")
        return MpCard(**found)

    @api.get("/mps/{mp_id}")
    def get_profile(mp_id: int, conn: Conn) -> MpProfile:
        """An MP's profile."""
        found = record.profile(conn, mp_id)
        if found is None:
            raise HTTPException(404, "No such MP.")
        return MpProfile(**found)

    return api
