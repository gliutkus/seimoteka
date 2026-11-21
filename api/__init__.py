"""The web app's API: conversations kept in Postgres, each turn streamed as
server-sent events. Run it with

    uv run --group api uvicorn api.app:app --port 8000
"""
