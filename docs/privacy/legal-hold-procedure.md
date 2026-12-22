# Legal-hold procedure

**Status: PENDING OWNER APPROVAL.** This is a recommended draft. It is not legal advice and has not had legal review. The mechanism is built and tested; this procedure for using it is not agreed.

## What a hold does

A hold stops the permanent deletion of one account, even when its deletion is due. It changes nothing else: the user can sign in, export data, and request or cancel deletion. The user is **not told** by the app. A hold has no end date and lasts until released. Placing and releasing are both recorded in the audit log with the reason.

**Known gap (G-4):** a hold covers only the account purge. The candidate can still delete an individual CV, permanently. Blocking that in the app would reveal the hold, so whether to do it is a legal decision. A hold also does not extend how long backups last. If specific material must be kept, take a copy as directed by the legal adviser.

## Recommended procedure

| Step | Recommendation | Owner to decide |
|---|---|---|
| Request | In writing, from the legal adviser or data protection lead: who, why, what scope | Who may request |
| Approve | Someone other than the person who places it | Who approves |
| Place | Platform administrator: Admin → Users → Legal hold | — |
| Reason text | A case reference only. No allegations, health or other sensitive detail | — |
| Check | Audit log shows `user.legal_hold_placed`; the purge dry run counts it as held | — |
| CV deletion during a hold (G-4) | Until decided, take a copy when placing the hold | Block it, or accept it |
| Tell the user | Follow legal advice for each case | Default position |
| Review | Every 3 months: is it still needed? | How often |
| Release | In writing, by the same authority. Admin → Users → Release hold | — |

After release, a deletion that is already due goes ahead at the next purge. Check that before releasing.

## Limits in the software

- Any platform administrator can place or release a hold; a second person's approval is not enforced.
- An administrator cannot place a hold on their own account.
- There is no review reminder. Keep a register outside CareerOS.

| Reference | Account id | Requested by | Placed | Next review | Released |
|---|---|---|---|---|---|
| | | | | | |
