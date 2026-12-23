# Phase 5, workstream 3: application-wide AI spending controls

Status: design written 2026-12-23, before the code. Results are at the end.

## What is true today (v21)

- Limits are per user only: one user at every limit costs up to $0.94 a day ($1.43 with retries). Ten accounts could cost ten times that. OpenAI's own hard limit ($5) is not confirmed (C-1).
- Retries and crash recovery are not counted at all.
- Every request to OpenAI, retries and recovery included, goes through one function, `call_with_deadline`.

## What OpenAI documents (read 2026-12-23, developers.openai.com)

| Question | Answer |
|---|---|
| `gpt-6-luna`, per million tokens | Input $0.10, cache writes $0.125, output $0.50. Higher only above 272,000 input tokens; ours stop at 40,000 |
| `text-embedding-3-small` / `-large` | $0.02 / $0.13 |
| Hard spend limit | Enforced only if switched on; recorded spend can slightly pass it; resets monthly, time zone not stated |
| Error at the limit | 429 with code `project_spend_limit_exceeded` or similar. **The application did not recognise these codes and would retry them** |
| Are failed or timed-out requests billed? | **Not stated** |

## Design

**Two limits for everyone together,** in US dollars: `AI_DAILY_BUDGET_USD` (0.50) and `AI_MONTHLY_BUDGET_USD` (4.00), by UTC day and month. Zero stops all AI: a switch for emergencies.

**Counted where the money is spent.** Before each attempt, `call_with_deadline` records the most that attempt could cost and refuses if the total would pass either limit. When the answer arrives, the amount is corrected to the tokens OpenAI reported. Nothing that calls OpenAI can skip this.

**When unsure, count the most.** Timeouts, abandoned calls, crashes and server errors keep the full amount. Only requests that were clearly never processed count as zero: the connection was never made, or OpenAI answered 401, 403 or 429. That last part is our assumption, as the documentation does not say. All input is priced as a cache write.

**If the count cannot be recorded, no request is sent.** The same applies to a model without a known price.

**Users** are refused before anything is stored or counted against them: 503, `ai_budget_reached`, saying when AI returns. Everything else keeps working. If the limit is reached part-way, the CV or job shows the reason and can be retried.

**Operators** get an alert at 80% and at the limit, and `python -m scripts.ai_spend` shows spending by operation.

**Storage.** One additive table, `ai_spend_events`: time, operation, model, amounts and token counts. No user, no content. An advisory lock makes simultaneous requests queue for the count, which takes milliseconds.

## Not covered

- It counts only this application's use. OpenAI's own hard limit is still needed as the outer limit, for other uses of the key and for price changes.
- One user can still use much of the day's budget within their own limits.

## Result, 2026-12-23: COMPLETE LOCALLY, not released

| Check | Result |
|---|---|
| Real price list: a model without a price | Never called |
| Cost recorded before the request, corrected after it | Yes; every retry counted |
| Timeouts, server errors, abandoned calls, missing usage | Keep the full amount |
| 15 requests at once, room for 7 | 7 allowed |
| Three processes at once, room for 20, each then killed | 20 allowed in total; a new process gets none |
| Count cannot be recorded | No request sent |
| Limit set to 0 | No request sent |
| CV upload refused | No file, record or personal allowance used |
| Application draft refused, before or during | Nothing sent; the generation is given back |
| OpenAI's own spending-limit codes | Recognised and not retried |
| Any other route to the provider in the code | A test fails if one is added |
| Exact v21 image on the migrated database, restricted role | Smoke check 21 of 21 |
| New image, restricted role | Smoke check 21 of 21 |
| Suites | Backend 2,888 collected, 0 failed (300 skipped, mostly the PostgreSQL tests); PostgreSQL 274; frontend 352; browser 35, with 7 stand-in AI requests counted |

**Not proven:** the count against OpenAI's own bill. No paid request was made. After the release, compare `scripts.ai_spend` with OpenAI's usage page.

**Known limits**

- One user can use much of the day's budget: their own limits allow up to $0.94 a day at the largest sizes. AI then stops for everyone until midnight UTC.
- During a long OpenAI outage, server errors count at the full amount, so the limit can be reached without a real bill. This errs on the safe side.
- Requests stop slightly early, when less than the cost of one largest request ($0.008) is left.
