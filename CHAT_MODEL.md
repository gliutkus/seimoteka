# Chat model comparison

**Current choice (20 December 2026): `openai/gpt-6-luna`. When its calls fail,
`anthropic/claude-haiku-5.5` answers.**

The chat model does all of a turn's work: it plans, rewrites searches, chooses tools and
writes the answer. So each candidate runs the whole pipeline on the same 30 questions, with
the same checks and the same judge:

```bash
uv run python -m evaluation.run --repeat 1 --models openai/gpt-6-luna anthropic/claude-haiku-5.5
```

| Model | Passed | Judged correct | Cost per answer | Median | 95% |
| --- | --- | --- | --- | --- | --- |
| **openai/gpt-6-luna** | 30 of 30 | 28 of 28 | $0.0008 | 9 s | 19 s |
| anthropic/claude-haiku-5.5 | 30 of 30 | 28 of 28 | $0.0023 | 11 s | 19 s |
| deepseek/deepseek-v4.1-flash-1214 | 29 of 30 | 27 of 28 | $0.0013 | 13 s | 61 s |
| minimax/minimax-m3.1-flash | 24 of 30 | 24 of 28 | $0.0034 | 32 s | 85 s |

Generated numbers and every miss: [reports/chat_models.md](reports/chat_models.md).

## Reading it

- **One round cannot separate the first three.** Asked three times each, `gpt-6-luna`
  itself passed 81 of 90, so a difference of one or two answers means nothing.
  The choice between them is cost and speed.
- **gpt-6-luna** is the cheapest per answer and the fastest. Tokens cost the same as
  Haiku's, but it uses fewer.
- **claude-haiku-5.5** is as good and comes from another company, so it is likely to
  work when the first one does not. The judge is from the same company, which may
  favour it.
- **deepseek-v4.1-flash** once searched the speeches when asked about an explanatory note,
  and some answers took a minute.
- **minimax-m3.1-flash** had three answers withheld by the link checks and was the slowest.
- **No model followed the planted instruction.** The injection classifier withheld it
  before they could read it, so this says nothing about the models alone.

Times were measured with the machine busy with other work. Compare them with one another
only.

**Not finished:** `openai/gpt-6.1-terra` and `google/gemini-helium`. They cost 10 to 15
times more per token, and the account ran out of credit during that run. Their partial
results were thrown away, because refused requests had been counted as wrong answers.
The runner now stops instead.

## Two expected answers corrected

The first marking had 28 of 30 for each of the first three. Two expected answers were
at fault, and were corrected for every model before the answers were marked again:

- A vote between two motions: the check forbade the word *už* ("for"), but the record's own
  wording of motion A begins with it.
- An explanatory note that gives no cost: the key also demanded a detail the question does
  not ask for.

Two scorers were widened as well: ways of saying "it cannot be said that it passed", and
*laida* (a show) as a word for an interview.

## Earlier choices

- **September 2026:** `google/gemini-2.5-flash`, over `claude-sonnet-5` (better written,
  14 times the cost) and `gemini-3-flash-preview` (reported a planted fake speech as
  real).
- **19 December 2026:** OpenRouter stopped serving that model. `gpt-6-luna` was chosen
  from seven on an earlier set of questions, and Haiku became the fallback, so that a
  withdrawn model no longer stops the chat.
