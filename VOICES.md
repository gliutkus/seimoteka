# Recognising MPs' voices in interviews: proposal

Written 2026-11-22. This is a proposal backed by a small trial. Nothing in the app
has changed. It ends with the decisions Gvidas needs to make.

## The short answer

- **Voice matching can suggest a voice. It cannot name one.** We compared the
  13 voices people confirmed in the reviewed interviews with voice profiles from
  Seimas sittings. The right MP came first for 8 to 10 of the 13 and was in the
  top three for 10 to 12. At the one threshold that made no wrong MP
  suggestions, only 7 of the 13 were found.
- **Comparing voices inside one interview works well.** Two voices a person gave
  to the same MP scored 0.90–0.97 against each other. The one pair given to two
  different people scored 0.64. This already finds voices that people left
  unnamed but that are very likely an MP they named elsewhere in the same video.
- **Recommendation:** show the review page a shortlist of likely MPs for each
  voice, plus "this voice sounds like voice B". The reviewer still picks every
  speaker, and nothing is pre-selected. A match never names a speaker on its
  own. Changing that is Gvidas's decision, and this trial gives no grounds for
  it.

## 1. Where reference voices can come from

**lrs.lt.** Checked on 2026-11-22 with the project's client (`ingest/http.py`:
cache, delay floor, contact address). `www.lrs.lt/robots.txt` and the home page
returned 403 (Cloudflare). `apps.lrs.lt` timed out. We did not try to get past
the block. So we could not check lrs.lt's own video archive or its terms.

**The Seimas's own YouTube channel, "Atviras Seimas"**
(`UCN6ZSYI-7pxml6bE_zrTgow`). It publishes whole sittings. For example,
`LLNkgjNzCHA` is "Seimo rytinis posėdis Nr. 65", 2025-06-26, 11,062 s. Each
sitting's stenogram is already in the database, so we know who speaks and in what
order. An untracked experiment from 2026-10-01/02, `bench/voices.py`, does the
labelling:

1. It downloads the sitting's audio and transcribes it with the harvest's pinned
   Whisper model, keeping the time of each word.
2. It finds word triples that appear exactly once in both the stenogram and the
   transcript. It keeps only those that run in the same order (a longest
   increasing subsequence), so each stenogram turn gets a start and end time.
3. It keeps turns of at least 5 s with enough of these matches. It cuts 1 s from
   each end and embeds the turn. Then it deletes the audio.

Three sittings, from 2025-06-26, 2026-06-04 and 2026-09-15, gave 444 turns from
86 MPs: 348 minutes. Inside the sittings this works. With each turn left out in
turn, 388 of 421 turns matched their own MP's profile (92%). So the labelling is
mostly right, though this test cannot catch every wrongly labelled turn.

Neutrality: every MP gets a profile the same way, from sittings taken in date
order until each MP has enough speech or the term runs out. Nobody is picked.
MPs who rarely speak get thinner profiles. That is a coverage gap, and the
review page should show how many seconds each profile holds. Cost: a sitting is
hours of audio to download and transcribe on this computer, so profiles for every
current MP need many sittings, run in the background and one at a time
under the harvest lock.

**Voices people already confirmed in reviewed interviews.** These come from the
same kind of studio recording as the voices we want to match, so they are the
better reference. They grow with every review. Today there are 13 voices of 7
MPs who also have sitting profiles, in 9 videos. Only Skvernelis appears in two
interviews, so this source is still tiny.

## 2. How to match

We use the same model as `ingest/interviews/voices.py`: WeSpeaker ResNet34
trained on VoxCeleb, run by sherpa-onnx on the CPU, on this computer, with no
new dependency. Audio is cut into 10 s pieces. The piece vectors are averaged and
scaled to length 1. An interview voice uses at most 180 s of its longest
utterances and needs at least 20 s. A sitting profile averages an MP's turns,
weighted by length.

Four scoring methods were compared:

- **A.** Raw cosine against the sitting profiles.
- **B.** The same after centring. Sitting vectors subtract the mean sitting
  turn; interview vectors subtract the mean interview voice from the other
  videos.
- **C.** B plus S-norm. Each score is z-normalised against a cohort: for the
  interview voice, all MP profiles; for the profile, interview voices from the
  other videos.
- **D.** C, with confirmed voices from other interviews added as references for
  their MP.

Nothing from the video under test is used for its means or its cohort.

The weak point is the change of channel. Raw cosine ranges from 0.75 to 0.96
between any two voices: the recording setup dominates the score. Centring and
S-norm help with thresholds but do not fix the ranking. A newer speaker model
trained on more speakers and languages could close the gap. Candidates are the
larger WeSpeaker, 3D-Speaker (CAM++, ERes2Net) and NeMo TitaNet models released as
ONNX for sherpa-onnx. They are not measured yet. Comparing them means
re-downloading the three sittings' audio, because the experiment deleted it.

## 3. Accuracy on the reviewed interviews

The test set is every reviewed voice with at least 20 s of speech: 32 voices in
10 videos. Of these, 13 are MP voices with a sitting profile and 1 belongs to an
MP without one (Janušonienė, 0 s in these sittings). One belongs to a named
non-MP (a journalist), and 17 are unnamed. To reproduce, from `files/`:
`uv run --group bench python -m bench.voices report`.

