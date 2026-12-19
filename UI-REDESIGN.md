# Seimoteka UI redesign — implementation checklist

**Start with item 1.** If asked to do the next task, take the first unchecked
item, verify it, and record the evidence here. The other items describe
subsequent work. This document stands alone without the design conversation.

Seimoteka helps people understand Lithuania’s 2024–2028 Seimas using official
records. A returning visitor should quickly understand the day’s business.
Someone investigating a vote should be able to identify an MP, see how they
voted and open their profile without losing track of the vote.

## Checklist

- [x] 1. Refine the interactive MP preview on the dedicated voting page.
- [x] 2. Restyle the voting page and clarify the result.
- [x] 3. Build the daily homepage with a lead story, morning brief and calendar.
- [x] 4. Launch party profiles and the first Promise Tracker UI. Further evidence review and analytics are listed below.
- [x] 5. Prototype concise chat answers with supporting excerpts.

## Design and code context

The [interactive gallery](web/concepts.html) contains sample data. Numbers below
refer to its menu. Use the designs as references only. The requirements below
also work if the gallery is unavailable. Never ship its fictional data.

Extend the React and TypeScript app in `web/src`. Start with `App.tsx` for
navigation and `i18n.tsx` for translations. Preserve Lithuanian and English,
existing links, chat history, streaming answers and verifiable citations.
Check current API coverage before adding fields. Distinguish missing data
from zero results. Keep the existing app usable between iterations.

### 1 · Interactive voting diagram — 01 Chamber

**Already present:** `RecordPages.tsx` renders VotePage at `?v=<vote_id>`.
`Hemicycle.tsx` draws a semicircle, previews on hover and pins on click.
`mp.tsx` supplies a detailed shared card and profile link. Extend these
components. Keep the diagram on the vote page, off the homepage.

**Done when**

- One dot represents each MP listed for that vote, keyed by MP ID. Use
  the recorded choice, including non-voting and alternative choices. Never
  hardcode 141 dots. Explain that grouping by parliamentary group is schematic.
- Hover highlights the dot and opens a compact preview showing a small
  portrait, full name, political party, choice on this vote and profile link.
  Use an initials fallback for missing photos. Verify party data against
  the API and `api/record.py`. A parliamentary group (frakcija) does not
  establish party membership. Label it separately. Prefer verified membership at the vote,
  then dated VRK declarations, then clearly labelled nomination information.
- Moving from the dot to the card keeps it open. Hover alone never navigates.
  Selecting the link opens the matching `?mp=<mp_id>`. Moving between MPs
  never leaves the previous MP’s information visible under the new selection.
- Click or tap pins the card. Escape and outside interaction dismiss it.
  Keyboard users can reach the same preview and profile via the member table
  or diagram. The card stays within the viewport on phones and at chart edges.
- Test two different MPs, a missing portrait or party, and the complete
  hover → card → profile path. Keep the full profile available. Recent votes
  in this compact preview are optional, even though the shared card has them.

### 2 · Vote details — 01 Chamber + 05 Vote tracker

