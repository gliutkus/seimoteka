# Retrieval check

Generated 2026-12-20 01:11 by `uv run python -m evaluation.retrieval` with prompts e83443a8dda9. Regenerate; do not edit.

Questions: 13 written by hand, 13 the same, paraphrased, 60 from random passages. Top 10 hits. Each question was written from one passage, and a search succeeds when that passage comes back. In the `+ rewrites` modes the chat model also rewrites each question into the record's words, and the rankings of every phrasing are fused.

| questions | mode | hit@1 | hit@5 | hit@10 | MRR |
| --- | --- | --- | --- | --- | --- |
| written by hand | bm25 | 0.54 | 0.69 | 0.92 | 0.62 |
| written by hand | dense | 0.69 | 0.85 | 0.85 | 0.73 |
| written by hand | hybrid | 0.62 | 0.77 | 0.92 | 0.69 |
| written by hand | bm25 + rewrites | 0.46 | 0.77 | 0.85 | 0.57 |
| written by hand | hybrid + rewrites | 0.54 | 0.77 | 0.85 | 0.64 |
| the same, paraphrased | bm25 | 0.54 | 0.69 | 0.77 | 0.61 |
| the same, paraphrased | dense | 0.77 | 0.85 | 0.92 | 0.82 |
| the same, paraphrased | hybrid | 0.62 | 0.77 | 0.85 | 0.68 |
| the same, paraphrased | bm25 + rewrites | 0.54 | 0.77 | 0.92 | 0.62 |
| the same, paraphrased | hybrid + rewrites | 0.54 | 0.77 | 0.92 | 0.68 |
| from random passages | bm25 | 0.60 | 0.87 | 0.90 | 0.70 |
| from random passages | dense | 0.62 | 0.92 | 0.93 | 0.73 |
| from random passages | hybrid | 0.57 | 0.90 | 0.93 | 0.72 |
| from random passages | bm25 + rewrites | 0.43 | 0.87 | 0.93 | 0.62 |
| from random passages | hybrid + rewrites | 0.50 | 0.92 | 0.95 | 0.68 |

## Questions written by hand

| question | bm25 | dense | hybrid | bm25 + rewrites | hybrid + rewrites |
| --- | --- | --- | --- | --- | --- |
| speech-ship-flag | 1 | 1 | 1 | 1 | 1 |
| speech-land-rent | 1 | 1 | 1 | 1 | 1 |
| speech-housing-associations | 1 | 1 | 1 | 1 | 1 |
| speech-disabled-cards | 8 | 5 | 7 | 5 | 4 |
| note-pension-indexation | - | - | - | - | - |
| note-parents-right | 8 | 4 | 7 | 7 | 9 |
| note-song-festival-cost | 1 | 1 | 1 | 1 | 1 |
| programme-poles-seniors | 5 | 1 | 2 | 5 | 2 |
| programme-forest-owners | 1 | 1 | 1 | 1 | 1 |
| finding-culture-committee | 2 | 1 | 1 | 3 | 2 |
| bill-committee-sizes | 1 | 1 | 1 | 1 | 1 |
| interview-eso-repairs | 6 | - | 5 | - | - |
| interview-global-lithuania | 1 | 1 | 1 | 2 | 1 |

## Questions the same, paraphrased

| question | bm25 | dense | hybrid | bm25 + rewrites | hybrid + rewrites |
| --- | --- | --- | --- | --- | --- |
| speech-ship-flag | 1 | 1 | 1 | 1 | 1 |
| speech-land-rent | 1 | 1 | 1 | 1 | 1 |
| speech-housing-associations | 1 | 1 | 1 | 1 | 1 |
| speech-disabled-cards | 2 | 1 | 1 | 5 | 1 |
| note-pension-indexation | - | 6 | - | 5 | 7 |
| note-parents-right | 1 | 1 | 1 | 1 | 1 |
| note-song-festival-cost | 1 | 1 | 1 | 1 | 2 |
| programme-poles-seniors | - | 2 | 4 | 6 | 1 |
| programme-forest-owners | 1 | 1 | 1 | 1 | 2 |
| finding-culture-committee | 1 | 1 | 1 | 1 | 1 |
| bill-committee-sizes | 3 | 1 | 2 | 3 | 2 |
| interview-eso-repairs | 8 | - | 9 | 10 | - |
| interview-global-lithuania | - | 1 | - | - | 6 |

## Questions from random passages

