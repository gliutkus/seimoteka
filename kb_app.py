"""Papildyti žinių bazę: the local page that adds new Seimas data and YouTube
interviews to the knowledge base (kb_page.py).

    uv run streamlit run kb_app.py --server.address 127.0.0.1

It downloads audio and writes to the database, so run it on your own machine
only. The chat is the web app (web/, served by api/).
"""

from __future__ import annotations

import threading

import psycopg
import streamlit as st

import kb_page
from ingest import config

_LOCK = threading.Lock()
_CONN: psycopg.Connection | None = None


def connection() -> psycopg.Connection:
    """Return a live Postgres connection, reconnecting automatically if dropped."""
    global _CONN
    with _LOCK:
        if _CONN is None or _CONN.closed:
            _CONN = psycopg.connect(config.DATABASE_URL, autocommit=True)
        else:
            try:
                _CONN.execute("SELECT 1")
            except psycopg.Error:
                try:
                    _CONN.close()
                except psycopg.Error:
                    pass
                _CONN = psycopg.connect(config.DATABASE_URL, autocommit=True)
        return _CONN


st.set_page_config(page_title="Seimoteka: žinių bazė", page_icon="➕", layout="wide")
kb_page.render(connection)
