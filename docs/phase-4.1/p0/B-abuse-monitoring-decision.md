# P-0 item B: abuse-monitoring retention, decision brief

- **Status:** draft for the project owner, 2026-12-16. **Not decided.**
- **Source:** https://developers.openai.com/api/docs/guides/your-data, read 2026-12-16.

## The fact to decide on

- OpenAI keeps API inputs and outputs in abuse-monitoring logs **for up to 30 days**, or longer where law or harm prevention requires.
- CareerOS sends `store=false`. That stops response storage, but **does not change this retention**.
- So, without an approved exception, OpenAI holds the following for up to 30 days:
  - every CV's text;
  - every job description;
  - every generated cover letter and fit point.
- These are personal data. CVs can include special-category data, such as health or religion.

## Options

| | B1: accept standard retention | B2a: apply for ZDR | B2b: apply for MAM |
|---|---|---|---|
| What OpenAI keeps | Up to 30 days in abuse-monitoring logs | Content excluded from abuse-monitoring logs; `store` always false | Content excluded from abuse-monitoring logs on all endpoints |
| Needs | DPA (E1), privacy notice disclosure (E4), DPIA (E3) | OpenAI's prior approval and extra requirements, through sales; written confirmation that structured outputs are covered | OpenAI's prior approval, through sales |
| Code change | None | None expected (CareerOS uses only eligible features); confirm | None |
| Time to real data | Shortest, once E1, E3 and E4 are done | Depends on OpenAI approval | Depends on OpenAI approval |
| Residual risk | Content with OpenAI for up to 30 days | Safety-retention programmes may still keep flagged content | Same as ZDR |

## Questions to settle first

1. **Sensitivity:** does the DPIA (E3) find 30-day provider retention acceptable for candidate CVs? Consider candidate expectations and any special-category data.
2. **Customers:** do any employer customers or contracts require zero or minimal provider retention?
3. **Timing:** is OpenAI approval time acceptable? If B2 is chosen, real data waits for approval.
4. **Interim option:** some organisations start with B1 and apply for ZDR or MAM in parallel. That is acceptable only if the privacy notice describes B1 retention until the approval arrives.

## Evidence needed to tick B

- The written decision: B1, B2a or B2b, with the reasons.
- **For B1:** the signed DPA (E1), the DPIA conclusion (E3) and the published notice wording (E4).
- **For B2:** OpenAI's approval and, for ZDR, written confirmation about structured outputs. Also a screenshot or record of the project's "Data Retention" setting showing ZDR or MAM, under Settings → Organization → Data controls.

## Not legal advice

This brief sets out the documented facts and the options. The decision belongs to the project owner, ideally with the organisation's data-protection lead or legal adviser.
