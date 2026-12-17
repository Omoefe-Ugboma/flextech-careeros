# P-0: retention readiness checklist

- **Status:** checklist **approved by the project owner on 2026-12-16**. It was later updated the same day from a re-read of the official documentation (dashboard location, prompt caching, data residency, sub-processor list), and **the update was approved by the project owner on 2026-12-16**. P-0 itself is **open** until section G is signed off.
- **Gate:** **no real candidate data may be processed until every "Required" item below is ticked and section G is signed off.** Synthetic test data only until then.
- **Sources (official OpenAI documentation), re-read 2026-12-16:**
  - "Data controls in the OpenAI platform", https://developers.openai.com/api/docs/guides/your-data
  - "Data residency", https://developers.openai.com/api/docs/guides/data-residency. Only about half of this page could be read reliably; confirm residency details with OpenAI.
  - Sub-processor list, https://openai.com/policies/sub-processor-list/
  - Re-read them at sign-off, because provider terms change.
- **Approved:** as Decision 3 in `phase-4.1-production-readiness.md`.

## A. Responses API application state (what `store` controls)

**Provider position:** responses are kept as application state for **30 days by default, or when `store=true`**.

- [x] CareerOS sends `store=false` on every call. This is enforced in `parse_structured` and covered by tests; it was seen on all 13 live calls.
- [x] L-6: the project owner saw **no stored responses** in the dashboard.
- [x] CareerOS doesn't use background mode, conversations, threads, files, vector stores or containers.
- [ ] **Required:** for the **production** project and key, confirm in the dashboard that no logging or retention setting overrides per-call storage. The documentation places these under Settings → Organization → Data controls:
  - the "Data Retention" tab, set per organisation or project (default, ZDR, MAM or none; the ZDR and MAM options appear only after approval);
  - the "API call logging" setting.
- [ ] **Required:** confirm with OpenAI whether **prompt caching** keeps any content beyond the request. The documentation lists caching as a separate retention exception and points to its own guide, which has not been reviewed. CareerOS does not configure caching itself.

## B. Abuse-monitoring retention (not controlled by `store`)

**Provider position:** API inputs and outputs are kept in abuse-monitoring logs **for up to 30 days**, or longer where law or harm prevention requires. **`store=false` does not change this.** Without ZDR or MAM, CV text, job text and generated letters are held by OpenAI for up to 30 days.

- [ ] **Required decision**, one of:
  - **B1:** accept standard 30-day abuse-monitoring retention, covered by the DPA (E1) and disclosed in the privacy notice (E4);
  - **B2:** apply for ZDR (C) or MAM (D), and don't process real data until it is approved.

## C. Zero Data Retention (ZDR) eligibility

**Provider position:**
- Customer content is excluded from abuse-monitoring logs.
- `store` is always treated as false on `/v1/responses`.
- **Prior approval by OpenAI** and acceptance of extra requirements are needed, through OpenAI sales.

- [x] **Endpoints:** CareerOS uses `/v1/responses` only, which is listed as eligible (with limitations). It uses none of the features listed as ineligible: conversations, threads, assistants, agents, files, vector stores, batches, fine-tuning, evals.
- [ ] **Required if chosen:** confirm in writing with OpenAI that **structured outputs** (`text.format` JSON schema), as used by every CareerOS call, are covered. The page doesn't say.
- [ ] **Required if chosen:** approval received and the ZDR requirements accepted.

## D. Modified Abuse Monitoring (MAM) eligibility

**Provider position:**
- Customer content is excluded from abuse-monitoring logs across all API endpoints. Rare image and file safety classifiers are the exception; CareerOS sends neither.
- The same prior approval as ZDR is needed.

- [ ] **Required if chosen:** approval received and the requirements accepted.
- **Note for C and D:** the page says specific safety-retention programmes can still keep content for review even under ZDR or MAM. Record the residual risk in the DPIA (E3).

## E. Organisational and contractual requirements

