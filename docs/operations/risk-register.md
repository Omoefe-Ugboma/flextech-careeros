# Outstanding risks

After the v1.0 release, 2026-12-24 ([acceptance record](../deployment/release-acceptance-v1.0.0.md)). The owner accepted the operational risks **for a synthetic-data demonstration only**. Which of these block v1.0: [final audit](../V1_FINAL_AUDIT.md). This is the current list; older reports keep their own as history. Levels assume **today's use: a demonstration with synthetic data**. The last column shows what must be closed before real candidates.

| ID | Risk | Level now | What limits it today | Next step | Before real data |
|---|---|---|---|---|---|
| S-1 | The application could change or erase audit history if it used the database owner role | Low since v1.0 | Restricted role `careeros_app` in production, checked 2026-12-24 | Repeat the role check after each release | Done for v1.0 |
| S-2 | Per-address limits depend on `CLIENT_IP_HEADER` | Low since v1.0 | Set; the check from outside said `SAFE`, and the owner signed in over mobile data, 2026-12-24 | Repeat the check if the address or the host changes | Done for v1.0 |
| P-2 | Nobody is told when production fails | High | Alerting runs in v1.0 but writes only to the log | Connect the alert channel and the outside monitor (owner) | **Yes** |
| B-1 | Every copy of the backups is on one computer | High | Neon's 6-hour window; a Neon branch from before v20 | Copy the encrypted backup elsewhere | **Yes** |
| D-2 | CVE-2026-156183 has no fixed release | Medium | Memory limit, live | Adopt the first fixed `pypdf` | Review |
| D-4 | Little spare memory when sign-ins and CV uploads coincide | **High** | Automatic restart; visitor limits are not yet live (S-2) | Password checks now take turns: [measured](../phase-5/04-memory-timeouts-and-performance.md) and built locally; needs a release | **Yes** |
| D-6 | CVs crafted to use as much memory as possible, together with the busiest moment, could leave too little memory | Medium | One CV at a time: 86 to 94 MB free in [three local runs](../deployment/release-package-v1.0.md#6-evidence-for-one-cv-at-a-time). On Fly 280 to 283 MB free **at rest**; not measured under load there | Watch the low-memory alert | **Yes** |
| D-7 | With one CV at a time, uploads are often not read at the first attempt when many arrive: 44 of 74 with 30 busy people, 1 of 16 at the normal peak | Medium | The file is kept and its owner can retry; a `server_busy` alert | Accepted cost of the D-6 choice, for a demonstration. Before real use: a larger machine or an upload queue | **Yes** |
| D-5 | The only fallback, v20, is vulnerable | Medium | Emergency use only | Make the next good release the fallback | **Yes** |
| B-2 | No scheduled database dump, and Neon keeps 6 hours | Medium | Manual dumps before releases | Weekly dump, or a longer window | **Yes** |
| P-5 | A restore into Neon, or of a Fly volume, was never rehearsed | Medium | A complete recovery was [rehearsed in isolation](../phase-5/06-recovery-rehearsal.md) | A drill on a scratch Neon branch and a separate Fly app; needs approval | **Yes** |
| B-4 | **CV files have no copy outside Fly.** Up to a day of uploads can be lost, and all of them if the Fly account or volume and its snapshots are lost | Medium | Daily snapshots kept 5 days; synthetic files only | Choose an off-Fly copy | **Yes** |
| B-5 | A restore brings back withdrawn consent, deleted CVs and old passwords | Medium | [Steps to repeat them](backup-and-disaster-recovery.md), by hand, only if the old database can still be read | Owner to accept, or decide on a record kept elsewhere | **Yes** |
| C-1 | AI spending, and an OpenAI account shared with members whose owners are not identified | Low | $0.50 a day and $4 a month in CareerOS; OpenAI's enforced $5 | Review who else can use the OpenAI account | **Yes** |
| C-2 | Fly has no spending cap, and its alert only warns. A $4 alert was created on 2026-12-24 | Low | One machine, no scaling | Read the bill monthly | Yes |
| C-3 | Sign-ups can use up Resend's 100 emails a day, so real users get no verification or reset email | Medium | Total registration limit, but it is higher | Daily shares built and tested locally; need a release | **Yes** |
| AI-3 | Text hidden in a document can influence AI results | Medium | No tools, fixed output, human review. Review signals find 83%; the target is 90% | Live evaluation | **Yes** |
| AI-4 | AI accuracy on the live model is not measured | Medium | Human review | Paid evaluation | **Yes** |
| AI-5 | Fairness of matching is not measured | Medium | Rules only, reasons shown | Design a review with legal advice | **Yes** |
| G-1 | Retention periods not approved; permanent deletion is off | Medium | Synthetic data only | Owner and legal decision | **Yes** |
| G-2, G-4 | Legal-hold procedure not approved; a candidate can delete a CV during a hold | Medium | Synthetic data only | Owner and legal decision | **Yes** |
| N-1 | No privacy notice | Medium | Real data blocked in code | Owner and legal | **Yes** |
| SEC-1 | No independent penetration test | Medium | Internal review and automated tests | Commission one | Recommended |
| SEC-2 | No multi-factor sign-in for administrators | Medium | Strong password rules, account lock | Build it | Recommended |
| SEC-3 | Uploads are not scanned for malware | Medium | Files are read in isolation and only served as downloads | Decide on a scanner | Recommended |
| P-1 | One machine and one process: any failure or release interrupts everyone | Medium | Automatic restart | Review after load testing | Review |
| P-7 | Database and CV files are backed up separately and can disagree after a restore | Low | Snapshot and dump taken together at releases | Accept, or use object storage | Review |
| F-1 to F-5 | Five defects found by the final audit, the most serious in resource use and waiting for email | High | Synthetic data only; automatic restart | [Fixed and tested](../V1_FINAL_AUDIT.md) locally; needs a release | **Yes** |
| P-8 | A slow database query | Low | Stopped after 15 seconds since v1.0 | None | Done for v1.0 |
| S-6 | Registering an existing address repeatedly answers faster | Low | Registration limits | Accepted for now | Review |
| B-3 | Four older backups are not encrypted | Medium | Kept on the owner's computer only | Owner decides after the off-computer copy | **Yes** |

"Yes" in bold marks a release condition in [real-data-release.md](../deployment/real-data-release.md) or something recommended here as equally necessary. The conditions enforced by the release list are S-1, S-2, G-1, G-2, N-1, AI-4, P-2 and P-5.

What blocks v1.0, as opposed to real candidates, is decided only by the [v1.0 milestone](../V1_COMPLETION_MILESTONE.md).

Review this register monthly and before every release.
