"""Send the local record to the public server, leaving its users' data alone.

    uv run python deploy/publish.py user@server            # ~/seimoteka there
    uv run python deploy/publish.py user@server:/srv/app   # another folder
    uv run python deploy/publish.py local                  # this machine's deployment
    uv run python deploy/publish.py --check                # send nothing

The record's tables are written to one SQL file from one snapshot, copied over
SSH and applied in one transaction. The server compares each table with the new
copy and touches only the rows that differ, so the site keeps answering, and a
failure or a cut connection changes nothing.

A server that collects votes itself (ingest.daily) keeps them: the tables in KEPT are
left as they are there, and so are the documents it added and its explanations,
unless the ones here are newer.

Conversations, accounts and logs are never read here or touched there. Voice
profiles and recordings are not in the database at all (docs/adr/0001).
"""

import argparse
import gzip
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

import psycopg
from psycopg import sql

from ingest.config import DATABASE_URL
from ingest.daily import FIRST_ID, MARK

ROOT = Path(__file__).resolve().parent.parent
PSQL = (
    "docker compose -f deploy/compose.yml --env-file deploy/.env exec -T db "
    "psql -X -q -U seimas -d seimas -v ON_ERROR_STOP=1"
)

# Every table is in one of these two lists. One in neither stops the publish, so
# that a new table with personal data is never sent by default.
RECORD = frozenset(
    "agenda_items agenda_lines bill_submissions bill_submitters chunks corpus_stats "
    "dataset_meta document_subjects documents fractions lexeme_stats mp_fractions "
    "mp_positions mp_votes mps programme_passages programme_sentences "
    "promise_matches sessions sittings terms vote_explanations votes".split()
)
PRIVATE = frozenset(
    "answer_feedback conversation_turns conversations counters login_codes "
    "page_views query_log user_identities user_sessions users visitors".split()
)
# What ingest.daily collects on the server, where its mark is found.
KEPT = frozenset(
    "agenda_items agenda_lines corpus_stats dataset_meta lexeme_stats mp_votes "
    "sessions sittings votes".split()
)
MARKED = f"EXISTS (SELECT FROM public.dataset_meta WHERE key = '{MARK}')"
# These only grow. Losing a tenth of one means the local database is not whole.
MUST_NOT_SHRINK = ("chunks", "documents", "mp_votes", "mps", "votes")


def check_tables(found: set[str]) -> None:
    if unknown := found - RECORD - PRIVATE:
        raise SystemExit(
            f"Not published: {', '.join(sorted(unknown))} is in neither RECORD nor "
            "PRIVATE in deploy/publish.py. Decide whether it may be public."
        )
    if missing := RECORD - found:
        raise SystemExit(
            f"Not published: the local database has no {', '.join(sorted(missing))}. "
            "Run db/schema.sql on it."
        )


def columns(conn, table: str) -> tuple[list[str], list[str]]:
    """The stored columns (generated ones are computed on arrival) and the key."""
    rows = conn.execute(
        """
        SELECT a.attname, a.attnum = ANY(coalesce(i.indkey::int2[], '{}'))
        FROM pg_attribute a
        LEFT JOIN pg_index i ON i.indrelid = a.attrelid AND i.indisprimary
        WHERE a.attrelid = %s::regclass AND a.attnum > 0
          AND NOT a.attisdropped AND a.attgenerated = ''
        ORDER BY a.attnum""",
        (f"public.{table}",),
    ).fetchall()
    key = [name for name, in_key in rows if in_key]
    if not key:
        raise SystemExit(f"Not published: {table} has no primary key.")
    return [name for name, _ in rows], key


def merge(table: str, cols: list[str], key: list[str], count: int) -> str:
    """Make public.<table> equal to new_<table>, writing only what differs."""

    def names(prefix: str, which: list[str]) -> str:
        return ", ".join(f'{prefix}"{c}"' for c in which)

    same_key = " AND ".join(f'n."{c}" = t."{c}"' for c in key)
    guard = ""
    own = f"t.id >= {FIRST_ID}" if table in ("chunks", "documents") else "false"
    # Rows here that a server's own newer ones take the place of.
    skip = ""
    if table == "documents":
        skip = f"""
        DELETE FROM new_documents n USING public.documents t
            WHERE t.id >= {FIRST_ID} AND t.source_url = n.source_url;"""
    elif "document_id" in cols:
        skip = f"""
        DELETE FROM new_{table} n WHERE document_id IS NOT NULL
            AND NOT EXISTS (SELECT FROM new_documents d WHERE d.id = n.document_id);"""
    elif table == "vote_explanations":
        skip = f"""
        DELETE FROM new_{table} n USING public.{table} t WHERE {same_key}
            AND greatest(t.created_at, t.reviewed_at)
                > greatest(n.created_at, n.reviewed_at);
        INSERT INTO new_{table} ({names("", cols)})
            SELECT {names("t.", cols)} FROM public.{table} t
            WHERE NOT EXISTS (SELECT FROM new_{table} n WHERE {same_key});"""
    elif table in KEPT:
        skip = f"""
        RAISE NOTICE '{table}: the server keeps its own';
        RETURN;"""
    if table in MUST_NOT_SHRINK:
        guard = f"""
    IF {count} < 0.9 * (SELECT count(*) FROM public.{table} t WHERE NOT {own}) THEN
        RAISE EXCEPTION '{table} would shrink to {count} rows; nothing was changed';
    END IF;"""
    return f"""
ANALYZE new_{table};
DO $publish$
DECLARE gone bigint; came bigint;
BEGIN
    IF (SELECT count(*) FROM new_{table}) <> {count} THEN
        RAISE EXCEPTION '{table}: not every row arrived; nothing was changed';
    END IF;
    IF {MARKED} THEN{skip or " NULL;"}
    END IF;{guard}
    DELETE FROM public.{table} t WHERE NOT {own} AND NOT EXISTS (
        SELECT FROM new_{table} n WHERE {same_key}
        AND ROW({names("n.", cols)}) IS NOT DISTINCT FROM ROW({names("t.", cols)}));
    GET DIAGNOSTICS gone = ROW_COUNT;
    INSERT INTO public.{table} ({names("", cols)})
        SELECT {names("n.", cols)} FROM new_{table} n
        WHERE NOT EXISTS (SELECT FROM public.{table} t WHERE {same_key});
    GET DIAGNOSTICS came = ROW_COUNT;
    IF gone + came > 0 THEN
        RAISE NOTICE '{table}: % old rows out, % rows in', gone, came;
    END IF;
END $publish$;
"""


