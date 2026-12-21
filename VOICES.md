# Recognising MPs' voices in interviews

Written 2026-11-22. The goal is to name MPs in interviews by their voice, with
no wrong names, so that interviews can be added without hand review. The rules
are in [ADR 0001](docs/adr/0001-automatic-voice-naming.md), and the terms (voice
profile, voice sample, wrong name, miss, insert, host) are in
[GLOSSARY.md](GLOSSARY.md). This file holds the measurements behind them. The
app has not changed, except for a "worth another listen" note on two
interviews.

## The short answer

- **Two newer speaker models recognise MPs far better than the one the app uses
  now.** On 14 voices that people confirmed in interviews, CAM++ (3D-Speaker,
  zh-en) and TitaNet (NeMo) each put the right MP first 14 times out of 14.
  The current WeSpeaker ResNet34 manages 12 of 14.
- **The average of those two models separates right from wrong best.** The
  weakest right match scores 0.611. The best wrong MP scores 0.512. Three voices
  that nobody named score above 0.53, and they are very likely real MP speech
  (see section 3).
- **This is still 14 voices of 9 MPs.** Zero errors in 14 tests only shows the
  error rate is probably below about 20%. ADR 0001 sets the bar for automatic
  naming at 300 confirmed interview voices with no wrong name, gathered in
  shadow mode. Until then, every match is a suggestion.

## 1. Voice samples from Seimas sittings

The Seimas YouTube channel "Atviras Seimas" (`UCN6ZSYI-7pxml6bE_zrTgow`)
publishes whole sittings, and each sitting's stenogram is already in the
database. lrs.lt itself returned 403 (Cloudflare) to the project's client, and
we did not try to get past it.

`ingest/interviews/sittings.py` labels a sitting this way:

1. It downloads the audio and transcribes it with the harvest's pinned Whisper
   model, keeping the time of each word. Long sittings are transcribed in 20
   minute slices.
