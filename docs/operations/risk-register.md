# Known limits

CareerOS is a **demonstration with synthetic data**. It is not approved for real candidates, and the software refuses to
leave demonstration mode without a reviewed code change. The current risk list, with owners and dates, is kept privately.

| Area | Must be true before real candidates |
|---|---|
| Privacy | Approved privacy notice, lawful basis, impact assessment and retention periods |
| Suppliers | Data agreements with every company that would hold personal data |
| Security | Independent penetration test, a second sign-in factor for administrators, a decision on malware scanning |
| AI | Accuracy measured on the live model, fairness reviewed, a person decides every outcome |
| Operations | Monitoring and incident response proved; a restore rehearsed on the real services |
| Capacity | Measured with uploads and sign-ins together |

What the software does today: [database security](../security/database-security.md),
[rate limits](visitor-address-and-rate-limits.md), [backup and recovery](backup-and-disaster-recovery.md),
[release conditions](../deployment/real-data-release.md).

**Found a security problem?** Please report it privately to the repository owner through GitHub, not in a public issue.
