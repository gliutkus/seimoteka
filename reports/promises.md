# Promise tracker: pairs of programme passages and bills

Made on 2026-12-19 with `rag/promises.py`: 15 lists, 215 passages, 336 sentences,
compared with 2,644 bill texts dated to 2026-09-10. Votes run to 2026-12-17.

## Method

Each sentence of a passage is compared with every article of every bill, using the
embeddings already stored. A pair is kept when all of these hold, with the same
numbers for every list:

| Measure | Threshold |
|---|---|
| Similarity, in standard deviations above the sentence's own average | 4.8 |
| Share of the sentence's words (weighted by rarity) in the article | 0.20 |
| Share of them in the bill's title | 0.20, or 0.14 with two or more words |

Articles that only set a start date or repeat a formula are skipped. Votes and
agenda stages are joined when the page is opened, over every version of the bill.

## Precision

The pairs were read and graded by the coding agent that wrote the search, **not by
a person**. The grades are not stored, and the page labels every one of these pairs
as unchecked. "Same matter" means the bill deals with the specific thing the
promise names, whether it helps or works against it. "Field" means the same law or
area but another matter.

| Version | Pairs read | Same matter |
|---|--:|--:|
| Loose thresholds (3.5 and 0.10), random sample over all 15 lists | 59 | about 16 (27%) |
| 4.5 and 0.20, no title rule, every pair | 92 | about 50 (54%) |
| Title and formula rules added, at 4.5 | 63 | 44 (70%) |
| **Shipped, at 4.8, every pair** | **46** | **34 (74%)** |

Of the 12 others, 8 are in the same field and 4 are unrelated. All 4 are in list 1,
passage 13. The thresholds were chosen on these same pairs, so precision on future
bills may be lower.

## Coverage

The tracker shows few matches rather than weak ones: 25 of 215 passages have a bill.

| List | Passages | With bills | Pairs | Checked | MPs nominated |
|---|--:|--:|--:|--:|--:|
| 1. Tautos ir teisingumo sąjunga | 16 | 4 | 8 | 0 | 0 |
| 2. Nacionalinis susivienijimas | 21 | 1 | 1 | 0 | 1 |
| 3. Lietuvos socialdemokratų partija | 11 | 2 | 5 | 1 | 54 |
| 4. Lietuvos žaliųjų partija | 13 | 0 | 0 | 0 | 0 |
| 5. Lietuvos liaudies partija | 14 | 1 | 1 | 0 | 0 |
| 6. Lietuvos regionų partija | 13 | 0 | 0 | 0 | 0 |
| 8. Lietuvos valstiečių ir žaliųjų sąjunga | 10 | 0 | 0 | 0 | 9 |
| 9. Taikos koalicija | 19 | 1 | 3 | 0 | 0 |
| 10. Partija „Laisvė ir teisingumas“ | 14 | 1 | 1 | 0 | 1 |
| 11. Demokratų sąjunga „Vardan Lietuvos“ | 18 | 3 | 3 | 1 | 14 |
| 12. Politinė partija „Nemuno Aušra“ | 6 | 0 | 0 | 0 | 20 |
| 13. Tėvynės sąjunga-Lietuvos krikščionys demokratai | 11 | 1 | 2 | 0 | 31 |
| 14. Liberalų sąjūdis | 10 | 1 | 4 | 0 | 12 |
| 16. Laisvės partija | 12 | 2 | 3 | 0 | 0 |
| 17. Lietuvos lenkų rinkimų akcija-Krikščioniškų šeimų sąjunga | 27 | 8 | 17 | 0 | 4 |
| Total | 215 | 25 | 48 | 2 | 146 |

The difference between lists comes mostly from how programmes are written. Short,
concrete points, as in list 17, find bills; long general paragraphs rarely do. The
number of pairs says nothing about how much a party did.

## Limits

- The search misses bills. XVP-374 on pension savings is paired with lists 3 and 11
  only because the two checks in `db/promise_reviews.json` say so. It also misses
  XVP-450 (school closures) for list 8 and XVP-539 (forests).
- A bill registered after 2026-09-10 cannot be found until its text is loaded.
- Government, ministry and municipal actions are not in the data.
- A pair does not say whether the bill helps the promise or works against it.

## Vote counts

All 179 votes the pages show, over the 15 lists, were compared with a separate count
made row by row from the live record: which votes belong to each bill, and how many
nominated MPs voted each way. No differences.

