# Synthetic showcase dataset: data-population plan

Status: **local only**. Nothing here has been run against production. Running it there needs the
owner's explicit approval after reviewing [the report](data-population-report.md).

## What is created

| Feature | Planned records | Main tables |
|---|---|---|
| Accounts | 6 candidates, 3 company administrators, 4 recruiters | `users`, `user_roles` |
| Organisations | 3 verified fictional organisations, 7 memberships, 3 open invitations | `organizations`, `organization_memberships`, `organization_invitations` |
| Jobs | 13 published, 1 draft, 1 archived | `job_descriptions`, `extraction_attempts` |
| Profiles | 6, from nearly empty to complete | `candidates` |
| CVs | 11 generated DOCX files: approved, awaiting review, unreadable, AI extraction failed | `cv_documents`, `extraction_attempts`, files in `storage/cvs` |
| Matches | At least 5 per established candidate, scored by the real matcher | `candidate_job_matches` |
| Applications | At least 14, covering every stage of the pipeline | `job_applications`, `job_application_events`, `job_application_approvals`, `application_tracking_events` |
| Interview preparation | At least 5, with practice answers and notes | `interview_preparations` |
| Saved jobs | At least 10 | `saved_jobs` |
| Profile sharing (consent) | Pending, granted, declined and withdrawn | `candidate_organization_access`, `candidate_access_audit_events` |
| Dashboard, analytics, activity, notifications, skill gap | No rows of their own: CareerOS counts the records above | none |

## Relationships

```mermaid
flowchart LR
  user[users] --> cand[candidates]
  user --> mem[organization_memberships] --> org[organizations] --> job[job_descriptions]
  cand --> cv[cv_documents]
  cv --> match[candidate_job_matches]
  job --> match
  cv --> app[job_applications]
  job --> app
  app --> ev[job_application_events]
  app --> appr[job_application_approvals]
  app --> track[application_tracking_events]
  cand --> prep[interview_preparations]
  job --> prep
  cand --> acc[candidate_organization_access]
  org --> acc
```

`job_applications.job_description_id` is `RESTRICT`: a job with applications cannot be deleted.

## Requested items the product does not have

The dataset does not invent fields, so these are shown the way CareerOS already works.

| Requested | What CareerOS supports | How it is shown |
|---|---|---|
| "Under review" and "shortlisted" stages | Stages are submitted, interview, offer, rejected and note | "Submitted" plus a dated note saying it is under review or shortlisted |
| Recruiters see their applicants | Applications are private to the candidate and never sent to employers. Recruiters see only candidates who agreed to share | Recruiters see candidates who shared a profile and approved CV |
| Suggested interview answers | The AI gives answer structures, never answers; candidates write their own | Suggested structure for every question, plus written practice answers |
| CV "processing" status | Unfinished CVs are picked up by crash recovery, which makes a paid AI call | Only finished states are created |

## How it is built

- One command, `backend/scripts/seed_showcase.py`, with its data in `showcase_data.py`.
- It calls the application's own functions for uploading, approving and activating CVs, posting and
  publishing jobs, matching, preparing, editing, approving and tracking applications, interview
  preparation, invitations and consent. Their checks all run.
- The AI's place is taken, inside this process only, by written content. That content passes the same
  evidence checks as real AI output. No AI request is made and no AI usage is recorded.
- No email is sent. Alerts are switched off inside the process, so the deliberately failed CVs cannot
  reach Slack.
- Accounts and organisations are inserted already verified, as `seed_demo.py` does, because the
  registration service would send email.

## How synthetic data is identified

- Every account and organisation address ends in `demo.example.com`, a reserved domain that cannot receive email.
- Every organisation name ends in "(Demo)" and its description says it is fictional.
- Every job has `source = "synthetic"`, which the site labels, and says so in its text.
- Phone numbers come from the range Ofcom reserves for drama. Every CV file has the author "synthetic".
- The warning banner and synthetic-only mode are unchanged.

## Dates

Candidate-side dates are spread over the previous weeks so charts are not flat. They are written when
each row is inserted; no append-only row is ever changed. The platform's security log
(`audit_events`) is **never** back-dated: it shows when the command really ran.

## Repeating it

Every record has a natural key: address, organisation address, job title within the organisation, CV
file name, candidate and job. An existing record is skipped, so a second run changes nothing. If an
address exists but is not a verified account, someone else registered it and the command stops.

If a run is interrupted, seeding and checking both refuse to continue until `reset --execute`.

## Undoing it

`reset` shows what it would remove; `reset --execute` removes it. It deletes only the listed accounts,
their data and files, and the three organisations. It never touches another person's records:

- a job posted by someone else in a showcase organisation is kept;
- if another account has used a showcase job, that job and its organisation are kept and the job is archived;
- if any listed account is under a legal hold, it refuses to run.

Append-only history (`job_application_events`, `candidate_access_audit_events`, `audit_events`)
stays, with its links cleared, because the database refuses to delete it. This is the same as when an
account is deleted normally.

## Safeguards

The command refuses to run without `--synthetic-data-only`, or if the server is not in demonstration
mode. Each account gets its own random password, which is hashed and discarded, never shown. The
accounts are view-only: see [demo account access](demo-access-design.md). Authentication, permissions, spending limits and schema are unchanged.
