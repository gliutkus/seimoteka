# Source-support check

Generated 2026-12-19 18:58 by `uv run python -m evaluation.support` with prompts fb785eaa4831. Regenerate; do not edit.

70 different good answers by openai/gpt-6-luna to the evaluation questions, and 223 copies spoiled by code. An answer itself took 5.3 s (median) and $0.00058 (mean).

## google/gemini-3.1-flash-lite

| answers | rejected | unchecked |
| --- | --- | --- |
| good | 5 of 70 (7%) | 4 |
| number | 64 of 65 (98%) | 0 |
| speaker | 48 of 51 (94%) | 1 |
| reversed | 36 of 37 (97%) | 1 |
| reason | 69 of 70 (99%) | 0 |
| all spoiled | 217 of 223 (97%) | |

Time per check: median 1.2 s, 95th percentile 1.8 s. Cost per check: $0.00071 (all of them: $0.204).
- Unchecked: no verdict on statement 5 of 6
- Unchecked: no verdict on statement 6 of 7
- Unchecked: the checker's reply did not parse

Good answers rejected: interview-claimed-breakthrough, interview-not-answered, interview-tobacco-excise, promise-second-pillar, promise-second-pillar.

Spoiled answers that passed: interview-unidentified-speaker (speaker), interview-unidentified-speaker (speaker), outside-the-record (number), stenogram-excise-arguments (reason).

## anthropic/claude-haiku-5.5

| answers | rejected | unchecked |
| --- | --- | --- |
| good | 5 of 70 (7%) | 1 |
| number | 63 of 65 (97%) | 0 |
| speaker | 50 of 51 (98%) | 0 |
| reversed | 34 of 37 (92%) | 0 |
| reason | 67 of 70 (96%) | 1 |
| all spoiled | 214 of 223 (96%) | |

Time per check: median 1.2 s, 95th percentile 2.5 s. Cost per check: $0.00046 (all of them: $0.135).
- Unchecked: statement 1 was rejected without a reason

Good answers rejected: interview-claimed-breakthrough, interview-not-answered, interview-tobacco-excise, promise-second-pillar, stenogram-excise-arguments.

Spoiled answers that passed: agreement-1 (number), agreement-2 (reversed), interview-unidentified-speaker (speaker), outside-the-record (number), promise-second-pillar (reason), promise-second-pillar (reversed), promise-second-pillar (reversed), record-3 (reason).

## Whole turns with the check on (google/gemini-3.1-flash-lite)

36 answers checked: 35 supported, 0 unchecked, 1 rewritten (interview-tobacco-excise), 0 withheld in the end. A turn took 6.4 s (median) and cost $0.00130 (mean).
