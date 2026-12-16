# Phase 4.1: Real OpenAI integration, offline implementation (closure record)

| | |
|---|---|
| **Status** | **APPROVED and COMPLETE** |
| **Approved** | 2026-12-16, by final independent review (ChatGPT) of review package v4 |
| **Approval covers** | the offline implementation of Phase 4.1 Revision 2, with the final corrections in v2–v4 |
| **Approved plan** | `phase-4.1-implementation-plan.md`, Revision 2 (SHA-256 `27cb67a3ebd6020e54f05411e133c266002555b7ee6d9b0c7917d5f313c832b1`) |
| **Reports** | `phase-4.1-offline-report.md`, `phase-4.1-corrections-report.md` (this folder) |
| **Branch / base** | `rebuild-v2`, HEAD `7856439` (`78564392920a118dac19d5df55268cde7efeb8e6`) |
| **Committed?** | **No.** The approved work is uncommitted in the working tree, together with Phases 3.7–3.9; committing needs separate approval. |

## Final results

| Check | Result | Evidence |
|---|---|---|
| Full SQLite suite (v4) | **1,463 passed, 135 skipped, 0 failed** | `evidence/sqlite-full-usage-fix.txt` |
| Correction tests (`tests/test_openai_corrections.py`) | **55 passed** | `evidence/corrections-targeted.txt` |
| Guarded PostgreSQL suite | **135 passed in v3** (all 16,792 checked statements on `careeros_rebuild_test` @ 127.0.0.1:5436, 0 refused, schema at `3f8a1c2d9b47` with 0 differences). **Not re-run in v4:** the final change touched only logging in `openai_client.py`; generation and database code were unchanged since v3. | `evidence/pg-full-refund.txt` |
| Frontend | No frontend file changed in Phase 4.1. The earlier Phase 4.1 run passed `tsc -b`, `eslint` and the build. | offline report |

## Confirmations

- No live OpenAI call was made.
- No API key was accessed, requested, created or stored.
- No file was staged, committed or pushed, and no branch was switched.
- `.env`, `backend/.env`, `frontend/.env.local` and `.claude/` were not modified; dependencies were not changed.
- `careeros_rebuild_dev` was not touched (still at `b5d18e6c3a90`); the original project and its database were not used.

## Review packages

- **Final, approved:** `C:\Users\HP\Desktop\phase-4.1-review-package-v4`. Its `MANIFEST.sha256` has SHA-256 `4d27826c791725e78d9565f5510bcb2ab3180a2a3dcfd13a54a0f7be98c7ea90`, and all its entries verified at closure.
- **Kept as historical evidence, not to be modified:** `phase-4.1-review-package` (v1), `-v2` and `-v3`, and the `.zip` copies of v1, v3 and v4.

## Approved behaviour, in brief

- **All calls** go through `parse_structured`, with `store=False`, output caps, `metadata.operation`, and no user identifier.
- **Input limits.** Character limits apply, plus a byte budget over the complete serialised request; oversized input is refused before any call and is never cut.
- **Concurrency.** Slots are released by the worker. A busy generation is refused with **503 `ai_busy`** before anything is counted.
- **Truncated generation** at the output-token limit gives the allowance back exactly once, in the token-fenced failure update. Every other failure stays counted, under the Phase 3.9 rule. Nothing truncated is persisted.
- **Logging.** Per-attempt logs use allowlisted fields only. Usage is recorded for truncated responses too, including from `LengthFinishReasonError`. No exception text, prompt, content or key is ever logged.
- **CV parsing** runs in a killable child process, with page, encryption, text-length and archive limits.

## Not covered by this approval (still gated, per plan §6 and §10)

The approval is for the **offline** implementation. These steps of the approved plan have not happened and each needs its own approval:
1. **S-0:** an enforced OpenAI hard spending limit with an alert, confirmed by you.
2. **The API key**, added by you (`check_openai_config.py` then shows `key set: yes`).
3. **Live verification L-1 to L-6:** 9 calls in total, one approval card per run.
4. **P-0:** a confirmed retention configuration, recorded before any real candidate data is used.

## Remaining limitations

- `test_application_deadline_overlap` fails if run straight after `test_ai_deadline` (abandoned helper threads still alive). It passes in suite order and on its own. This predates Phase 4.1.
- Abandoned requests are counted against the concurrency limit but not cancelled at the provider.
- Extraction recovery may repeat a billed call.
- The byte budget is conservative and may refuse inputs that would have fitted.
