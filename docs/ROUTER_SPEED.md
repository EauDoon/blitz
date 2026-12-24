# Speed, cost and quality of an ordinary request

Measured 24 Dec 2026, before and after the change "Shorter path for ordinary requests" in the [changelog](../Blitz/CHANGELOG.md).

## Result

Average over ten synthetic requests, each task with equal weight:

| Measure | Before (39 runs) | After (16 runs) | Change |
|---|---|---|---|
| Time | 47.4 s | 41.9 s | (12)%, 95% interval (14) to (9) |
| Actions (tool calls) | 7.8 | 6.3 | (18)%, 95% interval (23) to (14) |
| Tokens that the request adds | 36,399 | 21,500 | (41)%, 95% interval (43) to (39) |
| Blind score, 0 to 100 | 78.8 | 87.0 | the new text won 11 of 16 pairs, tied 2, lost 3 |

The token row leaves out the fixed 69,444 tokens that an idle assistant used in the same harness. With them, the total fell from 105,843 to 90,944.

Figures in brackets are decreases. The intervals come from resampling the runs of each task. They describe these ten tasks, not all requests.

## By request

| Request | Time | Added tokens | Blind score | Pairs won, tied, lost |
|---|---|---|---|---|
| Email that answers a supplier | (31)% | (63)% | 80 to 85 | 1, 0, 0 |
| One-page credit memo | (17)% | (52)% | 80 to 87 | 1, 0, 0 |
| Supply agreement: can I sign it | (11)% | (38)% | 83 to 88 | 1, 0, 0 |
| Pilot status and next steps | (19)% | (48)% | 85.7 to 84.3 | 1, 0, 2 |
| Rank four suppliers | (11)% | (34)% | 81 to 84 | 1, 0, 0 |
| Grant request | 3% | (27)% | 43 to 90 | 3, 0, 0 |
| Storage licence: can I sign it | (3)% | (43)% | 83 to 89 | 1, 0, 0 |
| Reply to a customer complaint | (37)% | (54)% | 79 to 89 | 1, 0, 0 |
| Pilot gate check | 10% | 3% | 87 to 88 | 0, 1, 0 |
| Commitments from call notes | 13% | (21)% | 86 to 85.7 | 1, 1, 1 |

The grant request has the largest gap because the supplier quote in it prints a wrong total. The new text asks for the sum of each quote, and all three runs found the error. No run of the earlier text did.

Earlier drafts of the new text were compared in the same way. Over all 72 blind verdicts since the draft was fixed, the new text won 49, tied 6 and lost 17.

## What was wasted

- Every request opened the operating contract, and the router spent half its length on stage work that the request did not use.
- A request for an email or a memo opened four or five style methods for one page of text.
- A contract review opened the full amend-and-redline method for a job that changes no file.
- Assistants drafted a file in their notes and then wrote it again.

## Method

One synthetic project of a small repair shop, with a cash plan, a quote, a draft agreement, call notes and a decision log. The answer key for each request was written before its runs. The runs used Claude Sonnet 5.6 at medium effort, with a fresh copy of the project and kit. Both versions got the same request. A separate model, Claude Opus 5.6 at high effort, judged each pair. It saw the request, the sources and the key, and two results in random order with every mention of the kit removed. No run of either version changed a project record that it was not asked to change.

## Limits

- The requests are synthetic and the samples are small: seven requests have one run of the final text and three have three runs. No real user took part.
- One model and one effort level did the work. Another host or model can give other figures.
- The status question is the weak spot. It is faster and cheaper, but the blind score is 1 to 3 points lower.
- The gate check and the commitments list became slower, by 3 to 5 seconds.
- Only the route through the router was measured. A project without the router still starts at `START.md` or `ENTRYPOINT.md`. Stage work, decks, spreadsheets and web pages were not run.