2. It finds word triples that appear exactly once in both the stenogram and the
   transcript and lie inside one speaker's turn, and keeps those that run in the
   same order. Each stenogram turn then gets a start and an end time. (The 16
   sittings so far let an anchor cross into the next turn, so a turn could run
   up to two words into the next speaker's. The 1 s cut covers most of that.)
3. It keeps turns of at least 5 s with enough of these anchors, cuts 1 s from
   each end, and embeds each MP's turns in the sitting as one voice sample.
   Then it deletes the audio.

Voice samples and profiles are kept in a store on this computer only, outside
the repository (`ingest/interviews/profiles.py`; on macOS,
`~/Library/Application Support/Seimoteka/voices`, or `VOICE_STORE`). The word
times and aligned turns are not voices and stay in `data/youtube/voices/`.

Sittings are chosen by one neutral rule: greedily, until each MP has speech in
3 sittings, using the stenogram to estimate who speaks. A second rule
(`run --every`, 2026-12-11) then picks the sittings that bring the most minutes
to MPs still under 2 estimated minutes, counting short turns too, so that MPs
who seldom speak get a profile as well. Nobody is picked by name.

So far, 51 sittings give voice samples for 142 of the 148 MPs, 2,572 minutes in
all (on 2026-12-11; 26 sittings gave 134 MPs before). The median MP has 794 s.
4 MPs have under a minute, and 132 MPs appear in at least 3 sittings. Of the
channel's 13,134 videos, 173 of the 178 stenograms match a sitting video by
date and part of day. One more sitting was refused by YouTube (HTTP 403).

`profiles coverage` lists every MP the same way, with the seconds of speech in
their profile. 6 MPs have none from sittings:

- Landsbergis, Veryga, V. Sinkevičius and Blinkevičiūtė held the mandate for
  one day (2024-11-14), and Mažylis until 2024-12-05. None of them speaks in a
  stenogram.
- Puchovič speaks about 2.6 minutes in the record, but most of it is in two
  sittings with no matching video.

The oath ceremony (`ingest/interviews/oaths.py`, 2026-12-11) fills part of the
gap with no review. Each MP says "Aš, <name>, prisiekiu ... Dievas" alone at the
microphone. A sample is kept only when three things agree: the stenogram lists
the MP as sworn, the spoken name matches that MP (ratio 0.85 or more, and 0.10
above any other MP), and the oaths come in the stenogram's order. An MP heard
twice is dropped. The ceremony stream on 2024-11-14 (`qIyFvmqXtto`, sitting 237;
the interpreted stream is left out) gave 94 heard oaths and kept 90 of the 136
sworn MPs. Of the 46 not kept, 44 were not heard in the oath's words by speech
recognition and 2 were heard twice. Mažylis (20 s) and Puchovič (18 s) now have a
profile, so 144 of 148 MPs have one. The 4 who declined the mandate never
took the oath, and their profiles can only come from interviews a person has
reviewed.

With the oath samples, 5 MPs have under a minute: Puchovič (18 s), Mažylis
(20 s), Česlav Olševski (43 s), Giedrius Drukteinis (45 s) and Šarūnas
Šukevičius (57 s). The record holds little more of their speech.

Costs and limits:

- Transcription takes about 30 minutes for 4.4 hours of audio on this computer.
  Each sitting took about an hour in all.
- Sittings over 5 hours are skipped. One of 12 hours ran Whisper out of memory.
- The run must stay single: one process, one model at a time, at low priority.
  Two parallel runs with six models crashed the laptop on 2026-11-22.

## 2. Six speaker models compared

All of them run with sherpa-onnx on the CPU, with no new dependency. Audio is
cut into 10 s pieces, and each piece's vector is scaled to length 1 before
averaging.

"Sittings" tests each MP's speech in one sitting against profiles built from
the other sittings (749 tests). "Interviews" tests the 14 confirmed MP voices
against the sitting profiles. "Right with no wrong" counts the right matches at
the strictest threshold that still makes no wrong MP suggestion. "Other voices"
counts the 18 voices that are unnamed or not MPs and still score above that
threshold.

| Model | Seconds per 10 s piece | Sittings, right MP first | Interviews, right MP first | Right with no wrong | Other voices above it |
|---|---|---|---|---|---|
| WeSpeaker ResNet34 (split the voices until 2026-12-19) | 0.135 | 688/749 | 12/14 | 11 | 15/18 |
| WeSpeaker ResNet293 | 0.99 | 481/749 | 8/14 | 0 | 1/18 |
| WeSpeaker CAM++ | 0.059 | 336/749 | 2/14 | 0 | 6/18 |
| NeMo TitaNet large | 0.149 | 747/749 | 14/14 | 14 | 2/18 |
| 3D-Speaker ERes2NetV2 | 0.29 | 747/749 | 13/14 | 13 | 10/18 |
| 3D-Speaker CAM++ zh-en | 0.067 | 747/749 | 14/14 | 14 | 1/18 |

The interview columns use centred cosine: each vector has the mean of the other
videos' voices subtracted. S-norm and adding other interviews as references did
not help the two best models. With S-norm, TitaNet fell to 11/14.

The gap that matters is between the weakest right match and the best wrong one.
The three voices in section 3 that are very likely real MP speech are left out
here.

| Scoring | Weakest right MP | Best wrong MP for a named voice | Best other voice | Gap |
|---|---|---|---|---|
| CAM++ zh-en | 0.628 | 0.559 | 0.561 | 0.067 |
| TitaNet | 0.594 | 0.484 | 0.511 | 0.082 |
| Average of both | 0.611 | 0.495 | 0.512 | 0.099 |

**Choice: the average of CAM++ zh-en and TitaNet**, with a starting threshold of
0.60. Together they take about 0.22 s per 10 s piece, less than ResNet293
alone. Each model keeps its own voice profiles. The threshold is a starting
point, and shadow mode will move it.

The closest call shows why the bar is 300 voices. In Šimonytė's interview on
Arūnas Valinskas's channel (`0pTnauxbObw`), the unnamed host's voice scores
0.561 against V. Kernagis with CAM++. That is 0.067 below the weakest right
match. TitaNet puts it at 0.46, and the average at about 0.51. Valinskas is an
MP who had no voice profile then. So an MP without a profile can be pulled towards
another MP's profile, and profiles for every MP come before any automatic
naming.

## 3. What the comparison found in loaded interviews

Three voices that nobody named match an MP well (scores are the average of
CAM++ zh-en and TitaNet):

- **`w8zYSIgLvf4` voice F** (88 s): 0.78 against A. Sysas. It sounds like his
  voice A, split off. All three strong models agree.
- **`Q_7ELBFeFBQ` voice A** (1,459 s): 0.61 against R. Kaunas. All three strong
  models agree. That interview is loaded with no passage attributed to Kaunas,
  because he was given voice C, which has 0 s of speech.
- **`1trotgNMmRs` voice 2** (181 s): 0.54 against R. Janušonienė, below the
  threshold. It scored 0.98 against her confirmed voice in the same video.
  ERes2NetV2 does not agree.

The first two are marked "verta perklausyti" (worth another listen) on the
knowledge-base page. Nothing loaded changes until a person confirms. Confirmed
answers will count as shadow tests.

## 4. Inserts: what the transcripts show

Before cutting recurring audio, we searched the 565 existing transcripts:

- **On OpTV, recurring text is mostly clips of live episodes.** These are not
  adverts. An 8-minute video shares 584 word sequences with the 98-minute live
  episode it was cut from. Cutting "anything that recurs" would delete real
  speech.
- **No recorded advert spots were found.** There are a few seconds of hosts'
  own appeals (Patreon, Contribee, a sponsor's name). Those are in a host's
  voice and are never attributed to an MP.
- **Jingles and music don't show up in transcripts.** The audio of loaded
  interviews is deleted, so they cannot be checked after the fact.

So an insert is a short stretch that recurs across many unrelated episodes. A
clip that overlaps one longer video is a duplicate, not an insert. One-off
adverts are left to the passage-by-passage check in ADR 0001. Building insert
detection waits for an example of the advert breaks Gvidas heard.

A related risk: if a clip and its full episode are both loaded, the chatbot can
cite the same words twice. This has not been checked.

### Splitting with the stronger models (2026-12-19)

The splitter used WeSpeaker ResNet34, the weakest of the useful models in section
2, and merged people. In `z7DOBZD0Ib0` (101 minutes, a host and two guests) it
gave 4,959 s and 735 s: two voices for three people, with an MP's speech and
another guest's in one. Checked with 489 six-second windows, CAM++ zh-en and
TitaNet found the same three groups at every threshold from 0.50 to 0.65.

The splitter now uses CAM++ zh-en, which splits too finely but did not mix
people there, and then joins the pieces whose average score from both models is
0.70 or more (`join_alike` in `ingest/interviews/voices.py`). In that video the
pieces of one person score 0.95 to 0.97, and different people at most 0.47. The
result is three voices: 2,458 s, 2,146 s and 872 s. "Split again" with a number
of people joins the most alike pieces until that many are left.

Nobody has labelled the other recordings, so there the check is only that the
scores fall into two separate groups, not that each voice is one person.

## 5. What to build

The work is split into tickets in `.scratch/voice-naming/issues/` (local, not
in git). In order:

1. Done: the sitting labelling is in `ingest/interviews/sittings.py`, and the
   local store with its coverage list and encrypted backup is in
   `ingest/interviews/profiles.py`. Since 2026-12-11, 144 MPs have a profile,
   2 of them from the oath ceremony (`oaths.py`); the 4 without one never
   took the oath (section 1).
2. Done: shadow mode (`ingest/interviews/shadow.py`). After separation, each
   voice of 20 s or more is scored against every MP's profile. Only the top
   three, their scores and the pick go into `job.json`. The page shows them only
   after the reviewer has answered, and asks for another listen when the matcher
   named a different MP. For jobs already under review:
   `uv run --group asr python -m ingest.interviews match VIDEO_ID`.
3. Done: when an interview is loaded, its assigned voices become voice samples
   in the local store. When it is taken out, they go back to unreviewed. For
   now these samples centre the scores and serve as tests. They are not mixed
   into the sitting profiles: the trial showed no gain for the two chosen
   models, and mixing microphones would move the threshold. Shadow results will
   show whether that changes.
4. Done: `uv run python -m ingest.interviews tally` writes
   [reports/voices.md](reports/voices.md): tests in a row with no wrong name out
   of 300, and the right, wrong, missed and quiet voices. Only interviews
   reviewed after shadow mode began count. The 14 calibration voices and voices
   with a "worth another listen" note do not. Neither do voices under 20 s:
   the matcher never scores them, so they prove nothing. The web review never
   asks about them; they stay unnamed.
5. Done, in shadow mode: each passage of 5 s or more (at most 30 s of it) is
   scored on its own. A passage keeps its voice's name only when it ranks that
   same MP first by itself, with no extra threshold to calibrate. Shorter
   passages stay unknown. First look: in a 2019 radio interview split into one
   voice, 35 of 47 passages rank Kuodis first and 12 do not. That is likely the
   host's speech merged into his voice, which is what this check is for.
6. Done: hosts found by recurrence (`ingest/interviews/hosts.py`). Voices that
   aren't an MP's and score 0.70 or more against each other in 3 or more
   episodes of one channel are offered on the knowledge-base page under
   "Pasikartojantys balsai". A person ticks the voices that belong together and
   names them once. An MP's name makes them that MP's samples; any other name
   makes a host profile, which stops the matcher from naming an MP for that
   voice. The first candidate is an OpTV voice in 5 episodes, 57 minutes; one
   reviewer named it Rūta Janutienė. It is not confirmed yet.
7. Done, in shadow mode: elimination as support. With a confirmed host in the
   video, exactly one MP named as the guest and one other voice, that voice
   names the guest at 0.50 instead of 0.60, but only if the guest still ranks
   first among all MPs. It has its own count towards 300 in the tally. It does
   nothing until a host is confirmed.
8. Done: a review queue (2026-12-10). On that day the tally stood at 0 of 300:
   no interview had been reviewed since shadow mode began, and two jobs were
   waiting. Interviews give about 2.8 voices of 20 s or more each (34 in the
   first 12), so 300 tests means reviewing about 100 interviews. Reviewing is
   now the limit, not the matcher. `uv run --group asr python -m
   ingest.interviews prepare N` prepares the next N harvested videos waiting
   for review, one after another in one process at low priority: download,
   transcript, separation and the blind shadow score, then the job waits for a
   person. The order is the archive's (videos naming an MP of the roster as
   appearing, newest first) and never depends on who appears. The page's
   prepare button uses the same choice. 476 videos were waiting. The first run
   prepared 2 OpTV clips of 13 minutes each, transcribed on this computer, in
   4 minutes 9 seconds.
9. Still to do: inserts (waits for an example).
10. Done for MPs with long profiles (2026-12-20): `ingest/interviews/auto.py`
    names and loads an interview after separation, marked "atpažinta pagal balsą".
    The rule and its evidence are in ADR 0001. `python -m ingest.interviews auto`
    applies it to jobs already under review and prints a link to each one's longest
    named passage. `?p=bulk` in the web app runs many videos (`bulk.py`) and plays
    the named passages to check. Everyone else still waits for the 300 tests.

Commands, from `files/`:

```bash
uv run --group youtube --group asr python -m ingest.interviews.sittings run --sittings 12
```

```bash
uv run --group asr python -m ingest.interviews.profiles coverage
```

```bash
uv run --group asr python -m ingest.interviews prepare 20
```

```bash
uv run --group asr python -m ingest.interviews.profiles backup DIRECTORY
```

```bash
uv run --group bench --group asr python -m bench.voices report
```

A backup is one file encrypted with AES-256-GCM. The passphrase comes from
`VOICE_BACKUP_PASSPHRASE` in `.env`, or the command asks for it. Keep the
passphrase somewhere other than this computer, or the backup is no use when the
computer is lost.
