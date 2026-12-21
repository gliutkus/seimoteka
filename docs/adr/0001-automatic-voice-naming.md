---
status: accepted
---

# Automatic voice naming, earned by shadow tests

Decided by Gvidas on 2026-11-22. The project's rule says identity is never
inferred from a voice, a title or a description (`ingest/interviews/__init__.py`).
That rule stays in force until the bar below is met. After that, a voice may be
named automatically, so that interviews can be added without hand review. A wrong
name, meaning one MP's words filed under another, is never acceptable. A miss is
acceptable, because the voice is left unnamed and a person assigns it.

- **Assisted review (2026-12-19).** The administrator sees preselected
  suggestions for MPs and recurring speakers. A person listens and confirms
  or changes the names before loading. Showing suggestions excludes the
  episode from blind validation, even when all suggestions are rejected.
- **Blind reviews.** Reviewers saving names for administrator approval
  receive no preselection. Only confirmed blind interview voices count as tests. Sitting audio builds voice profiles and helps
  choose the model, but uses the same microphones throughout and proves nothing
  about interviews.
- **The bar.** 300 interview voices with no wrong name, which bounds the error
  rate under about 1%. Any wrong name resets the count and makes the threshold
  stricter. Several clips of one voice count as one test.
- **Elimination only supports a match.** A known host, a guest named in the
  title, and one remaining voice may lower the threshold. That voice must still
  match the guest's voice profile, and the lower threshold needs its own 300
  tests. Elimination alone fails on played clips, wrong or incomplete titles,
  and merged voices.
- **Passage by passage.** A named voice gives its name only to passages that
  match the profile on their own. Inserts (adverts, jingles, played clips),
  passages too short to check, and voices that match nobody stay unknown.
  Inserts that recur across a channel's episodes are cut out before the voices
  are split.
- **Hosts are found, not chosen.** A host is a voice that recurs across a show's
  episodes and that a person confirmed once. Hosts are never picked from a list
  of names. Their profiles keep them off the MP shortlist and are never used to
  attribute their words in the corpus.
- **Local only.** Voice profiles are biometric data under GDPR Art. 9. They are
  kept on the maintainer's computer, outside git, with an encrypted backup, and
  never in the deployed database. The public app shows the outcome: the passage,
  the speaker, "atpažinta pagal balsą", the score, a link to the moment, and a
  way to flag it. A flagged and corrected passage becomes a new test.

## Changed on 2026-12-20: MPs with long profiles are named now

Decided by Gvidas. The 300-test bar still holds for everyone else. One rule, the
same for every MP, names a voice without a person (`ingest/interviews/auto.py`):

- The MP's profile holds at least 20 minutes of speech from at least 10 sittings
  (48 MPs on this day; others join as they reach it).
- That MP ranks first and scores 0.70 or more, not 0.60.
- The name goes only on passages of 5 s or more that rank the same MP first by
  themselves.
- The interview waits for a person when another voice may be an MP's, or when an
  MP named in the title may have been missed.

Evidence: of 82 reviewed interview voices, 33 belong to these MPs. The rule names
25 of them (14 MPs) and leaves 8. It also named one voice the reviewer had left
unnamed, which Gvidas then confirmed as that MP (`w8zYSIgLvf4`, voice F). The best
score of anyone else was 0.59. No wrong name in 82 voices still allows an error
rate of up to about 4%, and 0.70 was chosen on the same voices, so:

- Such passages say "atpažinta pagal balsą".
- They are not tests of the matcher and never become voice samples.
- The operator's page `?p=bulk` runs the waiting videos in bulk and plays the
  longest passage of each named MP. Marking a name wrong there, or giving the
  voice to someone else in a review, takes the interview out and stops automatic
  naming until it is settled.

## Changed on 2026-12-21: the score decides, not the length of the profile

Decided by Gvidas: name what scores high, ask about the rest. A voice is named when
an MP ranks first, scores 0.70 or more and is at least 0.15 ahead of the next MP.
Twenty minutes of sittings are no longer needed. Two minutes from 3 sittings are,
which 128 MPs have. When an interview waits for a person has not changed.

Evidence, on every voice confirmed by then (144 reviewed by a person and 40 named by
the rule and checked by ear):

- 85 voices scored 0.70 or more, 42 MPs, all right. 15 of them belong to MPs the
  20-minute rule left out, with profiles from 136 seconds up.
- The best score of a wrong MP was 0.606, and that MP was 0.03 ahead of the next.
- The lead costs one right voice in 85. It is kept because a wrong name is worse
  than a question.

No wrong name in 85 still allows an error rate of up to about 3.5%, and most of these
reviews showed the suggestion before the answer. A wrong name still stops automatic
naming.

Later the same day, for an MP the title or description names: 0.55 is enough, with
the same lead of 0.15. Two independent signs agree, since the matcher picks among
about 130 MPs without seeing the title. All 105 confirmed voices where the title's
MP ranked first with that lead were right. Only 8 of them scored between 0.60 and
0.70 and none between 0.55 and 0.60, so the lowest part rests on the argument, not on
tests. The best wrong MP with that lead scored 0.518, and no title named them.

An MP a person has confirmed in 3 interviews is no longer put up for a check by ear.
This holds for every MP; a wrong name can still be marked from the full list.

## Considered options

- **Suggestion only, forever.** Safe, but it keeps hand review as the bottleneck.
- **Automatic naming after 100 tests.** That proves only under about 3%: one
  interview in about 30 could carry another MP's words.
- **Profiles in the deployed Postgres.** One database, but it puts biometric data
  on a public server, where a leak would identify these people in any recording.
