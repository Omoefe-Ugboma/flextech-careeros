# Commercial-readiness gap assessment

v21, 2026-12-23. The [roadmap](NEXT_PHASE_ROADMAP.md) says in which order to close the gaps.

## Verdict

| Use | Ready? |
|---|---|
| Demonstration with synthetic data | **Yes**, and live |
| Pilot with real candidates | **No** |
| Paid commercial service | **No** |

The features are largely built and tested. What is missing is mostly operations, privacy approval and proof with real use.

## Gaps by area

| Area | In place | Missing for a pilot | Also missing for a paid service |
|---|---|---|---|
| **Security** | Role and tenant isolation, session control, audit history, upload limits, dependency checks | Restricted database role (S-1), per-address limits (S-2), malware decision | Penetration test and fixes, administrator multi-factor sign-in |
| **Reliability** | Health checks, automatic restart, verified local restores, tested rollback command | Outside monitor and alerts, Neon restore drill, scheduled and off-computer backups, more memory | Agreed recovery targets, load test at the expected size, a second machine if the targets need it |
| **Privacy and legal** | Consent, export, deletion requests, legal-hold tools, real data blocked in code | Approved retention periods, privacy notice, legal-hold procedure, provider agreements reviewed, impact assessment if advisers require it | Customer terms and data-processing agreement, breach process with named people |
| **AI quality** | Human review, evidence checks, rule-based matching | Live accuracy and injection evaluation | Fairness review, regular re-evaluation when a model changes |
| **Cost control** | Per-user AI limits, low fixed cost | Provider limits set, an AI limit across all users | Cost per customer known, paid plans at Neon and Resend |
| **Support** | Error references, incident runbook | Named contacts, a support address | Support hours, status page, onboarding material |
| **Commercial** | Working product for candidates, recruiters and administrators | Pilot customer, success measures | Pricing, billing, organisation closure |

Legal advisers decide which privacy and employment rules apply. This assessment is not legal advice.

## Evidence that does not exist yet

- Any use by real candidates or employers.
- Live AI accuracy, cost per task, or fairness.
- More than one person using production at a time. A local test managed 30 users without errors, on a faster machine.
- Willingness to pay.

## Cost expectation

About $15 a month for a pilot of 100 active users, and about $110 for 1,000. These are modelled figures, before the price of monitoring, testing and legal work: [operating costs](../operations/operating-costs.md).
