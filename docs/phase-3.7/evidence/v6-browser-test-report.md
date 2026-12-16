# Phase 3.7 V6: real-browser two-tab verification

- **Run:** 2026-12-16, on the working tree at `rebuild-v2` / HEAD `7856439`, the V6 implementation (review package v6).
- **Result:** all seven required checks passed. No source-code defect was found, and no source code was changed.

## Environment
- **Browser:** the Claude desktop app's built-in browser (Chromium), with two tabs (A and B) in one profile, plus a third tab used only for reading the cookie jar.
- **Backend:** a throwaway SQLite database (created fresh, deleted afterwards) on `127.0.0.1:8765`.
  - It ran through a scratch wrapper (`browser-test-tools/run_server_v6.py.txt`) and an isolation guard (`guard.py.txt`).
  - The guard blocks every PostgreSQL driver in the process, uses its own throwaway JWT key, and leaves AI and email keys unset.
- **Frontend:** the Vite dev server on `127.0.0.1:5180`.
- **Lifetimes:**
  - access tokens 1 minute (set by `guard.py`);
  - refresh cookie `Max-Age=86400` (1 day), the shortest the configuration accepts, because lifetimes are in whole days;
  - absolute family lifetime 1 day.
- **Accounts:** two synthetic accounts, user A (id 1) and user B (id 2), both `@example.com`.
- **Not touched:** `careeros_rebuild_dev`, the test database and the original project.

> **Correction to the report sent on 2026-12-16:** it said access tokens lasted 15 minutes. They lasted 1 minute (set by the scratch guard). This doesn't change any result. Every refresh in the log was started by a page load, a navigation or a sign-in message from the other tab. No API request was rejected because a token expired: the only 401s are the two refresh rejections listed in the log.

## How the evidence was gathered
- **Server request log** (`v6-browser-test-requests.log`): each request is recorded twice, when it arrives (`received`) and when it finishes (`done`). Each record holds:
  - `bearer_sub`, the user id inside the access token sent;
  - `cookie`, an 8-character SHA-256 prefix of the refresh cookie (never the value);
  - `set_cookie`, the same prefix for any new cookie, or `cleared`.

  Times are seconds since the server started.
- **Delays and failures:** the wrapper could hold or fail one chosen response (`control mode` lines in the log).
- **Cookie jar check:** after each scenario, a third tab opened `/api/v1/auth/__scratch_cookie`. This scratch-only path lies under the cookie's path, so the browser sends its real cookie, and the page reports which user and session the cookie belongs to.
- **Browser timing:** in scenarios 3a and 3b, tab A's `performance` timings were compared with the server log. The clocks were aligned to within about 0.05 s.
- **No-reload proof:** in scenarios 4, 5 and 6, a marker was put on tab A's `window` and checked afterwards.

## Results
| # | Check | Result |
|---|---|---|
| 1 | Sign-in and restore | **Pass.** Login → `/auth/me`. After a reload: refresh with the login cookie → new cookie → `/auth/me` as user A. The cookie jar held user A's session. |
| 2 | A refresh already running in tab A finishes before tab B's sign-in | **Pass** (details below). |
| 3a | A refresh requested in tab A while tab B's login is pending | **Pass** (details below). |
| 3b | A refresh requested in tab A while tab B's `/auth/me` is pending | **Pass** (details below). |
| 4 | After a user switch, neither tab keeps the previous user's token, and both show the right user | **Pass** (details below). |
| 5 | A failed `/auth/me` after login cleans up and revokes the session on the server | **Pass** (details below). |
| 6a | Logout reaches the other tab | **Pass** (details below). |
| 6b | `session-ended` reaches the other tab | **Pass** (details below). |
| 7 | The cookie jar holds the right cookie after each scenario | **Pass:** user A / user B / user A / user B / user A after scenarios 1, 2, 3a, 3b and 4. Empty after 5, 6a and 6b. |

**Scenario 2:** the server held tab A's refresh response for 6 s, and tab B's sign-in was clicked about 1 s into that wait.

| Time (s) | Request |
|---|---|
| 59.75 → 65.79 | tab A's refresh |
| **65.82** | tab B's login arrives, sent with the cookie that refresh set |
| 66.00 | `/auth/me` with user B's token |
| 66.02 | tab A refreshes with user B's cookie |

Both tabs then showed user B.

**Scenario 3a:** the server held the login response for 4 s (100.10 → 104.30). Tab A was reloaded at 101.15. Its refresh started at 104.38, after login and `/auth/me` (104.31), and used user A's new cookie.

**Scenario 3b:** the server held `/auth/me` for 5 s (191.50 → 196.52). Tab A was reloaded at 192.39. Its refresh started at 196.58, after `/auth/me` finished, and used user B's new cookie.

**Scenario 4:** tab A held user B and was not reloaded. Tab B then signed in as user A.

| Time (s) | Request |
|---|---|
| 220.29 | tab B's login |
| 220.50 | `/auth/me` as user A |
| 220.52 | tab A refreshes with user A's new cookie |
| 227.61 | tab A's in-app request carries `bearer_sub=1` (user A) |

No request carried user B's token after the switch.

**Scenario 5:** the server failed the `/auth/me` that followed a login with a 500.

| Time (s) | Request |
|---|---|
| 251.32 | login (200) sets a new cookie for user B |
| 251.70 | `/auth/me` → 500 |
| 251.73 | `POST /auth/logout`, sent with that new cookie → 204, cookie cleared |

On the server, family 6 is revoked with reason `logout`. Tab A, not reloaded, showed "Your session has ended".

**Scenario 6:**
- **Logout (6a):** Sign out in tab B. The only request was the logout (204, cookie cleared), and family 7 was revoked as `logout`. Tab A, not reloaded, went to the sign-in page without sending any request.
- **Session ended (6b):** user A's sessions were revoked on the server, then tab B was reloaded. Its refresh got a 401 and the cookie was cleared. Tab A, not reloaded, showed "Your session has ended" without sending any request.

## Observations (not changed, see the deferred list in `../phase-3.7-closure.md`)
- **Misleading message.** After a `/auth/me` server error, the sign-in page shows "Unable to log in. Check your credentials and try again."
- **Old token on login requests.** Login requests carried the tab's previous access token. The login endpoint ignores it.
- **Deferred items seen:**
  - `?next=` is kept after logout;
  - a signed-in tab stays on `/login`;
  - previous sessions stay live after a user switch (user B's families 2 and 4 were not revoked).
- **Backend log:** "email not configured" warnings (expected), the injected 500, and three Windows `ConnectionResetError` tracebacks from closed idle connections. None is a defect.

## Limitations
- **Coverage:** each scenario ran once, in one Chromium-based browser, with both tabs in one profile. Other browsers and a full browser-process restart weren't tested.
- **How refreshes started:** by page loads and sign-in messages, not by a token expiring during the test.
- **Timing:** the before-and-after evidence depends on the clock alignment, about ±0.05 s. The gaps measured were 3 to 4 s.
- **Test-only endpoint:** the cookie-jar check used a test-only server endpoint. It exists only in the scratch wrapper, not in the application.