def write(conn, out) -> dict[str, int]:
    """The whole publish as SQL. Without its last line nothing is committed."""
    found = conn.execute(
        "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
    ).fetchall()
    check_tables({name for (name,) in found})

    def line(text: str) -> None:
        out.write(text.encode())

    # Only adds what is missing, like a schema change by hand (README.md here).
    line("SET client_min_messages = warning;\n")
    line((ROOT / "db" / "schema.sql").read_text(encoding="utf-8"))
    line(
        "\nSET client_min_messages = notice;\nBEGIN;\n"
        "SELECT pg_advisory_xact_lock(hashtext('seimoteka publish')) \\g /dev/null\n"
        # Foreign keys already hold in the copy, which is one snapshot; with them
        # off, tables can be replaced in any order and nothing cascades.
        "SET LOCAL session_replication_role = replica;\n"
    )
    counts = {}
    # Documents first: what refers to them looks up which ones came.
    for table in sorted(RECORD, key=lambda name: (name != "documents", name)):
        cols, key = columns(conn, table)
        quoted = ", ".join(f'"{c}"' for c in cols)
        line(
            f"CREATE TEMP TABLE new_{table} ON COMMIT DROP AS "
            f"SELECT {quoted} FROM public.{table} WITH NO DATA;\n"
            f"COPY new_{table} ({quoted}) FROM stdin;\n"
        )
        query = sql.SQL("COPY (SELECT {} FROM public.{}) TO STDOUT").format(
            sql.SQL(", ").join(map(sql.Identifier, cols)), sql.Identifier(table)
        )
        with conn.cursor() as cur:
            with cur.copy(query) as copy:
                for block in copy:
                    out.write(block)
            counts[table] = cur.rowcount
        line("\\.\n" + merge(table, cols, key, counts[table]))
    line(
        "".join(
            f"SELECT setval('{t}_id_seq', (SELECT max(id) FROM {t})) \\g /dev/null\n"
            for t in ("chunks", "documents")
        )
    )
    # A table the schema has just added is not readable by the API yet. On a new
    # server the role does not exist: db/roles.sql creates it and grants the rest.
    line(
        "DO $$ BEGIN IF EXISTS "
        "(SELECT FROM pg_roles WHERE rolname = 'seimoteka_api') THEN "
        f"GRANT SELECT ON {', '.join(sorted(RECORD))} TO seimoteka_api; "
        "END IF; END $$;\n"
    )
    line("COMMIT;\nANALYZE;\n")
    return counts


def warnings(conn) -> list[str]:
    found = []
    waiting = conn.execute(
        "SELECT count(*) FROM chunks WHERE embedding IS NULL"
    ).fetchone()[0]
    if waiting:
        found.append(
            f"{waiting} passages have no embedding; search by meaning misses them"
        )
    return found


def send(target: str, file: Path) -> None:
    if target == "local":
        unpack = ["gunzip", "-c", file]
        with subprocess.Popen(unpack, stdout=subprocess.PIPE) as data:
            subprocess.run(shlex.split(PSQL), stdin=data.stdout, cwd=ROOT, check=True)
        # psql takes a file that breaks off for one that ends, and exits with 0.
        if data.returncode:
            raise subprocess.CalledProcessError(data.returncode, unpack)
        return
    host, _, folder = target.partition(":")
    folder = folder or "seimoteka"
    subprocess.run(
        ["rsync", "--partial", "--progress", file, f"{host}:{folder}/publish.sql.gz"],
        check=True,
    )
    # bash, whatever the login shell is: a plain sh may have no pipefail, and
    # without it a file that breaks off counts as published.
    script = (
        f"set -o pipefail; cd {shlex.quote(folder)} && "
        f"gunzip -c publish.sql.gz | {PSQL}"
    )
    subprocess.run(["ssh", host, f"bash -c {shlex.quote(script)}"], check=True)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("target", nargs="?", help="user@server[:folder], or local")
    parser.add_argument("--check", action="store_true", help="send nothing")
    args = parser.parse_args(argv)
    if bool(args.target) == args.check:
        parser.error("give a server, or --check")
    if (args.target or "").startswith("-"):
        parser.error("that is not a server")

    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder) / "publish.sql.gz"
        with psycopg.connect(DATABASE_URL) as conn:
            conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
            conn.read_only = True
            for text in warnings(conn):
                print(f"Warning: {text}", file=sys.stderr)
            with gzip.open(file, "wb", compresslevel=3) as out:
                counts = write(conn, out)
        size = file.stat().st_size / 1e6
        print(f"{sum(counts.values()):,} rows in {len(counts)} tables, {size:.0f} MB")
        if args.check:
            return
        try:
            send(args.target, file)
        except subprocess.CalledProcessError as failed:
            raise SystemExit(
                "Not published: the copy or the load failed (above). Unless the "
                "error came after the load, the site still has the old data."
            ) from failed
    print("Published.")


if __name__ == "__main__":
    main()
