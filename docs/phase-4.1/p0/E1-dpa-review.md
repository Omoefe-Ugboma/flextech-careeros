# P-0 item E1: Data Processing Addendum with OpenAI, review checklist

- **Status:** draft for the project owner, 2026-12-16. **No DPA is in place yet.**
- **Where to get it:** OpenAI's data-controls and data-residency pages don't link a DPA. Obtain it through OpenAI's business terms or the account or sales team, then file the signed or accepted copy (not in this repository).
- **Assumption:** UK GDPR and the Data Protection Act 2018 apply, given the UK context of the synthetic data. Confirm this, and whether EU GDPR also applies (for example, EU candidates).

## What to check in the DPA

| # | Check | Why it matters for CareerOS | Result |
|---|---|---|---|
| 1 | **Roles:** the organisation is controller and OpenAI is processor for API data | CVs are processed on the organisation's instructions | |
| 2 | **Subject matter and purpose:** API processing to provide the service; covers CV text, job text and generated content | The three CareerOS operations | |
| 3 | **Categories of data and people:** candidates' personal data, possibly special-category | CVs can contain health or religion data | |
| 4 | **No training:** API data not used to train models without opt-in | Matches the documentation; must also be contractual | |
| 5 | **Retention:** abuse-monitoring logs up to 30 days, or ZDR or MAM terms if approved | Must match decision B and the privacy notice | |
| 6 | **Sub-processors:** list, notice of changes, right to object | https://openai.com/policies/sub-processor-list/ | |
| 7 | **International transfers:** mechanism for transfers outside the UK (for example, the UK International Data Transfer Addendum or another valid mechanism) | Processing happens outside the UK unless residency (E5) is chosen; the UK region offers storage only | |
| 8 | **Security measures** described (Article 32) | Needed for the DPIA | |
| 9 | **Breach notification:** timing and content | The organisation has its own 72-hour duty to the ICO | |
| 10 | **Assistance** with data-subject requests and DPIAs | CareerOS must answer access and erasure requests | |
| 11 | **Deletion or return** at the end of the service | Exit plan | |
| 12 | **Audit and information rights** | Controller accountability | |

## Evidence needed to tick E1

- The accepted or signed DPA, with its date and version, stored in the organisation's records.
- This table filled in, with any gaps and how they are handled.
- OpenAI added to the organisation's processor or sub-processor register.

## Not legal advice

Have the organisation's data-protection lead or legal adviser confirm the review.
