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
- [ ] 2. Restyle the voting page and clarify the result.
- [ ] 3. Build the daily homepage with a lead story, morning brief and calendar.
- [ ] 4. Add a party overview and an evidence-backed promise tracker.
- [ ] 5. Prototype concise chat answers with supporting excerpts.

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
- [ ] Add a permanent party URL and directory, party overview, official
  sources, and a dated list of members and mandate changes. Maintain the
  selected vote as optional context. Keep electoral lists, coalitions,
  party membership and parliamentary groups distinct.
- [ ] **Voting across the term.** Filter by date, subject and stage.
  Show participation and the distribution of choices, including A/B votes.
  Show the share of votes with unanimous choices and the share split.
  Compare only votes with two or more recorded choices by eligible MPs,
  counting abstentions as a choice. Exclude missing votes from agreement
  and report them separately. Link every total to the underlying roll calls.
- [ ] **Where members differed.** Show which votes split the party, how
  each MP voted and how often MPs agreed with each other. Show denominators,
  ties and small samples. Avoid treating the largest bloc as an official position.
- [ ] **Projects.** List bills, resolutions and amendments initiated or
  co-sponsored by party MPs. Include author, date, progress, outcome and
  official links. Count each project once. Distinguish individual sponsorship
  from proposals formally submitted on behalf of the party.
- [ ] **Member activity.** Provide a sortable table for participation,
  proposals, co-sponsorship, speeches and committee activity where recorded.
  Account for time in office. Show missing coverage separately from zero.
  Allow readers to inspect the records behind each measure. Do not equate
  a missing vote with absence or combine counts into a single activity score.
- [ ] **Promise tracker.** Pair each programme commitment with its exact
  source passage, bills, votes and documented actions. Include contrary
  evidence and unresolved gaps. A supporting vote alone does not establish
  fulfilment. Defer automated ratings until criteria are agreed.

**Data dependency.** The current UI uses one vote and individual MP cards.
Build term aggregates separately using dated affiliations and verified records.
Until then, keep every figure scoped to the selected vote or MP. Check a
party switch, an alternative vote, a tie and a record with no votes cast.
Verify phone layouts, Lithuanian and English labels, and source links.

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
