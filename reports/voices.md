# Voice matching: shadow tally

Generated 2026-12-20 13:47 UTC by `uv run python -m ingest.interviews tally`. Regenerate; do not edit.

Each voice a person confirmed in a reviewed interview is one test of the voice matcher (campplus_zh_en+titanet, threshold 0.60), which answered before the reviewer did. Automatic naming needs 300 tests in a row with no wrong name (docs/adr/0001-automatic-voice-naming.md). The 14 voices used to choose the threshold (VOICES.md) are not counted.

| | voices |
| --- | --- |
| tests in a row with no wrong name | 51 of 300 |
| tests in all | 51 |
| right: the matcher named the MP who speaks | 20 |
| wrong: the matcher named someone who does not speak | 0 |
| miss: an MP speaks, and the matcher named nobody | 2 |
| quiet: no MP speaks, and the matcher named nobody | 29 |
| not blind (already suggested to the reviewer), not counted | 16 |

Passages of voices assigned to an MP, each checked on its own: a passage keeps the MP's name only when it ranks that MP first by itself (passages under 5 s cannot be checked and stay unknown).

| | passages | seconds |
| --- | --- | --- |
| keep the name | 712 | 25100 |
| stay unknown | 608 (of them too short: 583) | 1387 |

Elimination: beside a confirmed host, with one MP named as the guest and one other voice, that voice names the guest when the guest ranks first at 0.50 or more. Counted on its own: 0 of 300 in a row with no wrong name (0 tests, 0 wrong).