- [ ] **E1 Required:** a Data Processing Addendum with OpenAI, with OpenAI recorded as a processor. Neither documentation page links the DPA; obtain it through OpenAI's business terms or sales. Review OpenAI's own sub-processor list.
- [ ] **E2 Required:** confirm the organisation has **not opted in** to sharing API data for training. API data is not used for training by default.
- [ ] **E3 Required:** a lawful basis, and a DPIA for AI processing of CVs. CVs can contain special-category data, such as health or religion.
- [ ] **E4 Required:** a candidate privacy notice covering:
  - the AI processing and its purpose;
  - OpenAI as processor;
  - the retention from B (and C or D);
  - the candidate's rights.
- [ ] **E5 Decide:** data residency. According to the data-residency guide:
  - **Europe** (EEA and Switzerland, `eu.api.openai.com`) offers regional storage **and** processing.
  - **The UK** (`gb.api.openai.com`) offers **storage only, not processing**. The UK is not part of the Europe region.
  - Residency is chosen **when a project is created and cannot be changed later**. Eligibility needs contact with OpenAI sales.
  - `/v1/responses` is listed for EU storage and processing.
  - Eligible models released on or after 5 March 2026 cost **10% more** under residency.
  - **CareerOS impact:** the app has no setting for a regional endpoint today. Using one would need a small reviewed code change, plus a new project and key.
- [ ] **E6 Decide:** who in the organisation may see API usage and logs in the OpenAI dashboard. Give that access to as few people as possible.
- [x] **E7:** spending limit and alert (S-0) in place.

## F. CareerOS's own retention

- [ ] **Required:** confirm retention periods for uploaded CV files, extracted data, job applications and their versions, approvals and audit events. Check them against `docs/data-retention.md` and the privacy notice (E4).
- [ ] **Required:** confirm deletion works end to end for a candidate's request (files, database rows, backups), or record the known gaps.
- [x] **CareerOS logs:** AI attempt logs hold allowlisted metadata only, with no CV, job or generated content. This was verified in every live run.

## G. Sign-off (P-0 resolved)

- A: ticked.
- B: B1 or B2 chosen and recorded.
- C or D: approved (if B2 was chosen).
- E1–E4: ticked; E5 and E6 decided.
- F: confirmed.

| Item | Decision / evidence | By | Date |
|---|---|---|---|
| B choice | | | |
| E1 DPA | | | |
| E3 DPIA | | | |
| E4 privacy notice | | | |
| F own retention | | | |
| **P-0 resolved** | | | |

## H. Progress tracker

Updated as evidence arrives. An item is **Done** only when its evidence exists. Drafts don't count.

| # | Item | Section | Status | Working document / evidence |
|---|---|---|---|---|
| 1 | Abuse-monitoring decision (B1, B2a ZDR or B2b MAM) | B | **Draft brief ready**, not decided | `p0/B-abuse-monitoring-decision.md` |
| 2 | Data Processing Addendum with OpenAI | E1 | **Review checklist ready**, no DPA yet | `p0/E1-dpa-review.md` |
| 3 | Candidate privacy notice | E4 | **Working draft ready**, not reviewed | `p0/E4-privacy-notice-draft.md` |
| 4 | Production project dashboard: retention and API-call logging settings | A | Outstanding | |
| 5 | Prompt caching retention confirmed with OpenAI | A | Outstanding | |
| 6 | Structured outputs covered under ZDR (only if B2a) | C | Outstanding / not applicable until B is decided | |
| 7 | No training opt-in confirmed | E2 | Outstanding | |
| 8 | DPIA and lawful basis (including special-category data) | E3 | Outstanding | |
| 9 | Data residency decision (none, EU, UK storage only) | E5 | Outstanding | |
| 10 | Dashboard access decided | E6 | Outstanding | |
| 11 | CareerOS retention periods and end-to-end deletion | F | Outstanding. **Known gaps:** no periods defined for CVs and applications; audit events kept indefinitely; erasure needs a manual candidate deletion (`docs/data-retention.md`) | |
| 12 | Section G sign-off | G | Outstanding: **P-0 is not complete** | |

Already done: `store=false` on every call; L-6 (no stored responses); no ineligible features used; logs hold metadata only; spending limit and alert (S-0).
