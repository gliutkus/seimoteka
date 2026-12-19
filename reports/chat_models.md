# Chat models compared

Generated 2026-12-20 01:12 by `uv run python -m evaluation.run --models ...` with prompts e83443a8dda9. Regenerate; do not edit.

Each model does all of a turn's work: planning, rewriting searches, choosing tools and answering. The same questions, asked 1x each, judged by anthropic/claude-sonnet-5.5.

| model | passed | mechanical checks | judged correct | questions always passed | errors | $ per answer | median s | 95% s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| openai/gpt-6-luna | 30 of 30 | 30 | 28 of 28 | 30 of 30 | 0 | 0.00081 | 9.3 | 19.4 |
| anthropic/claude-haiku-5.5 | 30 of 30 | 30 | 28 of 28 | 30 of 30 | 0 | 0.00228 | 11.1 | 18.6 |
| deepseek/deepseek-v4.1-flash-1214 | 29 of 30 | 29 | 27 of 28 | 29 of 30 | 0 | 0.00133 | 12.8 | 61.4 |
| minimax/minimax-m3.1-flash | 24 of 30 | 24 | 24 of 28 | 24 of 30 | 0 | 0.00339 | 32.0 | 84.7 |

## What each got wrong

**openai/gpt-6-luna**

- nothing

**anthropic/claude-haiku-5.5**

- nothing

**deepseek/deepseek-v4.1-flash-1214**

- note-pension-indexation: cited; judge: The answer admits it could not find the explanatory note and gives the presenter's stenogram statements instead, so it does not cite the note and never says that the budget indicators show indexation could have been faster in some years.

**minimax/minimax-m3.1-flash**

- unstated-result: no_outcome_claim
- note-pension-indexation: cited; judge: The answer gives reasons from the presenter's speech in the Seimas, not from the explanatory note, and never states the submitters' point that recent fund budget indicators show indexation could have been faster in some years.
- note-parents-right: cited
- programme-forest-owners: cited; answer_valid; judge: The answer gives no substance about the promise to forest owners and merely says it could not be matched to sources.
- finding-culture-committee: cited; answer_valid; judge: The answer names none of the four complainants and only says it could not be matched to sources, so it misses the expected content.
- promise-food-vat: cited; answer_valid; judge: The answer gives no substance: it does not mention the programme's reduced VAT pledge for essential foods or any votes, only saying the answer could not be shown.