| question | bm25 | dense | hybrid | bm25 + rewrites | hybrid + rewrites |
| --- | --- | --- | --- | --- | --- |
| stenogram-1 | 1 | 1 | 1 | 3 | 2 |
| stenogram-2 | 1 | 1 | 1 | 2 | 1 |
| stenogram-3 | 1 | 1 | 1 | 1 | 1 |
| stenogram-4 | 1 | 1 | 1 | 1 | 1 |
| stenogram-5 | 2 | 1 | 1 | 7 | 2 |
| stenogram-6 | 1 | 2 | 1 | 1 | 1 |
| stenogram-7 | 1 | 1 | 1 | 4 | 2 |
| stenogram-8 | 2 | 1 | 2 | 4 | 2 |
| stenogram-9 | 1 | 5 | 3 | 2 | 3 |
| stenogram-10 | 1 | 1 | 1 | 1 | 1 |
| stenogram-11 | 2 | 1 | 1 | 3 | 1 |
| stenogram-12 | 1 | 1 | 1 | 1 | 1 |
| stenogram-13 | 1 | 1 | 1 | 1 | 1 |
| stenogram-14 | 2 | 2 | 2 | 2 | 1 |
| stenogram-15 | 1 | 1 | 1 | 1 | 1 |
| stenogram-16 | 10 | 1 | 4 | 9 | 4 |
| stenogram-17 | 4 | 2 | 2 | 3 | 5 |
| stenogram-18 | 2 | 3 | 2 | 2 | 2 |
| stenogram-19 | 5 | 1 | 2 | 3 | 2 |
| stenogram-20 | 1 | 1 | 1 | 1 | 1 |
| explanatory_note-1 | 1 | 1 | 1 | 1 | 1 |
| explanatory_note-2 | 1 | 2 | 1 | 4 | 5 |
| explanatory_note-3 | 1 | 3 | 2 | 2 | 2 |
| explanatory_note-4 | 1 | 1 | 1 | 1 | 1 |
| explanatory_note-5 | 1 | 1 | 1 | 1 | 1 |
| explanatory_note-6 | 1 | 3 | 2 | 1 | 1 |
| explanatory_note-7 | 1 | 1 | 1 | 1 | 1 |
| explanatory_note-8 | - | 4 | 6 | - | 7 |
| explanatory_note-9 | 2 | 1 | 2 | 2 | 2 |
| explanatory_note-10 | 1 | 1 | 1 | 2 | 1 |
| explanatory_note-11 | 7 | - | - | 2 | 5 |
| explanatory_note-12 | 1 | 1 | 1 | 1 | 1 |
| explanatory_note-13 | 4 | 1 | 2 | 2 | 2 |
| explanatory_note-14 | 3 | - | 4 | 4 | 9 |
| explanatory_note-15 | - | 5 | - | 3 | 3 |
| bill-1 | - | 10 | - | - | - |
| bill-2 | 1 | 1 | 1 | 1 | 1 |
| bill-3 | 5 | 1 | 2 | 7 | 2 |
| bill-4 | 1 | 2 | 1 | 1 | 4 |
| bill-5 | - | - | - | - | - |
| bill-6 | 4 | 1 | 2 | 1 | 1 |
| bill-7 | 1 | 5 | 1 | 1 | 1 |
| bill-8 | - | 1 | 10 | - | - |
| bill-9 | 4 | 1 | 1 | 4 | 2 |
| bill-10 | 1 | - | 2 | 1 | 1 |
| bill-11 | 1 | 1 | 1 | 1 | 1 |
| bill-12 | - | 1 | 3 | 7 | 2 |
| bill-13 | 1 | 1 | 1 | 1 | 1 |
| bill-14 | 1 | 3 | 1 | 2 | 2 |
| bill-15 | 2 | 2 | 2 | 2 | 2 |
| programme-1 | 5 | 1 | 2 | 3 | 2 |
| programme-2 | 1 | 2 | 1 | 2 | 2 |
| programme-3 | 1 | 1 | 1 | 1 | 1 |
| programme-4 | 1 | 1 | 1 | 1 | 1 |
| programme-5 | 1 | 1 | 1 | 1 | 1 |
| youtube_interview-1 | 1 | 4 | 2 | 1 | 1 |
| youtube_interview-2 | 1 | 1 | 1 | 3 | 2 |
| youtube_interview-3 | 1 | 2 | 1 | 2 | 1 |
| youtube_interview-4 | 1 | 1 | 1 | 1 | 1 |
| youtube_interview-5 | 4 | 3 | 2 | 3 | 2 |
