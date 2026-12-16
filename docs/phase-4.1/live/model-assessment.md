# Model assessment: replacing gpt-4.1-mini (offline, 2026-12-16)

No live call was made, no key was used and no file other than this document, the L-3 card and the L-3 runner was changed.

## Findings from OpenAI's documentation (read 2026-12-16)

| Fact | Source |
|---|---|
| `gpt-4.1-mini` is **Deprecated**. Shutdown **14 Jan 2027**; notice given 14 Oct 2026; recommended replacement **`gpt-6-luna`** | `developers.openai.com/api/docs/models/gpt-4.1-mini`, `/api/docs/deprecations` |
| `gpt-6-luna`: "most efficient model for focused, high-volume tasks"; supports structured outputs; 1,050,000-token context, 128,000 max output | `/api/docs/models/gpt-6-luna` |
| `gpt-6-luna` supports reasoning: `reasoning.effort` none, low, **medium (default)**, high, xhigh, max | same |
| Reasoning tokens **count against `max_output_tokens`** and are billed as output. Reaching the cap gives `status: incomplete`, reason `max_output_tokens` | `/api/docs/guides/reasoning` |
| Price per 1M tokens: `gpt-6-luna` $0.10 input, $0.50 output · `gpt-4.1-mini` $0.40 input, $1.60 output | `/api/docs/pricing` |

**Correction:** on 2026-12-16 I told you `gpt-4.1-mini` was *not* deprecated, because the pricing page doesn't mark it. That was wrong: the model page and the deprecations schedule do. L-1 and L-2 ran on `gpt-4.1-mini`, a deprecated model that still works until its shutdown date.

## Code compatibility (checked offline)

| Item | Result |
|---|---|
| Model name passes the settings validation (`[A-Za-z0-9._:-]{1,100}`) | yes |
| The installed SDK recognises `gpt-6-luna` and accepts `reasoning` in `responses.parse` | yes |
| We send `store=False`, `max_output_tokens` and `metadata`. We never send `temperature`/`top_p`, so a reasoning model can't reject them | yes |
| Reasoning tokens are already logged (`usage_reasoning`) | yes |
| Truncation at the cap is already handled. Extraction is marked failed and nothing is saved; generation is not saved and gives the allowance back once | yes (approved Phase 4.1) |
| Request through the real job-description path with `gpt-6-luna` (L-3 dry run, fake provider) | passes: both postings processed, 1 call each, model `gpt-6-luna`, cap 16,000, `store=False` |
| Documentation doesn't state `store`/`metadata` support for this model specifically | **unverified until a live call**; L-3's first call would show it |

## The one real incompatibility: output caps

At default (medium) effort the model's reasoning tokens use up the output cap. The approved caps were sized for a non-reasoning model:
- **extraction:** 4,000;
- **generation:** 3,000;
- **the check script (L-1):** a fixed 64.

These would likely truncate. The reasoning guide suggests reserving far more when starting out.

Options:
- **A. No code change (recommended for L-3).** Each L-run sets the model and a larger cap in its own process environment only, as plan §6 already does for retries. For L-3 that's extraction cap 16,000, the setting's validated maximum. Actual reasoning use is logged, so the production caps can then be chosen from real figures.
- **B. Small code change (needs your approval, as it reopens a Phase 4.1 file).** An optional `OPENAI_REASONING_EFFORT` setting that sends `reasoning={"effort": …}`, for example `low`, keeping output small and predictable.

Either way, **L-1's check script needs a change before it can verify `gpt-6-luna`**, because its 64-token cap is a constant in code. That's a one-line change (for example 2,000), which also needs your approval.

## Recommendation

1. Use `gpt-6-luna` for extraction and generation. It's the documented replacement, it's 4× cheaper on input and about 3× cheaper on output, and `gpt-4.1-mini` stops working on 14 Jan 2027.
2. Keep the approved order with the final model: re-run **L-1** (after the check-script cap change) and **L-2** on `gpt-6-luna` before **L-3**. L-1 and L-2 already passed on `gpt-4.1-mini`, but that result doesn't carry over to a different model.
3. For the permanent configuration, you set `OPENAI_EXTRACTION_MODEL` and `OPENAI_GENERATION_MODEL` to `gpt-6-luna` in `backend/.env` yourself. Caps are set once L-1 to L-4 have shown real reasoning usage.
