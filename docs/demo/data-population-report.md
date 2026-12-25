# Synthetic showcase dataset: report

Date: 25 December 2026. Status: **built and tested locally. Production has not been changed.**
Design and safeguards are in [the plan](data-population-plan.md).

## Records created

| Feature | Records | Detail |
|---|---|---|
| Accounts | 13 | 6 candidates, 3 company administrators, 4 recruiters |
| Organisations | 3 | 7 team members and 3 open recruiter invitations |
| Jobs | 15 | 13 published, 1 draft, 1 archived |
| Candidate profiles | 6 | From under 50% to 100% complete |
| CVs | 11 | 6 approved, 2 awaiting review, 2 unreadable, 1 failed AI extraction |
| Match assessments | 24 | Scored by the real matcher, from 0 to 100 |
| Saved jobs | 12 | |
| Applications | 14 | 31 progress entries: submitted, under review, shortlisted, interview, offer, rejected |
| Interview preparations | 6 | Questions, answer structures, practice answers, gap notes |
| Profile sharing requests | 10 | Pending, granted, declined, withdrawn |

Dashboards, analytics, skill gap, activity and notifications are calculated from these records.

## Accounts

All addresses are on `demo.example.com`, which cannot receive email. Each
has its own random password that nobody knows. Visitors open four of them, view-only and without a
password: Amara, Jonah, Idris and Rosalind. See [demo account access](demo-access-design.md).

| Person | Address | Role | CVs | Applications | Interview preparations |
|---|---|---|---|---|---|
| Amara Vossbury | `amara.vossbury@demo.example.com` | Candidate, backend engineer | 2 | 5 | 2 |
| Tomasz Ellerwick | `tomasz.ellerwick@demo.example.com` | Candidate, data analyst | 2 | 3 | 1 |
| Priya Lindenholt | `priya.lindenholt@demo.example.com` | Candidate, designer | 2 | 2 | 1 |
| Callum Adebrook | `callum.adebrook@demo.example.com` | Candidate, nurse | 1 | 2 | 1 |
| Sofia Marchwell | `sofia.marchwell@demo.example.com` | Candidate, marketing | 2 | 2 | 1 |
| Jonah Whitlowe | `jonah.whitlowe@demo.example.com` | Candidate, new graduate | 2 | 0 | 0 |

| Person | Address | Role | Organisation |
|---|---|---|---|
| Helena Crosswaite | `helena.crosswaite@harbourline.demo.example.com` | Company administrator | Harbourline Freight Systems (Demo) |
| Idris Fenmoor | `idris.fenmoor@harbourline.demo.example.com` | Recruiter | Harbourline Freight Systems (Demo) |
| Naomi Achterfeld | `naomi.achterfeld@harbourline.demo.example.com` | Recruiter | Harbourline Freight Systems (Demo) |
| Rosalind Tembrook | `rosalind.tembrook@meadowgate.demo.example.com` | Company administrator | Meadowgate Community Health (Demo) |
| Gareth Okonsby | `gareth.okonsby@meadowgate.demo.example.com` | Recruiter | Meadowgate Community Health (Demo) |
| Marcus Thistleby | `marcus.thistleby@copperfinch.demo.example.com` | Company administrator | Copperfinch Home & Garden (Demo) |
| Leila Stanmarsh | `leila.stanmarsh@copperfinch.demo.example.com` | Recruiter | Copperfinch Home & Garden (Demo) |

Jonah is deliberately a new user, so his dashboard shows early steps rather than a full history.

## Requests CareerOS cannot meet as worded

- **Recruiters do not see applicants.** Applications are private to candidates. Recruiters see
  candidates who agreed to share a profile. Changing this would be a new feature.
- **"Under review" and "shortlisted" are not stages.** They appear as dated notes on submitted applications.
- **Interview answers are not AI suggestions.** The product suggests an answer structure; the written
  answers are the candidate's own practice.
- **No CV is left "processing".** Crash recovery would pick it up and make a paid AI call.

## Things that may look odd

- The dashboard pipeline counts every application that reached a stage. Analytics counts the current
  stage. Amara therefore shows 4 submitted on one and 2 on the other; both are right.
- An application card's "Updated" date is when its content was last changed, not its last progress entry.
- CV text, extracted details, letters and questions were written for the dataset, not produced by
  live AI. They passed the application's own checks.
- Dates are fixed when the command runs, so the activity ages. Invitations expire after 72 hours.
- The older `seed_demo` jobs from "Demo Widgets Ltd" still appear in job discovery.

## Screenshots (local site)

These were taken through the view-only demo entrance, except those of Tomasz, Priya and Leila and
Amara's jobs, skill gap, application and interview pages, which are from the earlier build.

Candidate dashboard:

![Amara's dashboard](screenshots/amara-dashboard.png)

Recruiter dashboard:

![Idris's dashboard](screenshots/idris-home.png)

More: [applications](screenshots/amara-applications.png),
[application detail](screenshots/amara-application-detail.png),
[analytics](screenshots/amara-analytics.png), [skill gap](screenshots/amara-skills.png),
[interview preparation](screenshots/amara-interview-detail.png), [jobs](screenshots/amara-jobs.png),
[CV review](screenshots/jonah-cv.png), [Tomasz](screenshots/tomasz-dashboard.png),
[Priya](screenshots/priya-dashboard.png), [recruiter's jobs](screenshots/idris-jobs.png),
[recruiter's candidates](screenshots/idris-candidates.png), [Meadowgate](screenshots/rosalind-home.png),
[team](screenshots/rosalind-team.png), [Copperfinch](screenshots/leila-home.png).

## Test results

The dataset is covered by `backend/tests/test_seed_showcase.py` and `test_seed_showcase_postgres.py`, on PostgreSQL 16 and 18.

## Resetting safely

Run from `backend`, with the target environment's settings:

1. `python -m scripts.seed_showcase reset --synthetic-data-only` lists what would be removed. It changes nothing.
2. `python -m scripts.seed_showcase reset --synthetic-data-only --execute` removes it.
3. `python -m scripts.seed_showcase seed --synthetic-data-only` creates it again with fresh dates.
4. `python -m scripts.seed_showcase check --synthetic-data-only` confirms it is complete.

Reset removes only the listed accounts, their data and files, and the three organisations. Anything a
visitor added to those accounts goes too. Jobs used by other accounts are kept and archived.
Append-only history stays, with its links cleared.

## Production

Not loaded. Loading it needs the owner's separate approval.
