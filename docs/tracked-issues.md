# Tracked issues

This register lists open issues carried between phases. Approved by the project owner on 2026-12-16. Each item stays open until a phase plan resolves it and the project owner approves the fix.

| ID | Title | Status | Raised | Target | Details |
|---|---|---|---|---|---|
| **F-1** | Job skills extracted verbatim with qualifiers and punctuation ("Strong SQL.", "Power BI or a similar BI tool."), which weakens skill matching against CV skills | **Implemented 2026-12-17, awaiting project owner approval.** `services/matching/skill_normalisation.py` (version 1), tests in `tests/test_skill_normalisation.py`; the L-3 Data Analyst job now reaches 100% required-skill coverage | Phase 4.1 live run L-3 | **Next development phase** | Proposal: `phase-4.1/F-1-skill-normalisation-proposal.md`. Keep the original text and add a deterministic canonical key for matching ("SQL", "Strong SQL", "Advanced SQL" → `sql`). No AI call, no migration. Not implemented. |
| P-0 | Retention readiness before real candidate data | **Open, blocking real data** | Phase 4.1 plan | Before any real data | `phase-4.1/p0-retention-checklist.md` |
| O-3 | CV character limit (60,000) exceeded the 40,000-byte request budget | **Closed in code 2026-12-22:** the default is now 32,000. An older value in a local `backend/.env` still wins | Phase 4.1 readiness review | Project owner configuration | `phase-4.1/production-configuration.md` |
| T-1 | Code defaults and `backend/.env.example` still show `gpt-4.1-mini` (deprecated) and caps of 4,000 and 3,000 | **Closed 2026-12-22:** defaults and template are `gpt-6-luna`, 6,000 and 4,000 | Phase 4.1 readiness review | Next development phase | The approved `backend/.env` values take precedence. Updating the defaults is a small code and template change. |

## F-1 acceptance criteria (for the next phase)

1. Original extracted skill text is stored and shown unchanged.
2. Matching uses canonical keys. "SQL" on a CV meets "SQL", "Strong SQL." and "Advanced SQL" in a job. "Python" doesn't meet "SQL".
3. Qualifiers and years are kept as context and never used to reject a candidate automatically.
4. Unknown skills are not broadened or guessed; their cleaned text is the key.
5. No change to extraction prompts, stored extracted data, evidence checks or generation; no new AI calls.
6. Table-driven tests cover every example in the proposal, plus edge cases.