| Method | Right MP first | Right MP in top 3 | Right / wrong MP suggestions and unnamed voices flagged, at a threshold |
|---|---|---|---|
| A. raw cosine | 8/13 | 10/13 | at any threshold that finds them: 8 right, 5 wrong, 15–17/17 flagged |
| B. centred | 7/13 | 11/13 | ≥ 0.6: 4 right, 0 wrong, 6/17 flagged |
| C. centred + S-norm | 6/13 | 12/13 | ≥ 3.5: 2 right, 0 wrong, 2/17 flagged |
| D. C + other interviews | 10/13 | 12/13 | ≥ 3.0: 7 right, 0 wrong, 2/17 flagged; ≥ 2.5: 9 right, 1 wrong, 4/17 flagged |

How each MP fared:

- **Šimonytė, Širinskienė and Sysas:** first under every method.
- **Birutis:** first with raw and centred scores, second with S-norm.
- **Skardžius:** both voices first with raw cosine; after centring, one of them
  is second.
- **Skvernelis:** not first against the sittings under any method (ranks 2–10).
  First in all four voices once his other interview is a reference. This is the
  whole gain from C to D.
- **Žemaitaitis:** ranked 11–14 under every method. His profile holds only 165 s
  of sitting speech, against a 370 s interview voice.

Limits of this test:

- 13 voices of 7 MPs is anecdote, not a measurement.
- An unnamed voice is not proof of a non-MP. People leave a voice unnamed when
  unsure, so a "flagged" unnamed voice may be a correct suggestion.
- Only one named non-MP voice exists, so the false-suggestion rate on real
  non-MPs is almost unmeasured. Naming hosts on the review page ("add a speaker")
  would give real negatives.
- The 92% inside the sittings is on the same recording setup throughout, so it
  is an upper bound.

**Within one video** (raw cosine between voices):

- Voices given to the same person: 0.90–0.97 (5 pairs).
- The one pair given to different people: 0.64.
- An unnamed voice against a named MP's voice: usually ≤ 0.84, with two
  exceptions:
  - `1trotgNMmRs` voice 2 (181 s, unnamed) scores 0.98 against Janušonienė's
    voice 1.
  - `w8zYSIgLvf4` voice 9 (88 s, unnamed) scores 0.89 against Sysas's voice 5.
    It also scores 3.61 against his sitting profile.

  Both are very likely those MPs' speech, split off as separate voices. A hint
  threshold of about 0.88 flags exactly these two.

**Something else the trial found:** `Q_7ELBFeFBQ` (Robertas Kaunas and Linas
Kojala) is loaded with 21 passages and none attributed to anyone. Kaunas was
given voice C, which has 0 s of speech. Voice A (1,459 s) and voice B (300 s)
are unnamed. Neither scores close to Kaunas's sitting profile (ranks 18 and 40
by raw cosine). The voice split may have merged the two speakers. Nothing
wrong is attributed, but the interview adds no Kaunas passages. It is worth
reviewing again, splitting the voices with a set count.

## 4. How a match is shown

Show it as a suggestion, never as the default:

- On the review page, under each voice, add a line such as "Panašiausi balsai:
  X (posėdžiai, 9 min), Y, Z". It shows the top three, or nothing when no score
  passes the threshold, and how much reference speech each MP has. The box stays
  on "nobody". The reviewer still listens and picks, and the "Pasiklausiau ir
  patvirtinu" box stays. A pre-selected answer would turn review into clicking
  OK.
- Rank against every MP with a profile, not only the people the video's title
  names. Then the hint is evidence independent of the metadata.
- Show a merge hint: "Balsas D skamba kaip balsas A (Algirdas Sysas)", from the
  within-video score.
- Record each suggestion and the reviewer's answer in `job.json`, so accuracy
  can be measured on every new review instead of on 13 voices.
- When an interview is loaded, its confirmed voices become references for their
  MP (method D). The audio is still deleted. Only the 256-number vector is kept.

Why nothing stronger: at the only threshold with no wrong MP suggestions, half
the real voices are missed and 2 unnamed voices are still flagged. A wrong
automatic match would quote one MP's words as another's. That is exactly the
false attribution the project's rules exist to prevent. Speech in a voice
nobody named still has no speaker.

## If approved: what to build

1. A `voice_references` table in Postgres: MP id, source (sitting or interview),
   source id, seconds, model, and a 256-dimension vector. It stays in the one
   database, as with chunks.
2. Move the sitting labelling from `bench/voices.py` into `ingest/interviews/`,
   with a command that works through "Atviras Seimas" sittings in date order,
   one at a time, under the harvest lock.
3. Embed each voice after separation, then show the shortlist and merge hints
   on the review page.
4. Add confirmed voices as references on load, and write a regenerated accuracy
   report to `reports/voices.md`.

The within-video merge hint (part of step 3) needs no sitting audio and could
come first on its own. The rest is larger: most of the time goes on harvesting
sittings, not code.

## Decisions for Gvidas

1. Suggestion only, as above, or not at all? This proposal does not ask for
   automatic attribution.
2. Harvest sitting audio from the Seimas YouTube channel for profiles of every
   MP? This means hours of audio per sitting, downloaded and transcribed here.
3. Compare a larger speaker model first, which means re-downloading the three
   trial sittings, or build with the current one?
4. Re-review `Q_7ELBFeFBQ`?