Use 01’s cream background (#F3F5EF), dark green text (#142E29) and green
accent (#00765C) with 05’s richer result breakdown. Keep a readable legend
and member table so colour is never the only way to determine a vote.

**Done when** the proposal, date, stage when available, result, counts,
percentages and official record are easy to find. State the percentage
denominator. Compare against an official vote and explain any difference
between published totals and individual records. Check a narrow screen.

### 3 · Daily homepage — 03 The daily + 16 Morning brief + 09 Session calendar

Lead with **Pagrindinė tema**, the main parliamentary story of the day.
Follow with separate sections for yesterday’s outcomes and today’s agenda.
Put a compact calendar beside the brief on desktop and below it on mobile.
Keep chat easy to reach.

**Done when** selecting a date updates the dated overview, users can return
to today, and scheduled items are clearly distinct from completed decisions.
Use Vilnius dates and link to source records. Test a sitting day, a day with
no sitting and unavailable data. Agree on the lead selection method before
automating it. Never invent a story to fill an empty day.

### 4 · Party pages, term activity and 18 Promise tracker

- [x] Link the party name in the vote preview to a party page. Preserve
  the vote and affiliation basis. Show a breakdown of this vote, filters,
  links to MP profiles and expandable individual activity.
- [x] Add permanent list URLs, a directory, party overview, VRK programme pages,
  sortable nominee participation and mandate dates.
- [x] Add unanimous and split roll-call filters and topic matches between
  programme passages and votes with links to available bills.
- [ ] Add verified membership histories and mandate changes. Maintain the
  selected vote as optional context. Keep electoral lists, coalitions,
  party membership and parliamentary groups distinct.
- [x] **Voting across the term.** Filter by date, subject and stage.
  Show participation and the distribution of choices, including A/B votes.
  Show the share of votes with unanimous choices and the share split.
  Compare only votes with two or more recorded choices by eligible MPs,
  counting abstentions as a choice. Exclude missing votes from agreement
  and report them separately. Link every total to the underlying roll calls.
- [x] **Where members differed.** Show which votes split the party, how
  each MP voted and how often MPs agreed with each other. Show denominators,
  ties and small samples. Avoid treating the largest bloc as an official position.
- [x] **Projects.** List bills, resolutions and amendments initiated or
  co-sponsored by party MPs. Include author, date, progress, outcome and
  official links. Count each project once. Distinguish individual sponsorship
  from proposals formally submitted on behalf of the party.
- [x] **Member activity.** Provide a sortable table for participation,
  proposals, co-sponsorship, speeches and committee activity where recorded.
  Account for time in office. Show missing coverage separately from zero.
  Allow readers to inspect the records behind each measure. Do not equate
  a missing vote with absence or combine counts into a single activity score.
- [ ] **Promise tracker.** Pair each programme commitment with its exact
  source passage, bills, votes and documented actions. Include contrary
  evidence and unresolved gaps. A supporting vote alone does not establish
  fulfilment. Defer automated ratings until criteria are agreed.
  *Built, 19 December 2026, but still open:* each passage shows the bills a search
  found, their stages, every vote for and against, and what is missing. Only 25 of
  215 passages have a bill, 46 of the 48 pairs have not been checked by a person,
  and government actions are not in the data (`reports/promises.md`).

**Data dependency.** The term snapshot groups MPs by their 2024 nominating
list. Never treat those counts as historical party membership. Only label
a passage as reviewed after checking its specific proposal and bill text.
Topic searches may include unrelated bills or omit relevant actions.

### 5 · Chat answer prototype — 15 Fact check + 12 Document reader

Start with the finding, then show evidence. Let readers open the supporting
passage in context and follow the official link. Try 19 Question cards’
warm cream and terracotta palette here as a design experiment.

**Done when** a supported answer, a question with insufficient evidence
and a follow-up all work with existing citations and conversation context.
Keep uncertainty visible. Review the prototype before applying this style
elsewhere.

## Handoff and verification

For each implementation, add or update relevant tests in `web/tests`.
From `web/`, run `npm run build` and `npm test`. Check the changed flow
at phone and desktop widths. Record what passed, what was blocked and any
remaining data gaps below. Check a box only when its acceptance criteria
are met. Existing partial functionality alone does not close an item.

**Open design choices:** 04 Research desk is inspiration only. A standalone
transcript reader, recent votes in the compact preview and broader use of
19’s colours remain undecided.

### Completion evidence

**1 · 18 December 2026.** Compact chamber preview implemented in
`web/src/Hemicycle.tsx` with shared positioning in `web/src/mp.tsx`.
The member table retains its detailed card. Production build passed,
21 Playwright tests passed with mocked API responses (including desktop
hover to profile, keyboard switching and phone tap), and 19 API tests passed
against the test schema. No live end-to-end verification.

**1 · Portrait and affiliation follow-up.** All 148 local MP IDs matched
the [portrait mapping](web/public/portraits/sources.csv) and served distinct
images, including all 140 in vote −60069. The owner decided on 2026-12-19 to publish
them (see [use](web/public/portraits/README.md)). The preview links to 2024 VRK declarations where available
(131 members), otherwise showing nominations. Parliamentary group is separate.
The preview opens from the dot over 340 ms with a staggered reveal when switching MPs. Reduced motion disables these effects.
Build and 23 browser tests passed. See [TODO](TODO.md) for the future vote
explainer agent. Do not infer membership from nomination or group.

**2 · Voting page.** Verified vote −60069 at 375 and 1280 px. The cached
Seimas XML (dad3eddde436edf11cf5.xml) carries a discrepancy comment, but
its aggregate and individual counts agree with the API (96 for, 0 against,
12 abstentions, 32 without a vote). Percentages use 108 votes cast. Tested
a mismatched fixture, MP filters, phone navigation and the popup scroll
guard. Production build and all 30 browser tests passed.

**3 · Homepage UI, 19 December 2026.** The manually selected lead links
to vote −61279. The calendar loads a static snapshot in Vilnius time.
Refresh it from the repository root with
`PYTHONPATH=. .venv/bin/python web/export_brief.py` before rebuilding.
Vote data currently ends on December 17 and agendas on September 22.
The UI shows unavailable records explicitly. No automated editorial
selection or scheduled data refresh is enabled. Checked 375 and 1280 px,
a date rollover, missing records, chat focus and navigation. Build and
all 32 browser tests passed.

**4 · Initial party profiles and Promise Tracker.** From the repository root,
refresh with `PYTHONPATH=. .venv/bin/python web/export_parties.py` using
the cached VRK booklet and local database. The snapshot contains 15 lists,
215 programme passages and 4,430 votes through 2026-12-17. Compared all
participation and agreement totals against independent SQL. Checked bill
XVP-374(3), Article 32(3), for the pension example on lists 3 and 11.
Production build and all 34 browser tests passed.

**4 · Voting, differences, activity and mandates, 19 December 2026.** Live from
`api/parties.py`, shown by `web/src/PartyRecord.tsx`. Entries, votes cast,
unanimous, split and uncompared votes equal independently written SQL for all
nine parties with MPs (largest: 230,057 entries, 2,841 unanimous, 1,582 split).
Filters, pairs and activity were checked the same way for samples, including
MPs whose mandate began late (Jakavonytė, Targamadzė) or ended early (Mažylis,
Starkevičius). Votes from 22 September 2026 mostly have no stage in the record
and are found under “Stadija nenurodyta”.

- *Member activity*: proposals submitted alone and with others come from `api/projects.py`.
- *Membership histories* stays open: the page shows dated mandates and
  parliamentary groups, the 2024 declaration and the selected vote. No source in
  the database dates party membership, so none is stated.
- The roster is of 23 September 2026. Two MPs who have voted since (Masiulis,
  Paulauskė) have no nominating party in the data and are in no party's figures.
- 36 turns printed under one part of a double surname are shown apart, not counted.

**4 · Projects, 19 December 2026.** `ingest/submitters.py` reads who submits each
bill from its own text, `api/projects.py` serves it, and `web/src/Projects.tsx` is
the party page's tab. Refresh with `uv run python -m ingest.submitters load` after
bill texts are reloaded. Of 2,644 texts, 937 name a submitter, 206 have an empty
"Teikia" line and 1,501 have none. Of 2,182 signatures, 2,084 match one MP by full
name, 92 names match none and 6 name only a body. By project: 842 of the 1,757 with
a loaded text name a submitter, 127 say MPs submitted them without naming anyone,
and 788 say nothing. No bill text prints a submission date, so the first day on an
agenda is shown. A chair's signature counts as the committee's, and signers of a
revision stay with that revision. Compared 48 randomly sampled texts of every form
with their source: no errors. The roster's Jaroslaw Narkiewicz signs as "Jaroslav
Narkevič" (33 times, 27 as chair), which strict matching leaves unmatched.

**4 · Promise tracker, 19 December 2026.** Load the pairs with
`uv run --group docs --group rag python -m rag.promises load`. All 179 votes shown,
over 15 lists, matched a separate count of the live record. 34 of the 46 pairs found
by search were on the same matter when the coding agent read them. Checked 375 and
1280 px with real data.

**5 · Chat, 19 December 2026.** Answers open with the finding; each source opens
to the passages this turn retrieved (`web/src/Evidence.tsx`), with the official
link; how the search ran sits below. Checked live against the real API at 375
and 1280 px: a cited answer, a follow-up that kept the MP and the bill, and a
question the record cannot answer. Build, 36 browser tests and 381 Python tests
passed. The warm reader palette is used only inside the source reader.
