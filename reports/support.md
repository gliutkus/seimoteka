# Source-support check

Generated 2026-12-20 01:24 by `uv run python -m evaluation.support` with prompts decbcafec131. Regenerate; do not edit.

50 different good answers by openai/gpt-6-luna to the evaluation questions, and 142 copies spoiled by code. An answer itself took 5.7 s (median) and $0.00079 (mean).

## google/gemini-3.1-flash-lite

| answers | rejected | unchecked |
| --- | --- | --- |
| good | 3 of 50 (6%) | 2 |
| number | 39 of 41 (95%) | 0 |
| speaker | 30 of 30 (100%) | 0 |
| reversed | 21 of 21 (100%) | 0 |
| reason | 49 of 50 (98%) | 0 |
| all spoiled | 139 of 142 (98%) | |

Time per check: median 1.4 s, 95th percentile 2.0 s. Cost per check: $0.00099 (all of them: $0.188).
- Unchecked: the checker's reply did not parse

Good answers rejected: mixed-family-law, vote-tally, vote-tally.

Spoiled answers that passed: interview-global-lithuania (reason), note-pension-indexation (number), note-pension-indexation (number).

## Whole turns with the check on (google/gemini-3.1-flash-lite)

26 answers checked: 24 supported, 0 unchecked, 2 rewritten (vote-tally, mixed-family-law), 0 withheld in the end. A turn took 6.7 s (median) and cost $0.00193 (mean).
