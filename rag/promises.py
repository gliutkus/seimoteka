"""Pair each 2024 programme passage with bills on its subject.

    uv run --group docs --group rag python -m rag.promises load     # about 2 minutes
    uv run --group docs --group rag python -m rag.promises report   # offline
    uv run python -m rag.promises sample --per-list 4               # to read by hand

`load` reads the programmes from the cached VRK booklet, embeds their sentences
on this computer with the model the bills were embedded with (nothing is sent
anywhere and nothing is paid), and compares them with every bill text in one SQL
query. Run it again after new bill texts are loaded: sentences already embedded
are kept, and so is every check a person made.

The method is the same for every list. A bill is paired with a sentence when one
of the bill's own articles is close to it, and three measures agree:

- similarity: the cosine similarity, in standard deviations above the sentence's
  average over all bill texts. Raw cosines of this model crowd together (0.80 to
  0.88 here), and vague sentences are close to everything.
- coverage: the share of the sentence's words, weighted by rarity as in BM25,
  that the article contains.
- title words: the bill's title names the sentence's subject. An article can
  share words with a promise by accident; the name of the law it amends rarely
  does. This was the measure that separated right pairs from wrong ones.

The thresholds were set by reading pairs by hand, for few wrong pairs rather than
for many pairs (reports/promises.md). A pair says the two texts are on one
subject. It does not say whether the bill helps the promise or works against it.

People's checks live in db/promise_reviews.json. The search never writes there,
and nothing in this module sets a check that the file does not hold.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import psycopg

from ingest.config import DATABASE_URL, EMBEDDING_DIM, EMBEDDING_MODEL, ROOT, TERM_ID

REVIEWS = ROOT / "db" / "promise_reviews.json"
MIN_SIMILARITY = 4.8
MIN_COVERAGE = 0.2
MIN_TITLE_SHARE = 0.2  # of the sentence's weighted words, named in the bill's title
MIN_TITLE_SHARE_OF_TWO = 0.14  # enough when the title names two or more of them
MIN_CHARS = 15  # "Siekti Taikos." says too little to search with
MAX_DF = 0.25  # as in rag.retrieval: words in more chunks than this say nothing
MAX_TITLE_DF = 0.05  # "pakeitimo", "Seimo": words of many titles name no subject
BATCH = 32
# A sentence ends at a full stop before a capital ("21 proc. ir" does not), or at
# a semicolon, with which some programmes separate their promises.
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[„\"(]?[A-ZĄČĘĖĮŠŲŪŽ])|(?<=;)\s+")

# Documents about who holds an office, or that list every subject there is (the
# Government's programme, the agenda of a session), or that answer a petition.
# Nor are the parts of a bill that say when it takes effect or who submits it.
NOT_POLICY = (
    "skyrim|atleidim|išrinkim|kandidat|sudarym|sudėt|narių skaiči|pirminink"
    "|rinkimų paskelb|rinkimų .*apygard|vyriausybės programos|darbų programos"
    "|sesijos|peticijų|metais.? projekt|metų ataskait|ataskaitų rinkin"
)
OWN_TEXT = r"^(\d|tekstas$|preambulė$)"
NOT_SUBSTANCE = "įsigalioj|įgyvendinim|taikym|pried(o|u|ų)( |$)"
# (In a long article of that name the law can settle its real subject: Article 32
# of XVP-374(3) lets people leave the second pension pillar.)
SHORT = 500
# Nor are these words, whatever article holds them: when a resolution takes effect,
# an enacting formula with nothing after it, a bare chapter heading, a pointer to
# definitions in other laws, a list of the EU acts a law implements.
FORMULA = (
    "^nustatyti, kad šis nutarimas įsigalioja"
    "|seimas,? (vadovaudamasis [^;]{0,255})?nutaria:$"
    "|^[ivx]+ skyrius bendrosios nuostatos$|kitos šiame įstatyme vartojamos sąvokos"
    "|įgyvendinami europos sąjungos teisės aktai"
)

MATCH_SQL = r"""
WITH sentence_words AS MATERIALIZED (
    SELECT s.list_no, s.passage, s.sentence, w.word,
           ln(1 + (n.chunks - df.n + 0.5) / (df.n + 0.5)) AS idf
    FROM programme_sentences s
    CROSS JOIN corpus_stats n
    CROSS JOIN LATERAL
        unnest(tsvector_to_array(to_tsvector('lithuanian', s.content))) AS w(word)
    LEFT JOIN lexeme_stats l ON l.word = w.word
    CROSS JOIN LATERAL (SELECT coalesce(l.ndoc, 0) AS n) df
    WHERE df.n <= %(max_df)s * n.chunks
), bills AS MATERIALIZED (
    SELECT id, title, source_url FROM documents WHERE doc_type = 'bill'
), titles AS MATERIALIZED (
    SELECT id, unnest(tsvector_to_array(to_tsvector('lithuanian', title))) AS word
    FROM bills
), subject_words AS MATERIALIZED (
    SELECT word FROM titles
    WHERE length(word) >= 3 AND word !~ '\d'
    GROUP BY word
    HAVING count(*) <= greatest(%(max_title_df)s * (SELECT count(*) FROM bills), 1)
), totals AS MATERIALIZED (
    SELECT list_no, passage, sentence, sum(idf) AS idf
    FROM sentence_words GROUP BY 1, 2, 3
), named AS MATERIALIZED (          -- bills whose title names the subject
    SELECT w.list_no, w.passage, w.sentence, t.id AS document_id,
           array_agg(w.word ORDER BY w.word) AS title_words,
           sum(w.idf) / n.idf AS title_share
    FROM sentence_words w
    JOIN totals n USING (list_no, passage, sentence)
    JOIN subject_words USING (word)
    JOIN titles t USING (word)
    JOIN bills b ON b.id = t.id AND b.title !~* %(not_policy)s
    GROUP BY 1, 2, 3, 4, n.idf
    HAVING sum(w.idf) / n.idf >= %(min_title_share)s
        OR (count(*) > 1 AND sum(w.idf) / n.idf >= %(min_title_share_of_two)s)
), texts AS MATERIALIZED (          -- l2_normalize also unpacks the stored vector
    SELECT id, document_id, l2_normalize(embedding) AS v
    FROM chunks WHERE doc_type = 'bill' AND embedding IS NOT NULL
), sentences AS MATERIALIZED (
    SELECT list_no, passage, sentence, l2_normalize(embedding) AS v
    FROM programme_sentences
), usual AS MATERIALIZED (
    SELECT s.list_no, s.passage, s.sentence,
           avg(-(s.v <#> t.v)) AS mean, stddev_samp(-(s.v <#> t.v)) AS sd
    FROM texts t CROSS JOIN sentences s
    GROUP BY 1, 2, 3
), near AS MATERIALIZED (
    SELECT list_no, passage, sentence, t.id, n.title_words, n.title_share,
           (-(s.v <#> t.v) - u.mean) / nullif(u.sd, 0) AS similarity
    FROM named n
    JOIN sentences s USING (list_no, passage, sentence)
    JOIN usual u USING (list_no, passage, sentence)
    JOIN texts t USING (document_id)
), close AS MATERIALIZED (
    SELECT n.*, c.document_id, c.bill_number, c.section, c.content, c.doc_date, c.tsv
    FROM near n JOIN chunks c USING (id)
    CROSS JOIN LATERAL (SELECT replace(regexp_replace(  -- less the title and heading
        c.content, '^[^\n]*\n[^\n]*\n?', ''), chr(10), ' ') AS words) own
    WHERE n.similarity >= %(min_similarity)s
      AND c.bill_number IS NOT NULL
      AND c.section ~* %(own_text)s AND own.words !~* %(formula)s
      AND (c.section !~* %(not_substance)s OR length(own.words) > %(short)s)
), scored AS (
    SELECT c.*, regexp_replace(c.bill_number, '\(\d+\)$', '') AS bill,
           coalesce((SELECT sum(w.idf) FROM sentence_words w
                     WHERE (w.list_no, w.passage, w.sentence)
                         = (c.list_no, c.passage, c.sentence)
                       AND w.word = ANY(tsvector_to_array(c.tsv))), 0)
               / n.idf AS coverage
    FROM close c JOIN totals n USING (list_no, passage, sentence)
)
SELECT DISTINCT ON (c.list_no, c.passage, c.bill)
       c.list_no, c.passage, c.bill, s.content AS sentence, c.bill_number,
       b.title, c.section, c.content, b.source_url,
       c.similarity, c.coverage, c.title_share, c.title_words
FROM scored c
JOIN programme_sentences s USING (list_no, passage, sentence)
JOIN bills b ON b.id = c.document_id
WHERE c.coverage >= %(min_coverage)s
ORDER BY c.list_no, c.passage, c.bill, c.similarity DESC, c.id
"""


def sentences_of(text: str) -> list[str]:
    return [s for s in SENTENCE_END.split(text) if len(s) >= MIN_CHARS]


def excerpt_of(content: str, section: str | None) -> str:
    """The article's own words: a chunk opens with its bill's title and heading."""
    lines = content.split("\n")
    if section in lines:
        lines = lines[lines.index(section) + 1 :]
    return " ".join(" ".join(lines).split())


def embed_locally(texts: list[str]) -> list[list[float]]:
    from . import embed

    if not embed.local_available():
        raise SystemExit(
            "the sentences are embedded on this computer only; install the rag "
            f"group and set EMBEDDING_BACKEND=local ({EMBEDDING_MODEL})"
        )
    out: dict[int, list[float]] = {}
    order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
    for at in range(0, len(order), BATCH):  # similar lengths together: less padding
        batch = order[at : at + BATCH]
        vectors, _ = embed.local_embeddings(
            [texts[i] for i in batch], model=EMBEDDING_MODEL, dims=EMBEDDING_DIM
        )
        out.update(zip(batch, vectors, strict=True))
    return [out[i] for i in range(len(texts))]


def store_programmes(conn, programmes, embedder=embed_locally) -> int:
    """Passages and their sentences. Only new sentences are embedded."""
    from .embed import as_vector

    known = dict(
        conn.execute("SELECT content, embedding::text FROM programme_sentences")
    )
    passages, sentences = [], []
    for p in programmes:
        for i, (heading, text, _) in enumerate(p.units):
            passages.append((p.number, i, p.party, p.page, heading, text, source(p)))
            for k, sentence in enumerate(sentences_of(text)):
                sentences.append((p.number, i, k, sentence))
    new = sorted({s[3] for s in sentences} - known.keys())
    if new:
        known |= zip(new, map(as_vector, embedder(new)), strict=True)
    with conn.cursor() as cur:
        cur.execute("DELETE FROM programme_passages")  # and what hangs on them
        cur.executemany(
            "INSERT INTO programme_passages VALUES (%s, %s, %s, %s, %s, %s, %s)",
            passages,
        )
        cur.executemany(
            "INSERT INTO programme_sentences VALUES (%s, %s, %s, %s, %s::vector)",
            [(*s, known[s[3]]) for s in sentences],
        )
    return len(new)


def source(programme) -> str:
    from ingest.programmes import PDF_URL

    return f"{PDF_URL}#page={programme.page}"


def find(conn, **thresholds) -> list[dict]:
    """Every pair over the thresholds, the closest article per passage and bill."""
    from .tools import rows_of

    conn.execute("SET LOCAL work_mem = '256MB'")  # the bills' vectors, about 110 MB
    return rows_of(
        conn.execute(
            MATCH_SQL,
            {
                "max_df": MAX_DF,
                "max_title_df": MAX_TITLE_DF,
                "not_policy": NOT_POLICY,
                "own_text": OWN_TEXT,
                "not_substance": NOT_SUBSTANCE,
                "min_similarity": MIN_SIMILARITY,
                "min_coverage": MIN_COVERAGE,
                "min_title_share": MIN_TITLE_SHARE,
                "min_title_share_of_two": MIN_TITLE_SHARE_OF_TWO,
                "formula": FORMULA,
                "short": SHORT,
                **thresholds,
            },
        )
    )


def store_matches(conn, matches: list[dict]) -> None:
    conn.execute("DELETE FROM promise_matches")
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO promise_matches
                (list_no, passage, bill, sentence, bill_number, title, section,
                 excerpt, source_url, similarity, coverage, title_words)
            VALUES (%(list_no)s, %(passage)s, %(bill)s, %(sentence)s,
                    %(bill_number)s, %(title)s, %(section)s, %(excerpt)s,
                    %(source_url)s, %(similarity)s, %(coverage)s, %(title_words)s)
            """,
            [{**m, "excerpt": excerpt_of(m["content"], m["section"])} for m in matches],
        )


# A check names the passage by its words, not its number, and the article and words
# a person read, so it fails rather than moves if the programme is ever parsed
# differently.
REVIEW_SQL = r"""
INSERT INTO promise_matches
    (list_no, passage, bill, sentence, bill_number, title, section, excerpt,
     source_url, related, reviewed_on, reviewed_by, note_lt, note_en)
SELECT p.list_no, p.passage, regexp_replace(c.bill_number, '\(\d+\)$', ''),
       %(passage)s, c.bill_number, d.title, c.section, c.content, d.source_url,
       %(related)s, %(reviewed_on)s::date, %(reviewed_by)s, %(note_lt)s, %(note_en)s
FROM programme_passages p, chunks c JOIN documents d ON d.id = c.document_id
WHERE p.list_no = %(list)s AND strpos(p.content, %(passage)s) > 0
  AND c.doc_type = 'bill' AND c.bill_number = %(bill_number)s
  AND starts_with(c.section, %(section)s) AND strpos(c.content, %(quote)s) > 0
ORDER BY c.ordinal LIMIT 1
ON CONFLICT (list_no, passage, bill) DO UPDATE SET
    sentence = EXCLUDED.sentence, bill_number = EXCLUDED.bill_number,
    title = EXCLUDED.title, section = EXCLUDED.section,
    excerpt = EXCLUDED.excerpt, source_url = EXCLUDED.source_url,
    related = EXCLUDED.related, reviewed_on = EXCLUDED.reviewed_on,
    reviewed_by = EXCLUDED.reviewed_by,
    note_lt = EXCLUDED.note_lt, note_en = EXCLUDED.note_en
RETURNING list_no, passage, bill, section, excerpt
"""


def apply_reviews(conn, path: Path = REVIEWS) -> int:
    reviews = json.loads(path.read_text("utf-8"))
    for review in reviews:
        row = conn.execute(REVIEW_SQL, review).fetchone()
        if row is None:
            raise SystemExit(
                f"{path.name}: nothing found for list {review['list']}, "
                f"{review['bill_number']}, {review['section']}"
            )
        conn.execute(
            "UPDATE promise_matches SET excerpt = %s "
            "WHERE (list_no, passage, bill) = (%s, %s, %s)",
            (excerpt_of(row[4], row[3]), *row[:3]),
        )
    return len(reviews)


def load(args: argparse.Namespace) -> None:
    from ingest.db import ensure_schema
    from ingest.programmes import read_programmes

    from .embed import stored_model
    from .retrieval import ensure_stats

    programmes = read_programmes()
    ensure_schema()
    with psycopg.connect(DATABASE_URL) as conn:  # one transaction: all or nothing
        ensure_stats(conn)
        label = f"{EMBEDDING_MODEL}@{EMBEDDING_DIM}"
        if stored_model(conn) != label:
            raise SystemExit(f"the bills carry {stored_model(conn)}, not {label}")
        new = store_programmes(conn, programmes)
        matches = find(conn)
        store_matches(conn, matches)
        reviewed = apply_reviews(conn)
    print(f"{new} sentences embedded, {len(matches)} pairs found by search")
    print(f"{reviewed} pairs checked by a person ({REVIEWS.name})")
    report(args)


COVERAGE_SQL = """
SELECT p.list_no, p.party, count(DISTINCT p.passage) AS passages,
       count(DISTINCT m.passage) AS with_bills, count(m.bill) AS pairs,
       count(m.bill) FILTER (WHERE m.related) AS checked,
       (SELECT count(*) FROM mps
        WHERE nominated_by = p.party AND term_id = %s) AS nominees
FROM programme_passages p
LEFT JOIN promise_matches m ON (m.list_no, m.passage) = (p.list_no, p.passage)
     AND m.related IS DISTINCT FROM false
GROUP BY 1, 2 ORDER BY 1
"""


def report(args: argparse.Namespace) -> None:
    with psycopg.connect(DATABASE_URL) as conn:
        rows = conn.execute(COVERAGE_SQL, (TERM_ID,)).fetchall()
    print("| List | Passages | With bills | Pairs | Checked | MPs nominated |")
    print("|---|--:|--:|--:|--:|--:|")
    for number, party, *counts in rows:
        print(f"| {number}. {party} | " + " | ".join(map(str, counts)) + " |")
    totals = [sum(r[k] for r in rows) for k in range(2, 7)]
    print("| Total | " + " | ".join(map(str, totals)) + " |")


def sample(args: argparse.Namespace) -> None:
    """Random pairs from each list, with looser thresholds than the published
    ones, so that a reader can see where wrong pairs begin."""
    import random

    with psycopg.connect(DATABASE_URL) as conn:
        pairs = find(conn, min_similarity=args.similarity, min_coverage=args.coverage)
    rng = random.Random(args.seed)
    for number in sorted({p["list_no"] for p in pairs}):
        own = [p for p in pairs if p["list_no"] == number]
        for p in rng.sample(own, min(args.per_list, len(own))):
            print(
                f"{p['list_no']}.{p['passage']} {p['bill_number']} "
                f"z={p['similarity']:.2f} c={p['coverage']:.2f} "
                f"{p['title_words']}\n  „{p['sentence']}“\n  {p['title']}\n  "
                f"{excerpt_of(p['content'], p['section'])[: args.chars]}\n"
            )


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("load", help="find the pairs and store them").set_defaults(func=load)
    sub.add_parser("report", help="passages and pairs per list").set_defaults(
        func=report
    )
    p = sub.add_parser("sample", help="random pairs to read by hand")
    p.add_argument("--per-list", type=int, default=4)
    p.add_argument("--similarity", type=float, default=3.5)
    p.add_argument("--coverage", type=float, default=0.1)
    p.add_argument("--chars", type=int, default=350)
    p.add_argument("--seed", type=int, default=1)
    p.set_defaults(func=sample)
    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
