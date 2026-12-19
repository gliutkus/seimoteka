# Keeping the public record current

This is a launch plan. The bulk command works today. The timed worker, live
homepage data and alerts below still need to be deployed and tested.

## What runs today

The public Compose stack starts Postgres, the API with a built copy of the
website, Caddy and a retention job every six hours. The public API role cannot
write parliamentary records. The Mac stenogram check and GitHub workflow
report gaps. They do not import new records. The update button starts
`python -m ingest.update run` on the machine running the knowledge-base UI.

The default portal path checks votes against the existing record and loads the
portal portion in a transaction. It then finds stenograms, updates search
statistics and attempts embeddings. A successful update can still report
skipped embeddings or missing sittings. It does not import planned agendas,
refresh the MP roster, fetch bill texts or notes, write explanations, choose
the lead story or refresh the website's static files.

## Proposed daily operation

Use one private worker on a persistent host with a systemd timer set to
`Europe/Vilnius` and catch-up after downtime. Store raw downloads, checkpoints
and locks on persistent disk. Give the worker its own database role scoped to
record tables and sequences, no user data, and a separate capped provider key.
Keep the public API role unchanged. Test source access from the actual host
first. If e-seimas refuses the host, keep collection on a permitted machine
and transfer validated public records via a private connection. Never expose
Postgres or the operator UI publicly.

| Vilnius time | Job | Publication rule |
| --- | --- | --- |
| 06:00, 13:00, 20:00 | Run the portal update, then check the next sitting agenda and roster independently | Publish verified totals immediately. Keep the last good data for any failed source and show its date. |
| After each import | Refresh the calendar and party figures. Select the lead from reviewed stories, falling back to the latest dated vote | A reader can see the tally before any model finishes. Never present an old agenda as today's. |
| After each import | Fill missing vote explanations, newest first. Prioritize votes whose sitting transcript is available | Save only summaries that pass source and model checks. Mark incomplete coverage explicitly. |
| 01:00 | Reconcile late votes, missing sittings, corrected transcripts, bill versions, notes and unembedded passages | Rebuild search statistics and embed changed content. Queue affected explanations for rechecking. |
| 03:00 | Back up PostgreSQL and worker state to encrypted off-host storage | Verify backups and rehearse a restore on an isolated database monthly. |
| Once daily on the review machine | Search YouTube for new candidates | Keep audio and voice processing local. Publish reviewed speakers and episode metadata only after human confirmation. |
| Weekly and after changes | Check mandates, party programmes, ethics records and manually curated links | Review unresolved identities and sourcing gaps before changing labels. |

### Missing explanations

From the repository root with the worker's environment, preview the last
five Vilnius calendar dates including today. The first command makes no
model calls. The second spends credits and inserts up to 50 missing results.

```sh
python -m rag.explain_batch --days 5
python -m rag.explain_batch --days 5 --limit 50 --apply
```

Use `--through YYYY-MM-DD` for historical windows. The batch takes a PostgreSQL
session lock, commits per vote and preserves existing explanations, including
human reviews. Rerun after partial failure. Each vote page requires individual
results. Resolutions without individual results are excluded from this count.
The limit counts votes, not dollars. The website's chat budget does not cap
batch calls. Compare provider charges with reported cost, including failed
requests. Set a provider spending cap before scheduling.

A missing-only scan cannot refresh stale explanations. Record a fingerprint
of the motion, tally, exact bill version and debate sources on generation.
On change, regenerate into staging, retain the previous version and require
review before replacing a human-approved explanation. Keep a durable backlog
for late records outside the five-day window. Alert on repeated failures so
one bad record cannot keep consuming the daily limit.

### Publishing the brief

The morning brief is a calendar of records. It does not require a model call.
Today `web/export_brief.py` and `web/export_parties.py` write files under
`web/public` before the build. The running image serves `web/dist`, and the
lead in `web/src/Daily.tsx` has a fixed date, text, count and link. Updating
Postgres alone does not update those assets.

Prefer read-only API endpoints backed by the same database for the calendar
index, requested month and lead. Retain the current JSON shape, constrain
month input, cache by successful import revision and revalidate on page
focus or Vilnius midnight. Replace the client’s indefinite cache. Move
changing party totals to live queries as well. If keeping exports, package
the scripts separately, validate a complete revision and switch the served
directory atomically. Keep the prior revision available on failure.

### Launch gates

- Run twice against a staging copy. Confirm imports do not duplicate data,
  alter accounts or lose reviewed explanations. Apply schema migrations as
  the owner before running the worker. Move runtime DDL out of the portal
  loader before granting restricted write access.
- Obtain working agenda and roster feeds. The portal votes alone cannot
  identify every current MP or supply future agendas. Check exact bill text
  coverage separately from explanatory notes. The notes loader replaces its
  corpus, so avoid scheduled full reloads until it can preserve unchanged
  embeddings.
- Log the last attempt and last success per source, latest vote and agenda
  dates, unlinked voters, missing transcripts, pending embeddings, explanation
  coverage and spend. Alert after a missed run, failed verification or a
  stalled backlog. Compare against scheduled sittings to avoid weekend alarms.
- Test a blocked source, a provider outage and a worker restart. Keep serving
  the last good records. Retry only failed stages, with bounded backoff.
  Verify the published month's daily counts against the database and open
  one new vote page before marking the refresh healthy.

## Checking coverage

Run these read-only checks against the same database the website uses.
Days without a sitting need no explanations. A missing day in the first
query may also mean an import failed, so check the upstream sitting list too.

```sql
WITH recent AS (
    SELECT v.id, (v.voted_at AT TIME ZONE 'Europe/Vilnius')::date AS day
    FROM votes v
    WHERE v.has_individual_results
)
SELECT day, count(*) AS pages, count(e.vote_id) AS explained,
       count(*) FILTER (WHERE e.vote_id IS NULL) AS missing,
       count(*) FILTER (WHERE e.content->'gaps' ? 'no_debate') AS without_debate,
       count(*) FILTER (WHERE e.content->'gaps' ? 'no_bill_text') AS missing_bill_text
FROM recent r LEFT JOIN vote_explanations e ON e.vote_id = r.id
WHERE day BETWEEN (now() AT TIME ZONE 'Europe/Vilnius')::date - 4
              AND (now() AT TIME ZONE 'Europe/Vilnius')::date
GROUP BY day ORDER BY day DESC;

SELECT doc_type, max(doc_date) AS latest, count(*) AS documents
FROM documents GROUP BY doc_type ORDER BY doc_type;
SELECT max(s.starts_at AT TIME ZONE 'Europe/Vilnius') AS latest_agenda
FROM sittings s JOIN agenda_items a ON a.sitting_id = s.id;
SELECT doc_type, count(*) AS missing_embeddings
FROM chunks WHERE embedding IS NULL GROUP BY doc_type;
```
