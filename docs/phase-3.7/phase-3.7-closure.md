# Phase 3.7: Authentication reliability (closure record)

| | |
|---|---|
| **Status** | **APPROVED and COMPLETE** |
| **Approved** | 2026-12-16, by independent review (ChatGPT) |
| **Approval covers** | the V6 implementation (review package v6) and the real-browser two-tab verification of 2026-12-16 |
| **Approved plan** | `phase-3.7-auth-implementation-plan-v6.md` (this folder). `phase-3.7-auth-implementation-plan.md` is Version 5, superseded, and kept for history. |
| **Branch / base** | `rebuild-v2`, HEAD `7856439` (`78564392920a118dac19d5df55268cde7efeb8e6`) |
| **Committed?** | **No.** The approved work is uncommitted in the working tree; committing needs separate approval. |

The approval doesn't extend to anything listed under "Deferred" or "Remaining limitations" below.

## What was approved
**Backend:**
- refresh-token families with pending, active, rotated and superseded states;
- a repeat window W = 120 s and K = 3 pending tokens;
- a 30-day absolute family lifetime;
- lock order: the user row, then families;
- the password-reset single-use fix;
- migration `e7a99196dc73` (refresh token families).

**Frontend (`frontend/src/lib/session.ts`):**
- one refresh at a time per browser (Web Lock `careeros-auth-refresh`), and one per tab (single flight);
- sign-in takes the same lock;
- the ambiguity quarantine, session epoch, and cross-tab messages (BroadcastChannel with a `storage`-event fallback);
- clean-up and server revocation after a failed `/auth/me`.

**Web Locks are required.**
- **Fails closed without them:** sign-in is refused before any request is sent (`SignInUnavailableError`, with a message for the user), and no refresh request is sent.
- **No `localStorage` coordination:** it was removed in V6, and no claim is made that `localStorage` gives mutual exclusion or ownership.

## Verification at approval
- **Review package v6:**
  - frontend Vitest 81/81, and the cross-tab file 14/14 in 10 repeated runs;
  - `tsc`, ESLint and build clean;
  - backend SQLite 1264 passed, 81 skipped (exactly the PostgreSQL-only tests).
- **PostgreSQL** (`careeros_rebuild_test` at 127.0.0.1:5436 only, guarded):
  - the single concurrency test passed 1/1, and the full suite 81/81;
  - 30 and 449 destructive statements checked, none refused;
  - schema at head `e7a99196dc73`, with 0 differences from the models.
- **Real browser:** all seven scenarios passed. See `evidence/v6-browser-test-report.md`.

## Preserved record
**In this folder:**

| File | Contents |
|---|---|
| `phase-3.7-auth-implementation-plan-v6.md` | the approved plan |
| `evidence/v6-browser-test-report.md` | browser verification: steps, request order, cookie observations, results and limitations |
| `evidence/v6-browser-test-requests.log` | the server request log from the browser test (cookie hashes only; no tokens, passwords or e-mail addresses) |
| `evidence/review-v6-guard-single-test.log`, `evidence/review-v6-guard-full-suite.log` | PostgreSQL guard logs (byte-identical to the package copies) |
| `evidence/browser-test-tools/` | the scratch wrapper and guard scripts used, kept as `.txt` for reference (they need the scratch environment and aren't part of the application) |

**Review package v6** is at `C:\Users\HP\Desktop\phase-3.7-review-package-v6\`, outside the repository and read-only. Packages v1 to v5 are next to it.

| File | SHA-256 |
|---|---|
| `00-README.md` | `d27b7916e78f8fc877e6b0c6124fa466de6ea3b72a86d7d91860b517b8005e35` |
| `01-updated-source.md` | `7a19ac95997853adde2c4885e3e969a98a2a533f138fcc6b1bc674c86b1753ec` |
| `02-new-and-modified-tests.md` | `6c937968136d8ec045301234314e58247c6c99ab7408621b1e24e9541678b07a` |
| `03-diff-vs-HEAD-7856439.diff` | `b267ebf5ec33d8778b92940d8b08a773ce1591c8421bfa72f2142b5e048be2c0` |
| `logs/review-v6-guard-single-test.log` | `0d8e9beaaed902fc3d55204fbb172be7661aa62404a3290a9d050529bae9280c` |
| `logs/review-v6-guard-full-suite.log` | `5af928321815054a2410b9a1048b32bc71a0ae2633b8a6724786c9c11d92bfa2` |

At closure, `session.ts`, `session.test.ts` and `session.crosstab.test.ts` in the working tree matched package v6 exactly.

## Deferred authentication work (not part of Phase 3.7; needs separate approval)
1. Correct the misleading message after a `/auth/me` server error ("Unable to log in. Check your credentials and try again.").
2. Revoke the previous user's sessions when a different user signs in, if that behaviour is approved.
3. Redirect signed-in users away from `/login`.
4. Review keeping the `?next=` destination after logout.
5. Extend real-browser testing to other browsers and to a full browser-process restart.

## Remaining limitations
- **Web Locks exist only in secure contexts.** Production must be served over HTTPS (or localhost in development), or every sign-in is refused. Browsers without Web Locks can't sign in, by design. Current Chrome/Edge, Firefox and Safari support them.
- **Sign-in delays and revocation:** a sign-in can wait behind a refresh for up to the refresh's 90 s deadline. Revocation after a failed `/auth/me` needs the server to answer (3 attempts).
- **Revoked families and old tokens are kept, and grow without bound.** A clean-up job is left to the Phase 3.8 retention work (plan item U4).
- **DPoP-style sender-constrained tokens** are deferred to a later hardening phase.
- **Tests not covered:**
  - cross-tab logic is unit-tested with fakes;
  - the real-browser test covered one Chromium browser, each scenario once;
  - the no-Web-Locks message was tested only in unit tests;
  - there are no `AuthContext` component tests.
- **`careeros_rebuild_dev` is still at `b5d18e6c3a90`,** while the code needs `e7a99196dc73`. It was not migrated; migrating it needs explicit approval.
- **Frontend `npm audit`:** 2 findings, both in ESLint-only dev dependencies.

## Not part of Phase 3.7, but in the same working tree
- `frontend/src/pages/JobsPage.tsx`: the Discover Jobs fix for new users without a profile, made at the user's request (a 404 for profile or CVs is shown as "create your profile first").
- Phase 3.9 (generation reliability): approved work, unchanged by Phase 3.7.