## Every pair found by search

Passage numbers are those on the page.

| List | Passage | Bill | Article | Similarity | Agent's reading |
|---|--:|---|---|--:|---|
| 1 | 6 | XVP-354 | 2 straipsnis | 5.6 | same matter |
| 1 | 7 | XVP-1045(2) | 5 straipsnis | 4.9 | field |
| 1 | 7 | XVP-869(2) | 5 straipsnis | 5.1 | same matter |
| 1 | 10 | XVP-516 | 15 straipsnis | 4.8 | field |
| 1 | 13 | XVP-192 | 1 straipsnis | 5.0 | unrelated |
| 1 | 13 | XVP-582 | 1 straipsnis | 5.3 | unrelated |
| 1 | 13 | XVP-584 | 2 straipsnis | 5.0 | unrelated |
| 1 | 13 | XVP-740 | 1 straipsnis | 5.5 | unrelated |
| 2 | 15 | XVP-368 | 1 straipsnis | 6.0 | same matter |
| 3 | 2 | XVP-1554 | 4 straipsnis | 5.3 | same matter |
| 3 | 2 | XVP-1555 | 4 straipsnis | 4.9 | same matter |
| 3 | 2 | XVP-368 | 3 straipsnis | 5.5 | same matter |
| 3 | 5 | XIVP-2544(2) | 2 straipsnis | 5.2 | same matter |
| 5 | 4 | XVP-1285 | 19 straipsnis | 5.3 | same matter |
| 9 | 17 | XVP-105 | 1 straipsnis | 5.6 | same matter |
| 9 | 17 | XVP-1102(2) | Preambulė | 5.0 | same matter |
| 9 | 17 | XVP-1670(2) | 1 straipsnis | 4.9 | same matter |
| 10 | 12 | XVP-204 | 2 straipsnis | 4.8 | same matter |
| 11 | 2 | XIVP-977(4) | 2 straipsnis | 6.7 | same matter |
| 11 | 14 | XVP-1272 | 1 straipsnis | 5.2 | field |
| 13 | 3 | XVP-100 | Tekstas | 4.9 | same matter |
| 13 | 3 | XVP-1592 | 2 straipsnis | 5.1 | same matter |
| 14 | 9 | XVP-23(2) | 4 straipsnis | 5.6 | same matter |
| 14 | 9 | XVP-509 | 5 straipsnis | 4.9 | same matter |
| 14 | 9 | XVP-510 | 4 straipsnis | 5.6 | same matter |
| 14 | 9 | XVP-511(2) | 3 straipsnis | 5.3 | same matter |
| 16 | 3 | XIVP-4234 | 3 straipsnis | 5.3 | same matter |
| 16 | 3 | XVP-354 | 1 straipsnis | 5.6 | same matter |
| 16 | 6 | XVP-491 | 2 straipsnis | 5.0 | same matter |
| 17 | 5 | XIVP-3989(3) | 7 straipsnis | 5.6 | same matter |
| 17 | 7 | XVP-168 | 1 straipsnis | 6.1 | same matter |
| 17 | 9 | XVP-1551(2) | 1 straipsnis | 5.3 | same matter |
| 17 | 9 | XVP-594(2) | 1 straipsnis | 4.8 | field |
| 17 | 11 | XVP-188 | 1 straipsnis | 5.6 | same matter |
| 17 | 11 | XVP-812 | 2 straipsnis | 5.7 | same matter |
| 17 | 11 | XVP-970 | 6 straipsnis | 7.7 | same matter |
| 17 | 12 | XVP-368 | 1 straipsnis | 4.9 | same matter |
| 17 | 12 | XVP-970 | 5 straipsnis | 6.1 | same matter |
| 17 | 18 | XVP-354(2) | 2 straipsnis | 7.1 | same matter |
| 17 | 21 | XIVP-1912 | 1 straipsnis | 5.0 | field |
| 17 | 21 | XVP-711(2) | 1 straipsnis | 4.8 | field |
| 17 | 21 | XVP-869 | 4 straipsnis | 6.3 | same matter |
| 17 | 22 | XVP-1380(2) | 5 straipsnis | 5.3 | field |
| 17 | 22 | XVP-250 | 1 straipsnis | 4.9 | same matter |
| 17 | 22 | XVP-252 | 1 straipsnis | 5.6 | same matter |
| 17 | 22 | XVP-506 | 5 straipsnis | 5.0 | field |
