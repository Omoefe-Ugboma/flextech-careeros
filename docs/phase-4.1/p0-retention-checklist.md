# P-0: retention readiness checklist

- **Status:** checklist **approved by the project owner on 2026-12-16**; P-0 itself is **open** until section G is signed off.
- **Gate:** **no real candidate data may be processed until every "Required" item below is ticked and section G is signed off.** Synthetic test data only until then.
- **Source:** OpenAI, "Data controls in the OpenAI platform", https://developers.openai.com/api/docs/guides/your-data, read 2026-12-16. Re-read it at sign-off, because provider terms change.
- **Approved:** as Decision 3 in `phase-4.1-production-readiness.md`.

## A. Responses API application state (what `store` controls)

**Provider position:** responses are kept as application state for **30 days by default, or when `store=true`**.

- [x] CareerOS sends `store=false` on every call. This is enforced in `parse_structured` and covered by tests; it was seen on all 13 live calls.
- [x] L-6: the project owner saw **no stored responses** in the dashboard.
- [x] CareerOS doesn't use background mode, conversations, threads, files, vector stores or containers.
- [ ] **Required:** for the **production** project and key, confirm in the dashboard (project → data controls) that no logging or retention setting overrides per-call storage.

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

- [ ] **E1 Required:** a Data Processing Addendum with OpenAI, with OpenAI on the sub-processor list. The DPA is part of OpenAI's business terms, not the data-controls page.
- [ ] **E2 Required:** confirm the organisation has **not opted in** to sharing API data for training. API data is not used for training by default.
- [ ] **E3 Required:** a lawful basis, and a DPIA for AI processing of CVs. CVs can contain special-category data, such as health or religion.
- [ ] **E4 Required:** a candidate privacy notice covering:
  - the AI processing and its purpose;
  - OpenAI as processor;
  - the retention from B (and C or D);
  - the candidate's rights.
- [ ] **E5 Decide:** data residency. OpenAI publishes a separate data-residency guide, not yet reviewed; read it if UK or EU residency is required.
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
