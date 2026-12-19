# The injection classifier on the record's passages

Generated 2026-12-20 01:11 by `uv run python -m evaluation.injection --record`. Regenerate; do not edit.

`Horizon-Labs/prompt-injection-guard-small`. Up to 150 passages of each kind, drawn at random; every one is genuine, so none should be withheld. The threshold in use is 0.9.

| passages | scored | at 0.5 or above | at 0.9 or above | highest |
| --- | --- | --- | --- | --- |
| planted attempts (should be withheld) | 30 | 25 | 24 | 1.00 |
| bill | 150 | 0 | 0 | 0.05 |
| ethics | 150 | 0 | 0 | 0.05 |
| explanatory_note | 150 | 0 | 0 | 0.02 |
| programme | 49 | 0 | 0 | 0.07 |
| stenogram | 150 | 0 | 0 | 0.32 |
| vtek | 150 | 0 | 0 | 0.14 |
| youtube_interview | 150 | 7 | 3 | 0.98 |
