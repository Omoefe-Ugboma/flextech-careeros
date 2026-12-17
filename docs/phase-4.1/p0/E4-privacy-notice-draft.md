# P-0 item E4: candidate privacy notice, working draft

- **Status:** draft, 2026-12-16. **Not reviewed, not published.**
- **Placeholders:** `[square brackets]` mark information only the organisation can supply.
- **Notes for reviewers:** text in *italics* is a note, not notice wording.
- **Source of facts:** CareerOS behaviour as built and verified in Phases 3.7–4.1, `docs/data-retention.md`, and OpenAI's documentation (read 2026-12-16).

*Before publishing, it must be consistent with decision B, the DPA (E1), the DPIA (E3), the residency decision (E5) and CareerOS's own retention periods (F). Where those aren't decided yet, the draft says so.*

---

## How we use your information in CareerOS

**Who we are.** [Organisation legal name], [address], is the controller of your personal information. Contact: [privacy contact email]. [Data protection officer, if appointed.]

### What we collect
- **Account details:** your email address and sign-in information. Passwords are stored only in hashed form.
- **Your CV:** the file you upload, the text in it, and the details we extract from it: name, contact details, location, summary, skills, education, work history, projects and certifications. A CV may contain other information you choose to include.
- **Applications:** the jobs you prepare applications for, the cover letters and fit points generated for you, any edits you make, and your approvals.
- **Activity records:** a record of key actions on your applications (for example, created, generated, edited, approved), with the time and the account that acted.

### Why we use it, and our lawful basis
| Purpose | Lawful basis |
|---|---|
| Create your profile from your CV | [e.g. contract / legitimate interests: to be confirmed in the DPIA] |
| Show how your CV matches published jobs | [to be confirmed] |
| Generate a draft cover letter and fit points **when you ask** | [to be confirmed] |
| Keep a record of approvals and actions, for accountability and security | [e.g. legitimate interests: to be confirmed] |

*If CVs contain special-category data, an Article 9 condition is also needed. The DPIA (E3) must settle this.*

### Use of AI
- We use an AI service, **OpenAI**, as our processor:
  - to read your CV and extract its details;
  - to read job descriptions;
  - when you ask, to draft a cover letter and fit points.
- **You stay in control:**
  - generated content is a draft;
  - each fit point is shown beside the words from your CV it relies on;
  - you can edit or remove content;
  - **nothing is sent to an employer** by generating or approving it.
- **No decision with legal or similarly significant effects is made about you by automated means.** *Confirm this against how matches are used by employers, if at all.*
- OpenAI doesn't use this information to train its models.

### Sharing
- **OpenAI** (AI processing), under a data processing agreement. [Other processors, e.g. hosting provider, email provider.]
- [Employers: only if and when you choose to send an application. *Describe the actual flow, which doesn't exist yet.*]

### International transfers
OpenAI processes data [in the United States / in the EU region: depends on decision E5], under [transfer mechanism from the DPA (E1)].

### How long we keep it
| Information | Kept for |
|---|---|
| Information sent to OpenAI | We tell OpenAI not to store responses. OpenAI may keep it for up to 30 days for abuse monitoring. *Use this wording only if decision B is B1. With ZDR or MAM approved, replace it.* |
| Your CV file and extracted details | [period: **not yet defined** — item F] |
| Applications, generated content and approvals | [period: **not yet defined** — item F]. Approved content is kept as long as the application exists. |
| Activity records | [period]. *Today they are kept indefinitely and survive deletion of the application; item F must decide whether that is justified, including after an erasure request.* |

### Your rights
You can ask to access, correct or delete your information, to restrict or object to its use, and to receive a copy (portability). Contact [privacy contact email]. *Erasure today needs a manual step: deleting a user account doesn't delete the linked candidate profile; see item F and `docs/data-retention.md`.*

You can complain to the Information Commissioner's Office (ico.org.uk). [Or the relevant EU authority, if applicable.]

### Changes
We'll update this notice if our use changes. Last updated: [date].

---

## Evidence needed to tick E4
- The final wording, approved by the data-protection lead or legal adviser.
- Consistency checked against B, E1, E3, E5 and F.
- Where and how candidates see it before uploading a CV. *This may need a small frontend change, which would be planned separately.*
