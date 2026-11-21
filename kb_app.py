"""Papildyti žinių bazę: the local page that adds new Seimas data and YouTube
interviews to the knowledge base (kb_page.py).

    uv run streamlit run kb_app.py --server.address 127.0.0.1

It downloads audio and writes to the database, so run it on your own machine
only. The chat is the web app (web/, served by api/).
"""

from __future__ import annotations

import psycopg
import streamlit as st

import kb_page
from ingest import config


@st.cache_resource
def connection() -> psycopg.Connection:
    return psycopg.connect(config.DATABASE_URL, autocommit=True)


st.set_page_config(page_title="Seimoteka: žinių bazė", page_icon="➕", layout="wide")
kb_page.render(connection)
