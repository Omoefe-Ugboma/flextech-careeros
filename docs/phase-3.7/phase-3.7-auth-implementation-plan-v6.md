# Phase 3.7: Authentication reliability: implementation plan

**Version 6, 2026-12-15. For independent review. Not approved; nothing implemented.**

**Version 6** follows version 5. It is a separate file, `phase-3.7-auth-implementation-plan-v6.md`; version 5 is left unchanged. It applies the version 5 review's corrections and changes nothing else:

1. **Pending-child freshness:**
   - `_pending_children` now selects only the scalar columns it needs (`id`, `created_at`), never ORM objects, so the W = 120 s and K = 3 decisions always use current database values.
   - Sections: 4.2 (sketch and note); tests 10.1 #20 and 10.2 #11; decision register 15 (V6-1).
2. **Approval wording:**
   - the final approval gate now names version 6;
   - the decision register records that V5-1 supersedes V4-4.

   Sections: 15 and the closing line.
3. **Version integrity:** every version 5 decision, parameter, test and scope item is unchanged.

**Version 5** replaced version 4 (same file name). It applies two corrections from the version 4 review and changes nothing else:

1. **Identity-map freshness (blocking):**
   - `start_session` now re-reads the user's credential columns from the database while taking the `FOR SHARE` lock, using a column select that bypasses the SQLAlchemy identity map. It can no longer compare a `User` instance that `authenticate_user` loaded earlier in the same session.
   - The other post-lock reads (the family, the token, and the user in refresh) use `populate_existing=True`.
   - Sections: 4.2, 4.5; tests 10.1 #18, 10.2 #9; decision register 15 (V5-1).
2. **Concurrent account deletion:**
   - If the family or the token no longer exists after the lock, the response is the controlled invalid-session 401 (`session_gone`), never an attribute error and 500.
   - A user missing after the lock is handled the same way, without trying to revoke.
   - Sections: 4.1, 4.2, 4.3 (logout); tests 10.1 #19, 10.2 #10; decision register 15 (V5-2).

**Version 4** replaced version 3. It applies four corrections from the version 3 review and changes nothing else:

1. **`is_revoked` in `_confirm`:** every state transition sets `is_revoked` explicitly (4.2, 8.2, 10.1 #17, 10.2 #7).
2. **Row count of the token revocation:** `_revoke` and the password-reset helper check the number of token rows revoked against the expected count (4.2, 4.3, 10.1 #16, 10.2 #8).
3. **429:** the backend has no rate limiter, so no 429 can be proven to precede refresh processing. Every 429 is now treated as ambiguous and records the quarantine marker (6.2, 6.5, 7.3, 7.8, 10.3 #5, 14 A12, 15 D2).
4. **Concurrent login and password reset:** investigated. Today's code can create a usable refresh token after a reset; a fix is proposed (4.5, 10.1 #18, 10.2 #9, 11.1, 15).

**Version 3** replaced version 2. It applies the five corrections required by the version 2 review and records the decisions taken:

1. **Migration:** existing valid tokens get `absolute_expires_at = migration time + 30 days`, and keep their existing idle expiry (3.6, 8.3, 10.2).
2. **Retry deadline:** an absolute 90-second deadline; each attempt's timeout is `min(15 s, time remaining)`; no attempt starts after the deadline (6.5, 7.3, 7.8, 10.3).
3. **Ambiguous outcomes:** the shared 30-second quarantine marker is recorded only when the server may have processed the request (6.2, 6.5, 7.3, 7.8, 10.3).
4. **Login redirect:** `next` is parsed against the application's own origin, with strict rejections (7.9, 10.3).
5. **Transaction ownership:** helpers never commit; each outer operation commits once or rolls back completely (3.7, 4.1, 4.2, 4.3, 10.1, 10.2).

Decision register: section 15. U1 is decided (13).

How this document was prepared: by reading the code only. No source, configuration or `.env` file was changed. No dependency was installed. No migration was run, and neither database was touched. Nothing was staged or committed. No credential was read.

- **Repository state:** branch `rebuild-v2`, HEAD `78564392920a118dac19d5df55268cde7efeb8e6`.
- **Phase 3.9:** approved, still unstaged and uncommitted.

**Parameters already set by the review:**
- random, distinct pending successor tokens, confirmed on first use;
- repeat window **W = 120 s**;
- at most **K = 3** pending successors per active token;
- absolute session lifetime **30 days**;
- DPoP / sender-constrained tokens deferred.

## Contents
1. Current state
2. Goals and non-goals
3. Refresh-token family design
4. Server protocol (with code sketch)
5. Concurrent refresh handling
6. Lost responses, abandoned requests and the delayed `Set-Cookie` race
7. Frontend design (with code sketch)
8. Database migration and rollback
9. Security considerations and remaining limitations
10. Tests
11. Files to modify and dependencies to install
12. Order of work
13. Design questions (U1 decided; open questions)
14. Assumptions
15. Decision register

---

## 1. Current state (read from the code)

| Area | Today | Problem |
|---|---|---|
| `refresh_tokens` (`backend/app/models/refresh_token.py`) | `id`, `user_id` (CASCADE), `token_hash` (SHA-256, unique), `expires_at`, `is_revoked`, `created_at` | No family, parent or state, so a reuse can't be detected |
| `rotate_refresh_token` (`backend/app/services/auth/refresh.py`) | Locks the presented row `FOR UPDATE`, revokes it, issues a replacement with a new 7-day expiry, in one transaction | A second presentation of the same token (another tab, a retry after a lost response, or a thief) gets 401. Reuse revokes nothing else. The 7-day expiry restarts on every refresh, so a session never ends |
| `POST /api/v1/auth/refresh` (`backend/app/api/auth.py:368`) | Any failure: 401 and the cookie deleted | Concurrent tabs and lost responses sign the user out |
| `POST /api/v1/auth/logout` (`auth.py:416`) | Revokes the presented token if it is still valid; deletes the cookie | Other valid tokens of the same session would survive (once pending successors exist) |
| Password reset (`backend/app/services/auth/password_reset.py:162`) | Sets `is_revoked` on all of the user's tokens | Must also revoke families |
| Refresh user check | `is_active` only | `is_verified` not checked (open item from Milestone 1) |
| Cookie | `refresh_token`, HttpOnly, `SameSite=Lax`, `Secure` from `COOKIE_SECURE` (default false), path `/api/v1/auth`, max-age 7 days | Unchanged; `COOKIE_SECURE=true` is a deployment requirement |
| CORS | `allow_credentials=True`, explicit origins | Unchanged |
| Access token | JWT, 15 minutes, held in memory (`frontend/src/lib/api.ts` default header) | Can't be revoked before it expires (unchanged; see D4) |
| Frontend (`frontend/src/context/AuthContext.tsx`) | One refresh on page load (single flight within the tab). No 401 handling, no retry, no cross-tab coordination | The session ends 15 minutes after load; tabs refresh at the same time on load |
| Migrations | Head `e6505354ac56`; development database at `b5d18e6c3a90` | New revision goes on `e6505354ac56`. The development database is not upgraded |
| Tests | `test_auth_refresh.py` (12), `test_auth_api.py` (45), `test_password_reset.py` (11), plus login and token tests; `test_processing_postgres.py` compares models with migrations | Tests asserting "second use = 401" change meaning |

---

## 2. Goals and non-goals

**Goals**
1. Several tabs, or a retry after a lost response, don't sign the user out in normal operation.
2. Every refresh returns a **new random token**. The server never gives the same token to two requests.
3. Presenting a rotated or superseded token is evidence of a second holder, and it revokes the whole session (family).
4. Sessions end: after 7 days idle (unchanged) and after 30 days in all cases (new).
5. Logout and password reset leave no usable refresh token in the session.
6. The frontend refreshes when the access token expires, retries the request once, and coordinates refresh, logout and login across tabs.

**Non-goals (stated, not hidden)**
- Telling the legitimate holder from a thief: when reuse is detected, both are signed out.
- Revoking access tokens already issued, which last up to 15 minutes (D4).
- Protection against malware or XSS running inside the victim's browser.
- A guarantee that a legitimate user is never signed out by a race (section 6.6 lists the cases).
- Sender-constrained tokens (deferred).

---

## 3. Refresh-token family design

### 3.1 Families and token states

A **family** is one sign-in session, created by login. Each refresh token belongs to exactly one family and records its parent.

| State | Meaning | Becomes |
|---|---|---|
| `active` | The confirmed current token of the family; at most one per family. The login token starts here | `rotated` when one of its children is confirmed |
| `pending` | Issued in a refresh response; not yet presented | `active` when first presented; `superseded` when a sibling is confirmed first |
| `rotated` | A former active token whose child has been confirmed | (final) |
| `superseded` | A pending token whose sibling was confirmed first | (final) |

Presenting a `rotated` or `superseded` token is **reuse**: the family is revoked.

### 3.2 Random, distinct pending successors

Every refresh that issues a token creates a **new random value** (`secrets.token_urlsafe(64)`). Only its SHA-256 hash is stored. If two requests present the same active token, each gets a **different** successor. This is the correction to the earlier rejected design. The server never hands the same secret to two parties, so after a thief's first refresh, the thief and the victim hold different tokens. The second of them to refresh again presents a token that has become superseded or rotated, and is detected.

### 3.3 Confirmation and supersession

- A pending token becomes `active` the first time it is presented. This proves the browser received it.
- In the same transaction:
  - its parent becomes `rotated`;
  - every other pending child of that parent becomes `superseded`.
- From then on, only the confirmed lineage is valid.

### 3.4 The 120-second repeat window (W)

An active token may be presented again while it has pending children: a concurrent tab, or a retry after a lost response. Within W of its **oldest** pending child, the server issues another distinct sibling. If the active token is presented again more than W after a still-unconfirmed child was issued, the server treats it as reuse (`reuse_stale_parent`) and revokes the family.

Why W exists:
- **Retries:** it gives legitimate retries time to succeed.
- **Detection:** it bounds how long a stolen copy of the parent can obtain siblings unnoticed.

### 3.5 At most three pending successors (K)

An active token has at most K = 3 pending children. When K is reached, a further presentation within W gets **200 with a new access token and no `Set-Cookie`**. Nothing is issued. The browser's current cookie, whichever of P, C1, C2 or C3 it holds, stays valid. This bounds the family to **1 + K valid refresh tokens**. Reaching K is never an error, so the client has no special case to handle.

### 3.6 The 30-day absolute lifetime

Each family records `absolute_expires_at`:
- **Sessions created by login after the change:** `created_at + 30 days`.
- **Sessions migrated from existing valid tokens:** `migration time + 30 days`. Their tokens' existing idle expiry is kept (section 8.3), so the change shortens no existing session.

Each issued token's idle expiry is the earlier of now + 7 days and the family's absolute expiry. Once the absolute expiry passes, every refresh in the family is refused and the user signs in again. This ends the current "slides forever" behaviour.

### 3.7 Reuse detection and revocation

| Reason | Trigger |
|---|---|
| `reuse_rotated` | A rotated token is presented |
| `reuse_superseded` | A superseded token is presented |
| `reuse_stale_parent` | The active token is presented again more than W after a still-pending child was issued |

Revocation is part of the refresh's single transaction:
- the family gets `revoked_at` and `revoked_reason`;
- every token in it gets `is_revoked = true`;
- the refresh operation then commits once and answers 401 with the cookie deleted.

If either update fails, or changes an unexpected number of rows, the whole operation rolls back. Nothing is half-revoked (4.2).

The log records IDs, the reason and a time bucket only. Every later presentation of any token in that family is refused.

Other revocation reasons:
- `logout`;
- `password_reset`;
- `user_inactive` (D3);
- `migrated`, for tokens already invalid when the migration runs.

### 3.8 Locking and the mandatory re-read

- The **family row** is the lock. Every refresh, logout and password reset locks the family with `SELECT … FOR UPDATE` before reading or changing any of its tokens. No path locks a token row first.
- The token lookup by hash is done **before** the lock, only to find the family. **After the lock is held, the token row is read again**, and every decision uses that second read.
- On PostgreSQL (READ COMMITTED, the default), each statement sees all data committed before it began. A confirmation, revocation or logout committed by another request while this one waited for the lock is therefore seen by the re-read.
- Password reset locks all of a user's families in ascending ID order, so it can't deadlock with a refresh.
- The refresh transaction sets `SET LOCAL lock_timeout = '5s'`. If the lock isn't obtained in time, the request fails with **503 and the body code `refresh_busy`**. Nothing is changed, no `Set-Cookie` is sent and the cookie is not deleted. The code tells the client that the server did not process the request (7.3). A 503 without that code, for example from a proxy, gets no such guarantee.
- **SQLite** ignores `FOR UPDATE` but serialises writers. Concurrency is proven on PostgreSQL, the production database.

### 3.9 Lifecycle at a glance

```
login --> F(new), P active
refresh(P)            -> C1 pending            (P stays active)
refresh(P) again <W   -> C2 pending            (sibling, distinct)
refresh(C2)           -> C2 active, P rotated, C1 superseded, D1 pending
refresh(C1)           -> REUSE: F revoked, all tokens refused, 401
logout / password reset -> F revoked
now >= F.absolute_expires_at -> 401 for every token of F
```

---

## 4. Server protocol

### 4.1 Refresh decision order

```
 1  cookie missing                                      -> 401, delete cookie
 2  t0 = token by hash (no lock); not found             -> 401, delete cookie; nothing revoked
 3  family = SELECT ... FOR UPDATE (lock_timeout 5 s)   -> lock timeout: ROLLBACK; 503 code refresh_busy
                                                           (definitive: nothing changed, no Set-Cookie)
 4  t = token re-read by id (after the lock)
 4a family or t no longer exists (concurrent account    -> 401, delete cookie (session_gone); nothing revoked,
    deletion cascaded between steps 2 and 3)               nothing written; never an attribute error / 500
 5  family revoked, or past absolute expiry             -> 401, delete cookie
 6  user missing                                        -> 401, delete cookie (session_gone); no revoke attempted
    user inactive or unverified (D3)                    -> revoke family (user_inactive), 401
 7  t past its idle expiry                              -> 401, delete cookie; family NOT revoked (D8)
 8  t rotated -> REUSE reuse_rotated;  t superseded -> REUSE reuse_superseded
 9  t pending -> confirm: t active; parent rotated; t's pending siblings superseded
10  pending children of t: oldest older than W          -> REUSE reuse_stale_parent (U1, decided)
                           K or more                     -> 200 access token, no Set-Cookie
11  issue child: random, pending, expires min(now + 7 d, family absolute expiry)
12  access token; COMMIT (once); 200 + Set-Cookie (max-age = seconds to the child's expiry)

REVOKE (steps 6, 8, 10): the family and token updates are made in this same transaction, then
     the operation COMMITS ONCE and answers 401 + delete cookie.
Any unexpected state, a row count other than expected, or any database error at any step:
     ROLLBACK of the whole operation (nothing confirmed, revoked or issued); 500, generic body.
```

Every refusal returns the same 401 body ("Refresh token is missing or invalid."). Which rule fired is written only to the log.

**Transaction ownership:**
- No helper (`_confirm`, `_revoke`, `_issue_child`, `revoke_user_sessions`) commits or rolls back. Helpers only execute statements and check row counts.
- The outer operation (`refresh_session`, `end_session`, `start_session`, or the existing password-reset function) owns the transaction: it commits exactly once at the end, or rolls back everything.
- The reuse warning is logged **after** the commit, so the log never reports a revocation that was rolled back.

### 4.2 Code sketch: `backend/app/services/auth/refresh.py`

Illustrative only. Names may change; the behaviour is what is under review.

```python
class RefreshOutcome(NamedTuple):
    access_token: str
    new_refresh_token: str | None      # None: K reached, send no Set-Cookie
    refresh_expires_at: datetime | None

class RefreshRejected(Exception):      # -> 401 + delete cookie
    def __init__(self, reason: str): self.reason = reason

class RefreshBusy(Exception):          # -> 503 code refresh_busy, no cookie change
    pass

class SessionStateError(Exception):    # unexpected state or row count -> rollback, 500
    pass

class _Revoked(NamedTuple):            # internal: the decision was "revoke"
    reason: str
    log_fields: dict

def refresh_session(db: Session, raw_token: str) -> RefreshOutcome:
    """The only place in the refresh path that commits or rolls back."""
    now = utc_now()
    try:
        decision = _decide(db, raw_token, now)     # executes statements, never commits
        db.commit()                                # exactly once
    except RefreshRejected:
        db.rollback()                              # nothing was written
        raise
    except OperationalError as exc:
        db.rollback()
        if _is_lock_timeout(exc):                  # SQLSTATE 55P03
            raise RefreshBusy() from None
        raise
    except Exception:
        db.rollback()                              # includes SessionStateError
        raise

    if isinstance(decision, _Revoked):             # committed above; log only now
        logger.warning("Refresh session revoked", extra=decision.log_fields)
        raise RefreshRejected(decision.reason)
    return decision

def _decide(db, raw_token, now) -> RefreshOutcome | _Revoked:
    found = db.execute(
        select(RefreshToken.id, RefreshToken.family_id)
        .where(RefreshToken.token_hash == hash_refresh_token(raw_token))
    ).first()
    if found is None:
        raise RefreshRejected("not_found")

    _set_lock_timeout(db)                          # PostgreSQL only
    family = db.scalar(
        select(RefreshTokenFamily)
        .where(RefreshTokenFamily.id == found.family_id)
        .with_for_update()
        .execution_options(populate_existing=True)  # never a stale identity-mapped copy
    )
    if family is None:                              # deleted (user deletion cascaded) after step 2
        raise RefreshRejected("session_gone")
    token = db.get(RefreshToken, found.id, populate_existing=True)   # RE-READ after the lock
    if token is None:
        raise RefreshRejected("session_gone")

    if family.revoked_at is not None or now >= family.absolute_expires_at:
        raise RefreshRejected("family_ended")
    user = db.get(User, family.user_id, populate_existing=True)
    if user is None:                                # nothing left to revoke; don't call _revoke
        raise RefreshRejected("session_gone")
    if not user.is_active or not user.is_verified:
        return _revoke(db, family, "user_inactive", token, now)
    if now >= token.expires_at:
        raise RefreshRejected("idle_expired")
    if token.state in ("rotated", "superseded"):
        return _revoke(db, family, f"reuse_{token.state}", token, now)

    if token.state == "pending":
        _confirm(db, token, now)        # token active, parent rotated, siblings superseded

    pending = _pending_children(db, token.id)               # fresh rows, oldest first
    if pending and (now - pending[0].created_at).total_seconds() > settings.REFRESH_REPEAT_WINDOW_SECONDS:
        return _revoke(db, family, "reuse_stale_parent", token, now)

    access = create_access_token(user.id)
    if len(pending) >= settings.REFRESH_MAX_PENDING:
        return RefreshOutcome(access, None, None)

    raw_child, child = _issue_child(db, family, token, now)
    return RefreshOutcome(access, raw_child, child.expires_at)

def _pending_children(db, parent_id) -> list[Row]:
    """(id, created_at) of the parent's pending children, oldest first.
    Scalar columns only: never ORM objects, so never a stale identity-mapped copy."""
    return db.execute(
        select(RefreshToken.id, RefreshToken.created_at)
        .where(RefreshToken.parent_id == parent_id, RefreshToken.state == "pending")
        .order_by(RefreshToken.created_at, RefreshToken.id)
    ).all()

def _revoke(db, family, reason, token, now) -> _Revoked:
    """Statements only; the caller commits."""
    changed = db.execute(
        update(RefreshTokenFamily)
        .where(RefreshTokenFamily.id == family.id, RefreshTokenFamily.revoked_at.is_(None))
        .values(revoked_at=now, revoked_reason=reason)
    ).rowcount
    if changed != 1:
        raise SessionStateError()
    # Tokens are only ever added to a family while its lock is held, and the lock
    # is held now, so this count can't change before the UPDATE below.
    expected = db.scalar(
        select(func.count()).select_from(RefreshToken)
        .where(RefreshToken.family_id == family.id)
    )
    revoked = db.execute(
        update(RefreshToken).where(RefreshToken.family_id == family.id)
        .values(is_revoked=True)
    ).rowcount
    if revoked != expected:          # every token of the family, already revoked or not
        raise SessionStateError()    # outer operation rolls back family AND token updates
    return _Revoked(reason, {"user_id": family.user_id, "family_id": family.id,
                             "token_id": token.id, "reason": reason,
                             "interval_bucket": _interval_bucket(token, now)})
```

- `_confirm` runs three updates. Each is guarded by the expected current state, and **each sets `is_revoked` explicitly**, so `is_revoked` always agrees with `state`:

  | Update | Guard (WHERE) | Sets | Row count |
  |---|---|---|---|
  | The presented token | `id = token.id AND state = 'pending'` | `state = 'active'`, `confirmed_at = now`, **`is_revoked = false`** | exactly 1 |
  | Its parent | `id = token.parent_id AND state = 'active'` | `state = 'rotated'`, `rotated_at = now`, **`is_revoked = true`** | exactly 1 |
  | Its pending siblings | `parent_id = token.parent_id AND state = 'pending' AND id <> token.id` | `state = 'superseded'`, `superseded_at = now`, **`is_revoked = true`** | equal to the number of pending siblings, counted under the lock before the update |

  ```python
  def _confirm(db, token, now) -> None:
      # Statements only; the caller commits.
      siblings = db.scalar(select(func.count()).select_from(RefreshToken).where(
          RefreshToken.parent_id == token.parent_id, RefreshToken.state == "pending",
          RefreshToken.id != token.id))
      _expect(1, db.execute(update(RefreshToken)
          .where(RefreshToken.id == token.id, RefreshToken.state == "pending")
          .values(state="active", confirmed_at=now, is_revoked=False)).rowcount)
      _expect(1, db.execute(update(RefreshToken)
          .where(RefreshToken.id == token.parent_id, RefreshToken.state == "active")
          .values(state="rotated", rotated_at=now, is_revoked=True)).rowcount)
      _expect(siblings, db.execute(update(RefreshToken)
          .where(RefreshToken.parent_id == token.parent_id, RefreshToken.state == "pending",
                 RefreshToken.id != token.id)
          .values(state="superseded", superseded_at=now, is_revoked=True)).rowcount)

  def _expect(expected: int, actual: int) -> None:
      if actual != expected:
          raise SessionStateError()
  ```

  A mismatch raises `SessionStateError`, and the outer operation rolls back everything. The partial unique index (one active token per family) is a second safeguard.
- A newly issued child is inserted with `state = 'pending'` and **`is_revoked = false`**. A pending token must be usable to be confirmed. During a downgrade, pending tokens are revoked first (8.4).
- **Invariant**, checked by tests after every operation: `is_revoked = false` if and only if the token is `active` or `pending` **and** its family is not revoked. Rotated and superseded tokens, and every token of a revoked family, always have `is_revoked = true`.
- `_issue_child` only inserts and flushes.
- No helper logs a token, a hash or a cookie value.
- **Pending children are read as columns (version 6):**
  - **The risk with ORM objects:** `select(RefreshToken)` returns ORM objects. When this session's identity map already holds one of those rows (for example a child loaded earlier in the same session), SQLAlchemy returns the existing object **without overwriting its attributes**. A `pending` state or `created_at` changed by another transaction since then would be ignored. The SQL `WHERE state = 'pending'` filter runs in the database, but the attributes the decision uses would still come from the stale object.
  - **What `_pending_children` does instead:** it selects only `id` and `created_at`. A column select produces plain `Row` tuples built from the values this statement just read. The identity map is neither consulted nor updated, so the W and K decisions use exactly what the database returned at that moment.
  - **Why those values are current:**
    - the query runs **after** the family lock is held (4.1 step 3), so no other transaction can add, confirm or supersede a child of this family until this transaction ends (every such change takes the same lock);
    - under READ COMMITTED the statement sees every commit made before it started;
    - it also sees this transaction's own earlier changes (for example a just-completed `_confirm`).
  - `populate_existing=True` would also work. Columns were chosen because the decision needs only two values, and the sketch then has no ORM objects whose freshness depends on an option being remembered.
- **Concurrent account deletion:**
  - **Why the family can vanish:** `refresh_token_families.user_id` and `refresh_tokens.family_id` are `ON DELETE CASCADE`. A user deletion that **commits between step 2** (the unlocked lookup) **and step 3** (the lock) removes the family and its tokens. The locked select then returns nothing, and so does the token re-read.
  - **Handling:** both cases, and a user missing after the lock, raise `RefreshRejected("session_gone")`: the generic 401, cookie deleted, nothing written, the reason logged at info level with IDs only.
  - **Once the lock is held**, a deletion of the user can't remove the family before this transaction ends: the cascade's delete of the family row waits for the lock. Under READ COMMITTED this transaction does not see the uncommitted deletion, and the deletion completes after the commit.
  - **No `_revoke` call is made for a missing family or user.** Its row-count check would otherwise turn a deleted session into `SessionStateError` and a 500.

### 4.3 Code sketch: `backend/app/api/auth.py`

```python
@router.post("/refresh", response_model=TokenResponse)
def refresh_access_token(request: Request, response: Response, db: Session = Depends(get_db)):
    raw = request.cookies.get("refresh_token")
    if not raw:
        _clear_cookie(response); raise _unauthorized()
    try:
        outcome = refresh_session(db, raw)
    except RefreshRejected:
        _clear_cookie(response); raise _unauthorized()
    except RefreshBusy:
        # Definitive: the server did not process the request.
        raise AppError(503, "Please try again.", code="refresh_busy",
                       headers={"Retry-After": "1"})
    except SessionStateError:
        raise HTTPException(500, "Could not refresh the session.")   # rolled back; type logged only
    if outcome.new_refresh_token is not None:
        _set_cookie(response, outcome.new_refresh_token, outcome.refresh_expires_at)
    return TokenResponse(access_token=outcome.access_token)
```

(`AppError` stands for the project's existing error type that produces `{"detail", "code"}`; the exact constructor follows `app/core/errors.py`.)

- **Login** calls `start_session(db, user_id, verified_hash)` after Argon2 verification: it re-checks the credentials under `FOR SHARE`, creates the family and its active token, then commits once (4.5).
- **Logout** calls `end_session(db, raw)`: it looks up the token; if found, it locks the family (`populate_existing=True`) and revokes it (`logout`) whatever the token's state, then commits once. If the family no longer exists after the lock (concurrent account deletion), there is nothing to revoke: the result is the same 204. It always returns 204 and deletes the cookie. A database failure rolls back and returns 500; the cookie is still deleted.
- **Password reset:** the existing reset function calls `revoke_user_sessions(db, user.id, "password_reset")` and still commits once, as today. The helper:
  - locks all the user's unrevoked families in ascending ID order;
  - revokes each family and its tokens;
  - checks every row count, including, for each family, that the number of token rows revoked equals the number of tokens in that family (the same check as `_revoke`);
  - never commits.
  
  The new password, the used reset token, the other reset tokens and **all** family revocations are therefore committed together, or not at all.
- `_set_cookie` and `_clear_cookie` keep today's attributes, so there is one place that sets them.

### 4.4 Settings (validated at startup)

| Setting | Default | Check |
|---|---|---|
| `REFRESH_REPEAT_WINDOW_SECONDS` (W) | 120 | > 0. Documented to exceed the client's absolute retry deadline (90 s, see 7.3) |
| `REFRESH_MAX_PENDING` (K) | 3 | 1 to 10 |
| `REFRESH_FAMILY_MAX_DAYS` | 30 | ≥ `REFRESH_TOKEN_EXPIRE_DAYS` |
| `REFRESH_LOCK_TIMEOUT_SECONDS` | 5 | > 0 and below the client's attempt timeout (15 s) |

### 4.5 Concurrent login and password reset (investigated for version 4)

**Existing behaviour (today's code, read-only investigation):**

| Step | Login (`authenticate_user` in `services/auth/login.py`, then `create_refresh_token` in `api/auth.py`) | Password reset (`reset_user_password` in `services/auth/password_reset.py`) |
|---|---|---|
| 1 | Reads the user row **without a lock** | Finds the reset token, then **locks the user row** (`FOR UPDATE`) |
| 2 | `verify_password` against the hash it read (Argon2: deliberately slow, tens to hundreds of milliseconds) | Locks and validates the reset token; sets the new hash |
| 3 | Inserts a new refresh token and **commits**, in a separate transaction | Marks reset tokens used; sets `is_revoked` on **existing** refresh tokens; **commits** |

**The race exists today.** A login that read and verified the old password before the reset committed, but inserted its refresh token after, ends up with a valid refresh token although the password has changed:
- the reset's revocation only reached tokens that existed when it ran;
- the login's insert doesn't conflict with anything the reset locked.

The access token from that login is also valid for up to 15 minutes (D4). The window is short (Argon2 time plus a round trip), but an attacker who knows the old password can try to hit it while the owner is resetting.

**Proposed correction:** login creates its family in one transaction that re-checks the credentials under a shared lock on the user row.

```python
def start_session(db: Session, user_id: int, verified_hash: str) -> tuple[str, str]:
    """Called after verify_password succeeded against verified_hash.
    Commits once; raises InvalidCredentialsError if the password changed meanwhile."""
    try:
        # Column select: returns fresh database values, never the User instance that
        # authenticate_user() may already have loaded into this session's identity map.
        current = db.execute(
            select(User.hashed_password, User.is_active, User.is_verified)
            .where(User.id == user_id)
            .with_for_update(read=True)                          # FOR SHARE
        ).first()
        if (current is None or current.hashed_password != verified_hash
                or not current.is_active or not current.is_verified):
            raise InvalidCredentialsError()
        family, raw = _create_family(db, user_id, utc_now())    # statements only
        access = create_access_token(user_id)
        db.commit()
        return access, raw
    except Exception:
        db.rollback()
        raise
```

- `authenticate_user` returns the hash it verified. The slow Argon2 check stays **outside** any lock.
- **Identity-map freshness (version 5):**
  - `authenticate_user` and `start_session` run in the **same** request session, so `authenticate_user` has already loaded the `User` instance into that session's identity map.
  - A `select(User)` in `start_session` could return that same instance **without refreshing its attributes**. It would then compare the hash loaded before the reset and wrongly create a session.
  - `start_session` therefore selects the needed **columns** (`hashed_password`, `is_active`, `is_verified`) while taking the lock. A column select always returns the values read by that statement and never consults the identity map.
  - The equivalent alternative is `select(User)….execution_options(populate_existing=True)`. The column select is preferred because it also leaves the earlier `User` instance untouched.
  - A missing row (the user was deleted meanwhile) is refused like a changed password.
- `start_session` takes `FOR SHARE` on the user row, re-reads `hashed_password`, and requires it to be **exactly** the hash that was verified. It also re-checks `is_active` and `is_verified`. Only then does it create the family, and it commits once.
- A changed hash gives the same 401 "Invalid email or password." as a wrong password, so there is no oracle.

**Transaction and concurrency implications (stated, not hidden):**

| Interleaving | Result |
|---|---|
| The reset commits before the login's `FOR SHARE` | The login re-reads the **new** hash, which differs, and is refused. No family is created |
| The reset holds `FOR UPDATE` when the login asks for `FOR SHARE` | The login waits until the reset commits, then sees the new hash and is refused. Today the reset computes the new Argon2 hash **after** taking the user lock (`password_reset.py`, `hash_password` after the `FOR UPDATE`), so the login could wait for one hash. **The plan moves `hash_password(new_password)` before the lock**, which changes nothing else in the reset, so the wait is only the reset's short write |
| The login holds `FOR SHARE` when the reset asks for `FOR UPDATE` | The reset waits until the login commits (milliseconds: one insert). The reset then reads the families **after** obtaining its lock (READ COMMITTED, statement-level), so it sees and revokes the family the login just created |
| Two logins for the same user | `FOR SHARE` locks don't conflict with each other; logins never block each other |
| Login vs refresh | Refresh never locks the user row (it locks only its family), and login locks only the user row and inserts a new family. They never wait on each other |
| Reset vs refresh | Reset: user `FOR UPDATE`, then families `FOR UPDATE` in ID order. Refresh: its family only. No cycle, so no deadlock |

- **Lock order rule (added to 3.8):** user row before family rows, always. No path locks a family and then the user row. Refresh reads the user row without a lock (D3 check); the reset's revocation of that family, ordered by the family lock, covers that case.
- **Cost:** one extra indexed `SELECT … FOR SHARE` per login. The lock is held for the login's insert-and-commit only.
- **SQLite:** `FOR SHARE` is ignored; SQLite serialises writers. The hash re-check still refuses a login that resumes after a committed reset (the sequential test in 10.1 #18). True concurrency is tested on PostgreSQL (10.2 #9).
- **Alternatives considered, not proposed:**
  - A **credential version** column on `users`, copied into each family at login and compared on every refresh. It would detect the stale family at its first refresh instead of preventing it, and needs a schema change to `users`. The login's access token would still be issued.
  - Locking the user row `FOR UPDATE` during login: would serialise all logins of a user for no benefit over `FOR SHARE`.
- **Remaining limit:** an access token issued to a login that **completed before** the reset stays valid for up to 15 minutes (D4, unchanged).

---

## 5. Concurrent refresh handling

### 5.1 Prevented on the client
- **Within a tab:** one shared refresh promise (single flight).
- **Across tabs:** a Web Lock (`navigator.locks.request("careeros-auth-refresh", …)`).
  - The lock is held for the whole refresh, including retries.
  - Session restore on page load uses the same lock.
  - With the lock, one browser's refreshes are strictly serial. Each presents the cookie left by the previous one, so siblings normally never arise.
- **Fallback without Web Locks:** single flight within each tab only. The Web Locks API needs a secure context; `localhost` and HTTPS both qualify.

### 5.2 Absorbed on the server
N concurrent presentations of one active token within W get min(N, K) distinct pending children. Any further presentations get an access token only. Nobody is signed out. The first child presented is confirmed and the others are superseded.

### 5.3 Sequence without Web Locks
```
t    Tab A          Tab B          Server (family lock)                     jar
0    refresh(P)     refresh(P)                                              P
.1                                 A: P active, none pending -> C1*         P
.2                                 B: P active, 1 pending (<W,<K) -> C2*    P
.3   200, Set C1                                                            C1
.4                  200, Set C2                                             C2
900  refresh(C2)                   confirm C2; P rotated; C1 superseded;
                                   issue D1*                                D1
```
If the responses arrive in the other order, the jar holds C1, which is equally valid. Neither child has been confirmed yet.

---

## 6. Lost responses, abandoned requests and the delayed `Set-Cookie` race

### 6.1 Lost response
```
t    Browser                     Server                                    jar
0    refresh(P)                  P active -> C1*   (response lost)         P
1    network error
2    retry refresh(P)            P active, 1 pending, 2 s < W -> C2*        P
2.2  200, Set C2                                                           C2
later refresh(C2)                confirm C2; C1 superseded                 ...
```
P stays valid while no child has been confirmed. The client's retries end by an absolute 90-second deadline, inside W.

### 6.2 Abandoned request
The client aborts an attempt after its 15 s timeout. **This plan does not assume an abort stops the browser from applying that response's `Set-Cookie`:**
- Under the Fetch standard, cookies are processed when the response headers arrive, before script sees the response. An abort after that point can't undo them.
- What happens when the abort comes before the headers depends on the browser. It will be measured in the browser check (10.4) and reported, but the design doesn't rely on the result.

An abandoned attempt is therefore treated as **"outcome unknown; this response may still be applied later"**.

**Classification of refresh outcomes (client):**

| Outcome | Could the server have changed the family? | Quarantine marker |
|---|---|---|
| 200 | Yes, and the result arrived | No |
| Timeout (attempt aborted by the client) | Yes, unknown | **Record** |
| Network failure with no response (connection reset, DNS or TLS error, offline mid-request) | Yes, unknown: the request may have reached the server | **Record** |
| 5xx other than the definitive 503 below (including 500, 502 and 504 from a proxy) | Yes, unknown | **Record** |
| 429 | **Can't be established** (see below): the backend has no rate limiter, so any 429 comes from infrastructure outside the application, whose ordering relative to the refresh logic is not verified | **Record** |
| 503 with body code `refresh_busy` | No: the lock was never obtained and the transaction rolled back | No |
| 401 | Session ended; any revocation is already final | No (the session ends) |
| 403 | No | No |

**Where a 429 can come from (investigated for version 4):**
- **Application:** no rate-limiting middleware, dependency or library is installed or configured. No code raises 429. `app/core/errors.py` only maps the status code 429 to the error code `rate_limited`, for responses that pass through it; nothing in the refresh route produces one.
- **Any 429 a browser receives must therefore come from outside the application:** a reverse proxy, load balancer, CDN or platform limiter. Whether it rejects before the request reaches the application can't be verified from this repository, and may differ by deployment.

**Consequence:** every 429 is treated as **ambiguous**. It records the quarantine marker and is retried within the deadline.

If an application-level limiter is added later, it can make its own 429s definitive. It would have to run before the route handler and the database session, and mark its responses with a code, for example `{"code": "rate_limited"}` together with a header the client checks. Its tests would have to prove that a limited request reaches neither `refresh_session` nor the database. A 429 without that marking would stay ambiguous. This is noted for the future; it is not part of 3.7.

"Record" means writing the shared marker `careeros.auth.ambiguousAt = Date.now()` to `localStorage` (a timestamp only, not secret).

### 6.3 The delayed `Set-Cookie` race
```
t    Browser                          Server                            jar
0    R1 refresh(P)                    -> C1*   (response delayed)       P
15   R1 abandoned (timeout)
16   R2 refresh(P)                    -> C2*                            P
16.2 200, Set C2                                                        C2
20   R3 refresh(C2) (new tab)         confirm C2; C1 superseded -> D1*  D1
25   R1's response arrives; browser applies Set C1                      C1  (superseded)
later refresh(C1)                     REUSE reuse_superseded -> revoke, 401
```

### 6.4 Can it be prevented? No: it can be narrowed
1. **Abort is not reliable** (6.2).
2. **Cookie order can't be enforced.** Browsers apply `Set-Cookie` in arrival order, with no version or compare-and-set. The server can't stop an older value overwriting a newer one.
3. **The server can't tell a late cookie from theft.** A superseded token presented by the legitimate browser looks exactly like one presented by a thief.

Server-side options considered:

| Option | Effect | Verdict |
|---|---|---|
| Accept a superseded token within a grace period | Re-creates parallel lineages; a thief who refreshed a stolen parent before the victim keeps a working lineage | Rejected |
| Delay the supersession of recent siblings | Same weakness | Rejected |
| Give a superseded presenter the active token's successor | Hands the session to whoever holds any sibling | Rejected |
| Refuse a recent superseded token without revoking the family | The browser loses its session anyway (it only holds the superseded cookie); a thief wouldn't trigger revocation | Rejected |
| A different cookie name per generation, so a late cookie can't overwrite a newer one | Works in principle, but multiplies cookies, needs cleanup, meets per-host cookie limits and complicates logout | Not proposed; noted for future review |
| **Bound the server's response time** (`lock_timeout` 5 s; no slow work in refresh) | Narrows how long after a request a `Set-Cookie` can still be sent | **Adopted** |
| **Decide only on state re-read after the lock** (3.8) | The race can only cause a fail-closed sign-out, never a wrong acceptance | **Adopted** |

### 6.5 Client measures that narrow the window
1. The Web Lock is held across every attempt and retry, so no other tab of the browser confirms a sibling while this browser's attempt is still being retried.
2. Each attempt's timeout is `min(15 s, time left before the absolute 90-second deadline)`. 15 s is above the server's 5 s lock timeout plus normal latency. No attempt starts after the deadline (7.3).
3. **30-second recovery delay (quarantine, D2).**
   - After any **ambiguous** outcome (6.2: a timeout, a network failure without a response, a 429, or a non-definitive 5xx), the client stores `ambiguousAt` in `localStorage`, under a non-secret key holding a timestamp only.
   - Definitive outcomes record nothing: 200, 401, 403 and the 503 `refresh_busy`. A 429 is **not** definitive (6.2) and records the marker.
   - Before every attempt, inside the lock, any tab first waits until `ambiguousAt + 30 s`. This includes the next attempt in the same refresh and the next refresh in another tab.
   - This holds back any request that could confirm a sibling (R2 and R3 above), so a late response to R1 usually lands first, while every unconfirmed sibling is still valid.
   - The wait counts against the 90-second deadline.
   - Markers older than 30 s, or in the future (clock changes), are ignored, so a marker left over from a browser restart has no effect.
4. A refresh is never cancelled by navigation or by a component unmounting; only the attempt timeout aborts it.

### 6.6 Remaining sign-out risk for legitimate users

**Legitimate refreshes can still sign a user out.** All known cases:

| # | Case | Outcome |
|---|---|---|
| 1 | A response to an abandoned attempt arrives after the timeout and the 30 s delay, and after another refresh confirmed a sibling (6.3) | `reuse_superseded`: family revoked, sign in again |
| 2 | Response lost and no retry reaches the server within W (network down for over 2 minutes mid-refresh) | `reuse_stale_parent` |
| 3 | The tab is closed, the browser quits, or the device sleeps after the server issued a child but before the browser stored it; the next refresh comes more than W later | `reuse_stale_parent` (see U1) |
| 4 | Timers in a background tab are throttled (browsers may run them only about once a minute in hidden tabs), so retries spread beyond W | `reuse_stale_parent`; the client starts no attempt after its absolute 90 s deadline (7.3), which can't fully avoid this |
| 5 | A browser profile or cookie restored from a backup (an old rotated token) | `reuse_rotated` |
| 6 | The 30-day absolute lifetime is reached | 401, sign in again (by design) |

Cases 1 to 5 revoke the family. A legitimate browser has a single cookie jar, so the revocation costs it nothing beyond the sign-out it was getting anyway, and theft detection stays intact.

### 6.7 Recovery policy

**Server:**
- the generic 401, with the cookie deleted;
- the family revoked;
- a warning log with `reason`, `family_id`, `token_id`, `user_id` and a bucketed `seconds_since_superseded` or `seconds_since_rotated` (`<60`, `<600`, `>=600`).

Short intervals suggest a late cookie; long ones suggest theft. These counts are the signal for monitoring false positives. No token value is logged.

**Client:**
- one "Your session has ended. Please sign in again." message, never an error loop;
- every tab is told;
- after signing in, the user returns to the page they were on (D6).

Unsaved form text is not kept (a stated limit). There is no automatic re-authentication, and no retry after a refresh returns 401.

---

## 7. Frontend design

### 7.1 Modules
- **New `frontend/src/lib/session.ts`:** refresh coordination, retries, the 30-second delay, the session epoch and cross-tab messages.
- **`frontend/src/lib/api.ts`:** the axios response interceptor.
- **`frontend/src/context/AuthContext.tsx`:** uses `session.ts`; handles cross-tab messages.
- **`frontend/src/pages/LoginPage.tsx`:** the `next` parameter (D6).

### 7.2 Cross-tab refresh coordination
- `refreshSession()`: the Web Lock (fallback: single flight within the tab) → attempts within the absolute deadline, each preceded by the 30-second quarantine wait if a recent ambiguous outcome was recorded by any tab. It returns the access token, `null` when the session has ended, or fails with "session uncertain" when the deadline passes.
- Each tab keeps its own access token, in memory only. Sharing access tokens between tabs over BroadcastChannel was considered and **not proposed**: it would add a channel that carries secrets.

### 7.3 Retries, the absolute deadline and abandoned requests
- **Absolute deadline:** `deadline = start + 90 s`, fixed when the refresh begins (after the lock is obtained). All times come from an injectable clock (`now()`, `Date.now()` in production), so tests can use a fake clock.
- **Before each attempt:**
  1. wait out any active quarantine (6.5), capped at the deadline;
  2. `remaining = deadline - now()`;
  3. if `remaining <= 0`, stop: **no attempt starts after the deadline**;
  4. send the attempt with `timeout = min(15 s, remaining)`.
  
  The last attempt is therefore shortened to end at the deadline at the latest.
- **After a failed attempt:**
  - record the quarantine marker if the outcome was ambiguous (6.2);
  - stop on 401 or 403 (the session ends on 401);
  - otherwise wait for the next backoff step (1, 3, 7, 15 s, then 15 s again) without passing the deadline, and repeat from "before each attempt".
  
  Whether to retry depends only on the time left, not on a fixed attempt count. A wait that would pass the deadline ends the refresh instead.
- **Retried outcomes:** a timeout, a network failure, 429, and any 5xx including the 503 `refresh_busy`. Never 401 or 403. Of these, only the 503 `refresh_busy` is definitive; all the others, 429 included, record the quarantine marker.
- **Throttled background timers:** sleeping longer than asked can't stretch the span, because the time left is recomputed from the clock before every attempt.
- **When the deadline passes with no definitive result:** `refreshSession()` fails with "session uncertain". The tab shows "Connection problem; try again". **The session is not ended and nothing is broadcast:** the next refresh, from any tab, starts afresh (and still respects a recent quarantine marker).
- **200 without `Set-Cookie`** (the K limit): a normal success.

### 7.4 Delayed responses
- A refresh result is applied only if the **session epoch** is unchanged since the refresh started. The epoch increases on login, logout and session end.
- A late HTTP response can still change the cookie, which script can't prevent (section 6). It can't change in-memory state, because the epoch check discards it.

### 7.5 The 401 interceptor
- On a 401, refresh and retry the request **once**, but only if:
  - the request carried an access token;
  - its URL is not under `/api/v1/auth/`;
  - it is not already a retry.
- No refresh for requests without a token, for 403, or for a second failure. A refresh loop is therefore impossible.
- Retrying a POST after a 401 is safe: authentication is checked before any work is done, so a 401 means nothing ran.
- The existing "outcome unknown" handling for generate, approve and edit is unchanged.

### 7.6 Browser restarts
- The refresh cookie is persistent (it has a max-age), so it survives a restart. The access token, held in memory, doesn't.
- On the first load after a restart, `refreshSession()` restores the session.
- A restart in the middle of a refresh is case 3 in 6.6.
- A `localStorage` quarantine marker older than 30 s (or dated in the future) is ignored.

### 7.7 Logout and login coordination
```
Logout in tab A: epoch++ -> broadcast {type:"logout"} -> POST /auth/logout   (does not wait for the lock)
Other tabs:      on "logout": epoch++, clear access token and user, go to /login
Refresh in tab B already in flight:
  server order "refresh first": C1* issued, then logout revokes the family. If C1's Set-Cookie lands after
                                 logout's delete, the jar holds C1 of a revoked family -> the next refresh
                                 gets 401 + delete (fail-closed). B discards its token (epoch changed).
  server order "logout first":  refresh(P) -> 401.
Session end (refresh 401) in any tab: broadcast {type:"session-ended"}, same handling as logout.
Login in a tab: broadcast {type:"login", userId}; a tab showing a different user reloads its session.
```
- **Channel:** `BroadcastChannel("careeros-auth")`, falling back to `storage` events on a `localStorage` key. Messages carry no tokens.
- **Logout never waits for the refresh lock**, so a stuck refresh can't delay logout.

### 7.8 Code sketch: `frontend/src/lib/session.ts`

```ts
const LOCK = "careeros-auth-refresh";
const MAX_ATTEMPT_MS = 15_000;
const DEADLINE_MS = 90_000;            // < W (120 s), asserted in a test
const BACKOFF_MS = [1_000, 3_000, 7_000, 15_000];
const QUARANTINE_MS = 30_000;
const AMBIGUOUS_KEY = "careeros.auth.ambiguousAt";

// Injectable for tests (fake clock and timers).
export const clock = { now: () => Date.now(), sleep: (ms: number) => new Promise<void>(r => setTimeout(r, ms)) };

let epoch = 0;
let inFlight: Promise<string | null> | null = null;

export function refreshSession(): Promise<string | null> {
  inFlight ??= withRefreshLock(runRefresh).finally(() => { inFlight = null; });
  return inFlight;
}

async function runRefresh(): Promise<string | null> {
  const startEpoch = epoch;
  const deadline = clock.now() + DEADLINE_MS;

  for (let attempt = 0; ; attempt++) {
    await waitForQuarantine(deadline);               // shared marker, capped at the deadline
    const remaining = deadline - clock.now();
    if (remaining <= 0) throw new SessionUncertainError();   // never start after the deadline

    try {
      const res = await api.post<TokenResponse>("/api/v1/auth/refresh", null,
                                                 { timeout: Math.min(MAX_ATTEMPT_MS, remaining) });
      return epoch === startEpoch ? res.data.access_token : null;
    } catch (error) {
      const outcome = classify(error);   // "ended" | "definitive" | "ambiguous" | "fatal"
      if (outcome === "ambiguous") localStorage.setItem(AMBIGUOUS_KEY, String(clock.now()));
      if (outcome === "ended") { endSession("session-ended"); return null; }      // 401
      if (outcome === "fatal") throw error;                                       // 403, unexpected

      const wait = BACKOFF_MS[Math.min(attempt, BACKOFF_MS.length - 1)];
      if (clock.now() + wait >= deadline) throw new SessionUncertainError();
      await clock.sleep(wait);
    }
  }
}

// ambiguous: timeout, no response, 429, 5xx except 503 {code:"refresh_busy"}
// definitive (retry, no marker): 503 {code:"refresh_busy"}
// ended: 401;  fatal: 403 and anything else unexpected
function classify(error: unknown): "ended" | "definitive" | "ambiguous" | "fatal" { /* ... */ }

async function waitForQuarantine(deadline: number): Promise<void> {
  const at = Number(localStorage.getItem(AMBIGUOUS_KEY));
  const now = clock.now();
  if (!Number.isFinite(at) || at > now || now - at >= QUARANTINE_MS) return;   // none, future or stale
  await clock.sleep(Math.min(at + QUARANTINE_MS, deadline) - now);
}

function withRefreshLock<T>(fn: () => Promise<T>): Promise<T> {
  return navigator.locks ? navigator.locks.request(LOCK, fn) : fn();
}
```

The interceptor (`lib/api.ts`) calls `refreshSession()` as described in 7.5. `AuthContext.tsx` subscribes to the broadcast channel and calls `endSession` / `startSession`, which increase `epoch`.

### 7.9 Login redirect (`next`, D6)

When a session ends, the client goes to `/login?next=<path, query and fragment of the current location>`. After sign-in, `next` is used only if it passes `safeNext`:

```ts
// frontend/src/lib/redirect.ts
export function safeNext(raw: string | null, appOrigin: string = window.location.origin): string {
  const fallback = "/applications";
  if (!raw) return fallback;

  // Reject backslashes and control characters, in the raw value and in every decoding layer,
  // so encoded variants (%5C, %2F%2F, %09, double encoding) can't smuggle them in.
  let layer = raw;
  for (let depth = 0; ; depth++) {
    const t = layer.trimStart();
    if (/[\\\u0000-\u001F\u007F]/.test(layer)) return fallback;        // backslash, control characters
    if (t.startsWith("//")) return fallback;                                  // protocol-relative
    if (depth > 0 && /^[a-z][a-z0-9+.-]*:/i.test(t)) return fallback;      // encoded scheme
    let decoded: string;
    try { decoded = decodeURIComponent(layer); } catch { return fallback; } // malformed encoding
    if (decoded === layer) break;                                             // fully decoded
    if (depth === 3) return fallback;                                         // too many layers
    layer = decoded;
  }

  let url: URL;
  try { url = new URL(raw, appOrigin + "/"); } catch { return fallback; }
  if (url.origin !== appOrigin) return fallback;           // exact origin match only
  if (url.pathname.startsWith("//")) return fallback;
  if (url.pathname === "/login") return fallback;           // no redirect loop
  return url.pathname + url.search + url.hash;               // same-origin path, query, fragment kept
}
```

- **The rule:** parse `next` against the application's own origin, and accept it only if the resolved origin is **exactly** that origin.
- **Return value:** never the raw string; only the parsed path, query string and fragment. Navigation therefore always stays inside the app.
- **Absolute same-origin URLs** (for example `http://localhost:5173/applications/3`) are accepted and reduced to their path.
- **Rejected,** falling back to `/applications`:
  - malformed encoding;
  - other origins;
  - protocol-relative values (`//`);
  - backslashes and control characters, raw or encoded;
  - schemes such as `javascript:`, or an encoded scheme;
  - `/login`.

---

## 8. Database migration and rollback

### 8.1 New table `refresh_token_families`

| Column | Type | Notes |
|---|---|---|
| `id` | integer PK | |
| `user_id` | FK `users.id` ON DELETE CASCADE, indexed | |
| `created_at` | timestamptz, server default `now()` | |
| `absolute_expires_at` | timestamptz, not null | |
| `revoked_at` | timestamptz, null | |
| `revoked_reason` | varchar(32), null, CHECK in the fixed list | `logout`, `reuse_rotated`, `reuse_superseded`, `reuse_stale_parent`, `password_reset`, `user_inactive`, `migrated` |

### 8.2 New columns on `refresh_tokens`

| Column | Type | Notes |
|---|---|---|
| `family_id` | FK families ON DELETE CASCADE, indexed; NOT NULL after backfill | |
| `parent_id` | FK `refresh_tokens.id` ON DELETE SET NULL, null, indexed | |
| `state` | varchar(16), NOT NULL after backfill, CHECK in (`pending`, `active`, `rotated`, `superseded`) | |
| `confirmed_at`, `rotated_at`, `superseded_at` | timestamptz, null | |

- Partial unique index `uq_refresh_tokens_one_active_per_family` on `(family_id) WHERE state = 'active'` (PostgreSQL and SQLite).
- Index on `(parent_id, state)` for the pending-children query.
- `is_revoked` is **kept and kept accurate**: true for rotated, superseded and revoked-family tokens. This makes the downgrade preserve which tokens are valid.

### 8.3 Upgrade (new revision, `down_revision = "e6505354ac56"`)
1. Create `refresh_token_families`.
2. Add the new columns as nullable.
3. Capture the **migration time once**: `migrated_at = now()`, a single value from the database at the start of the backfill, used for every row.
4. Backfill, one family per existing token (today's tokens are each a separate session already):
   - **Valid** (`is_revoked = false` and `expires_at > migrated_at`):
     - new family with `created_at = token.created_at` and **`absolute_expires_at = migrated_at + 30 days`**;
     - the token becomes `state = active`, `confirmed_at = token.created_at`;
     - **its `expires_at` (idle expiry) is left exactly as it was.**
   - **Invalid** (revoked, or `expires_at <= migrated_at`):
     - new family with `absolute_expires_at = migrated_at`, `revoked_at = migrated_at`, `revoked_reason = 'migrated'`;
     - the token becomes `state = rotated`, `is_revoked = true`;
     - `expires_at` unchanged.
     
     **Invalid tokens stay invalid**: their family is revoked, so step 5 of the refresh refuses them whatever their own fields say.
5. Set `family_id` and `state` NOT NULL; add the checks and indexes.

**Effect on users:** every valid token stays valid, as the active token of its own family. Its next refresh issues a child expiring at `min(now + 7 days, migrated_at + 30 days)`. No session is shortened by the migration, because the 30 days are counted from the migration, not from the token's creation. A token created more than 30 days before the migration (possible only if its idle expiry was set or extended outside the normal path) is kept, with its idle expiry, until the earlier of that expiry and `migrated_at + 30 days`.

The backfill is done with set-based `INSERT … SELECT` and `UPDATE … FROM` statements, not row by row in Python. On SQLite (development and tests) the same statements are used, through Alembic's batch mode where columns must change.

### 8.4 Downgrade
1. Set `is_revoked = true` for every `pending` token. Old code accepts any unrevoked token, so without this a session could have up to 1 + K independent valid tokens after the downgrade. A browser holding a pending token is signed out once.
2. Drop the indexes, the new columns and `refresh_token_families`.
3. Every remaining unrevoked token is a confirmed active token, so the old code keeps working.

### 8.5 Rollback of a deployment
- **The schemas are not compatible across versions:**
  - the new code needs the new columns;
  - the old code inserts tokens without `family_id` and `state`, which the NOT NULL constraints refuse.
- **Rollback order:** stop the application, run the downgrade, then start the previous code. Deployment is the reverse: stop, upgrade, start the new code.
- **Cost:** a short outage. Acceptable now, because nothing is in production. An expand/contract migration (nullable columns first, NOT NULL later) would avoid the outage; it isn't proposed now (U5).

### 8.6 Where it runs
- **Tests:** the migration is applied only to `careeros_rebuild_test` (127.0.0.1:5436), through the guarded runner.
- **The development database is not upgraded** (it stays at `b5d18e6c3a90`, two revisions behind head after this phase).
- The model-versus-migration comparison (`test_processing_postgres.py`) covers the new table and columns.

---

## 9. Security considerations and remaining limitations

| Choice | Benefit | Cost or risk |
|---|---|---|
| Confirm-on-use with distinct pending tokens | Concurrency and lost responses survive; attacker and victim never share a token | Up to 1 + K valid tokens per family at once |
| W = 120 s | Room for retries after a lost response | A thief presenting a stolen parent within W of a legitimate refresh gets a sibling; detected when either side refreshes again |
| K = 3 | Bounds the valid tokens per family | The 4th concurrent refresh gets an access token only |
| Revoke the family on any reuse | Theft is detected once both parties have refreshed | Cases 1–5 in 6.6 sign a legitimate user out |
| 30-day absolute lifetime | A stolen session can't last forever | Users sign in again at least monthly |
| Web Lock + 30 s recovery delay | Removes most concurrency; narrows the late-cookie window | A rare wait of up to 30 s after an ambiguous refresh outcome |
| Same 401 for every refusal | No oracle for an attacker | Diagnosis relies on server logs |
| Access tokens not revoked (D4) | No database read per request | Up to 15 minutes of access after logout or revocation |
| No DPoP | A much smaller change | Can't tell the legitimate holder from a thief |
| HttpOnly cookie, access token in memory | Script can't read the refresh token | XSS can still call the API while the page is open |
| `SameSite=Lax`, path `/api/v1/auth`, POST-only refresh and logout | Cross-site requests don't carry the cookie | Frontend and API must be same-site (A3) |

**Remaining limitations:**
- the legitimate holder can't be identified;
- no detection if the thief never refreshes (the thief keeps only access tokens already issued, for up to 15 minutes);
- if the victim never refreshes again, the thief keeps the session until the absolute expiry (30 days);
- no protection against code running in the victim's browser;
- issued access tokens aren't revoked;
- the sign-out cases in 6.6.

---

## 10. Tests

### 10.1 Backend, SQLite (controllable clock: a patched `utc_now` in `refresh.py`)
1. Login creates a family and an active token.
2. A pending child is confirmed on first use: parent rotated, siblings superseded, child active.
3. N presentations of the active token within W give min(N, K) distinct children, then 200 with no `Set-Cookie` and no new row.
4. Lost response: the parent presented again within W gets a new distinct sibling; after W the family is revoked (`reuse_stale_parent`).
5. A rotated token presented: family revoked, and every token of the family refused afterwards.
6. A superseded token presented: family revoked. This is the delayed `Set-Cookie` case, asserted as a sign-out.
7. Idle expiry gives 401 without revocation. Absolute expiry gives 401. A child's expiry is capped at the absolute expiry.
8. An unverified or inactive user: family revoked, 401 (D3).
9. Logout revokes the family whatever the state of the presented token. A missing or unknown cookie gives 204.
10. Password reset revokes every family of the user.
11. Property test over random operation sequences:
    - every issued token is distinct;
    - never more than 1 + K valid tokens per family;
    - at most one active token per family.
12. Every refusal returns the same body. The cookie is deleted on 401 and never on 503. The lock-timeout 503 carries code `refresh_busy`.
13. Logs contain IDs and reasons only: no token, hash or cookie value. The reuse warning appears only after a committed revocation.
14. Settings validation.
15. Existing tests in `test_auth_refresh.py`, `test_auth_api.py` and `test_password_reset.py` are updated where they assert the old behaviour. For example, `test_rotation_rejects_reuse_of_old_token` becomes "reuse of a rotated token revokes the family".
16. **Transaction ownership (failure injection):**
    - **Revocation:** make the token update fail after the family update has run. Nothing is committed: the family is still unrevoked, every token keeps its state and `is_revoked`, and the response is 500.
    - **Row-count mismatch (family):** make `_revoke` see a family that is already revoked (rowcount 0). The whole operation rolls back and nothing changes.
    - **Row-count mismatch (tokens):** make the token-revocation UPDATE report one row fewer than the family's token count (injected through a wrapped `execute`). `SessionStateError` is raised and the whole operation rolls back: the family's `revoked_at` and `revoked_reason` are still null, every token keeps its previous `state` and `is_revoked`, no reuse warning is logged, and the response is 500. The same injection in the password-reset helper rolls back the whole reset, with no family revoked.
    - **Confirmation:** a parent that is no longer `active` (rowcount 0) raises `SessionStateError`. Nothing is committed: the child stays pending, siblings unchanged, no new child, no access token returned.
    - **Issue:** an insert failure after a confirmation rolls back the confirmation too.
    - **Password reset across several families:** a user with three unrevoked families, and a failure injected while revoking the second. The whole reset rolls back: the password is unchanged, the reset token is unused, the other reset tokens are untouched, and **none** of the three families or their tokens is revoked. Without the failure, all three are revoked together with the password change.
    - **Helpers never commit:** a test session whose `commit` raises if called from inside a helper; only the outer operation commits, exactly once per operation.
17. **`is_revoked` agrees with `state`:**
    - after a confirmation: the child is `active` with `is_revoked = false`; the parent is `rotated` with `is_revoked = true`; every other sibling is `superseded` with `is_revoked = true`;
    - a newly issued child is `pending` with `is_revoked = false`;
    - after a revocation, every token of the family has `is_revoked = true`;
    - the invariant in 4.2 is checked after every step of the property test (#11);
    - a sibling-count mismatch in `_confirm` (injected) rolls back the confirmation entirely.
18. **Login racing a password reset** (4.5), sequential simulation with hooks, **using one SQLAlchemy session for the whole login**:
    1. Open session L. Through `authenticate_user` in L, load the `User` instance and verify the **old** password (the instance now sits in L's identity map with the old hash).
    2. In a **separate** session R, run the password reset to completion and commit.
    3. Resume the login in the **same** session L: call `start_session(L, user_id, verified_hash)`.
    4. Assert: `InvalidCredentialsError` (401 "Invalid email or password." at the API), **no family and no refresh token row** created for that login, **no access token** returned, and no `Set-Cookie`.
    5. Control: the same sequence with a deliberately stale check (reading `User` through the identity map without `populate_existing`) **creates** a session. This proves the test can see the identity-map problem.
    6. **Reverse order:** the login completes in L first; then the reset in R revokes the family the login created. Nothing from that login is usable afterwards.
19. **Account deleted between lookup and lock** (4.1 step 4a; 4.2):
    - a hook after the unlocked lookup (step 2) deletes the family and its tokens in another session and commits (SQLite tests don't enforce foreign keys, so the hook deletes the family and token rows directly; PostgreSQL also covers the real cascade, see 10.2 #10);
    - the refresh resumes: 401 with the generic body, cookie deleted, no exception, no 500, nothing written, no reuse warning;
    - the same for a deleted token row with the family still present, and for a user row missing after the lock: 401, and `_revoke` is never called;
    - logout under the same hook: 204, cookie deleted, no error.
20. **Pending children are read fresh (4.2, version 6), SQLite, one session S for the refresh:**
    1. Set up the active token P with one pending child C1, issued 10 s ago (fake clock).
    2. In S, **preload** C1 as an ORM object (`S.get(RefreshToken, C1.id)`), so it sits in S's identity map with `state = 'pending'` and its original `created_at`.
    3. In a **separate** session O, change C1 and commit. These are test-only manipulations that represent a change made by another transaction:
       - **(a) W:** set C1's `created_at` to 200 s ago. Present P in S: the decision must be `reuse_stale_parent` (family revoked, 401), because the current value is older than W.
       - **(b) K:** with `REFRESH_MAX_PENDING = 1`, mark C1 `superseded` in O. Present P in S: the current database state has no pending child, so a new child is issued (200 with `Set-Cookie`), not "K reached, access token only".
    4. **Control:** the same steps with a deliberately stale ORM variant (`select(RefreshToken)` without `populate_existing`, reading the attributes) give the **wrong** decision in both (a) and (b). This proves the test detects the identity-map problem.
    5. After each case, the `is_revoked`/`state` invariant (4.2) holds.

### 10.2 Backend, PostgreSQL (`careeros_rebuild_test` on 127.0.0.1:5436 only, guarded runner)
1. N concurrent refreshes with the same cookie (barrier): min(N, K) distinct children, the rest access-token-only, no revocation, never two active tokens.
2. **Re-read after the lock:**
   - a hook between the lookup and the family lock lets another transaction confirm a sibling;
   - the waiting refresh must then see its token as superseded and revoke the family;
   - it must not issue a child.
3. Two different pending siblings presented at the same moment: exactly one is confirmed, the other revokes the family; the final state is consistent.
4. Logout and refresh at the same time, in both orders: no usable token afterwards.
5. Password reset and refresh at the same time: no usable token afterwards.
6. A refresh blocked longer than the lock timeout returns 503 with code `refresh_busy`, changes nothing and sends no `Set-Cookie`.
7. Migration:
   - upgrade from `e6505354ac56` with existing active, revoked and expired tokens;
   - **a valid token created more than 30 days before the migration, with an idle expiry still in the future:** after the upgrade it is `active`; its family's `absolute_expires_at` equals the migration time + 30 days; its `expires_at` is unchanged; a refresh with it succeeds; the child's expiry is `min(now + 7 days, absolute expiry)`;
   - a valid token created recently: absolute expiry is the migration time + 30 days (not `created_at + 30 days`); idle expiry unchanged;
   - revoked and expired tokens: still refused after the upgrade (family revoked with reason `migrated`);
   - downgrade (pending tokens revoked first), then upgrade again;
   - **a downgrade can't make a rotated or superseded token usable again:** create a family with an active token, a rotated parent, a superseded sibling and a pending child; downgrade. Then, with the old (pre-3.7) validation (`is_revoked = false` and not expired), only the active token is accepted; the rotated, superseded and pending tokens are all refused. The same holds for every token of a revoked family;
   - the model-versus-migration check passes.
8. Failure injection on PostgreSQL for the multi-family password-reset case in 10.1 item 16, and for the token row-count mismatch in `_revoke` (real row locks and a real rollback).
9. **Login racing a password reset (4.5), real concurrency:**
   - a login blocked by a hook after password verification, **in the same SQLAlchemy session that loaded the `User` for authentication**; a reset for the same user commits in another session (another thread); the login resumes in its original session: refused, no family, no refresh token, no access token;
   - the reverse order (the login's family transaction holds `FOR SHARE` on the user row; the reset's `FOR UPDATE` waits): the reset then revokes the new family, and nothing from that login is usable afterwards;
   - no deadlock when logins, refreshes and resets for the same user run together (barrier, repeated runs).
10. **Concurrent account deletion, real cascade:** a refresh paused by a hook after its unlocked lookup; in another session the user is deleted and the deletion commits (the cascade removes the family and tokens); the refresh resumes: 401 `session_gone`, cookie deleted, no 500, nothing written. Also: a user deletion started **after** the refresh holds the family lock waits for the refresh to commit (the cascade blocks on the lock), and then completes and removes everything.
11. **Pending children are read fresh, same-session stale object (4.2, version 6):**
    - the refresh session S preloads the pending child C1 as an ORM object; a hook pauses the refresh just before it takes the family lock;
    - another session (another thread) changes C1, as in 10.1 #20 (a) and (b), and commits;
    - the refresh resumes in S, takes the lock and decides;
    - the decision matches the committed database state in both cases (`reuse_stale_parent`; a new child issued when K = 1);
    - a second variant changes C1 **while the refresh is waiting for the lock**: another transaction holds the family lock, updates C1 and commits. The refresh then sees the new values, proving the read happens after the lock under READ COMMITTED.

### 10.3 Frontend, Vitest (Node environment; `navigator.locks`, BroadcastChannel, `localStorage`, the axios adapter and the clock faked)
1. Single flight within a tab; the Web Lock is used when present; the fallback works without it.
2. The 401 interceptor rules (7.5); one retry after a successful refresh.
3. **Absolute deadline (fake clock):**
   - attempt timeouts are `min(15 s, remaining)`;
   - **the final attempt is bounded:** started with 6 s left, it gets a 6 s timeout, not 15 s;
   - **a retry that would pass the deadline is not started:** with 10 s left and a 15 s backoff step, the refresh ends as "session uncertain";
   - no attempt is ever sent at or after `start + 90 s`;
   - timers that fire late (throttling) do not extend the span;
   - when the deadline passes, the session is **not** ended and nothing is broadcast.
4. 401 ends the session once; 403 is not retried; 200 without `Set-Cookie` is a success.
5. **Ambiguous outcomes and the quarantine marker:**
   - **timeout:** marker recorded; the next attempt waits until marker + 30 s;
   - **network interruption** (no response): marker recorded;
   - **delayed response:** an attempt times out, then its (fake) late response arrives: the result is discarded and the marker stays;
   - **definitive rejection:** 401 and 503 `refresh_busy` record no marker;
   - **429:** records the marker (no rate limiter exists in the backend, so a 429 is never proven to precede refresh processing; 6.2) and is retried within the deadline;
   - a 503 without the `refresh_busy` code, and a 502, record the marker;
   - **cross-tab recovery:** tab A records the marker; tab B's refresh, started 10 s later, waits 20 s before sending; a marker older than 30 s, or dated in the future, is ignored;
   - the quarantine wait is capped at the deadline.
6. Epoch: a refresh that completes after logout is discarded.
7. Cross-tab logout, session end and login messages; a user switch reloads the session; the `storage` fallback works.
8. **`safeNext`, with the app origin `http://localhost:5173`:**
   - **Accepted, path kept:** `/applications/12`, `/applications?status=approved&page=2`, `/jobs#top`, and `http://localhost:5173/applications/3` (becomes `/applications/3`).
   - **Rejected (fallback):**
     - empty or missing;
     - `https://evil.example/`;
     - `//evil.example`;
     - `/\evil.example`, `\\evil.example`, `/%5Cevil.example`;
     - `%2F%2Fevil.example`, `/%2F%2Fevil.example`, `%252F%252Fevil.example` (double-encoded);
     - `/%09/evil.example`, and a raw tab or newline;
     - `javascript:alert(1)`, `%6Aavascript:alert(1)`;
     - `http://localhost:5173.evil.example/`, `http://localhost:5173@evil.example/`, `http://localhost:5174/`, `https://localhost:5173/`;
     - malformed `%E0%A4%A`;
     - `/login?next=/x`.
9. `DEADLINE_MS` < 120 000 (matches the documented W).

### 10.4 Browser check (scratch environment only: fake AI, SQLite, short-lived tokens; no real credentials)
1. Two tabs refreshing together: no sign-out; the server log shows serial refreshes.
2. A simulated lost response: the retry within W keeps the session.
3. **`Set-Cookie` after an abort:** a scratch-only delaying endpoint; the client aborts (a) before and (b) after the headers are sent. Record whether the browser stored the cookie in each case. The result is reported; the design doesn't depend on it.
4. Logout in one tab signs out the others.
5. Close and reopen the browser: the session is restored.

---

## 11. Files to modify and dependencies to install

### 11.1 Backend (modify)
- `backend/app/models/refresh_token.py`
- `backend/app/models/__init__.py`
- `backend/app/services/auth/refresh.py`
- `backend/app/api/auth.py`
- `backend/app/services/auth/password_reset.py`
- `backend/app/services/auth/login.py` (4.5: pass the verified password hash to `start_session`)
- `backend/app/core/config.py`
- `backend/.env.example`: the four setting names and comments only (D7). It is a template. **No `.env` file is touched.**

### 11.2 Backend (new)
- `backend/app/models/refresh_token_family.py`
- `backend/migrations/versions/<new_revision>_refresh_token_families.py`
- `backend/tests/test_refresh_families.py`
- `backend/tests/test_refresh_families_postgres.py`

### 11.3 Backend tests (modify)
- `backend/tests/test_auth_refresh.py`
- `backend/tests/test_auth_api.py`
- `backend/tests/test_password_reset.py`
- `backend/tests/test_auth_tokens.py`, only if affected
- `backend/tests/test_processing_postgres.py`, only if the model-versus-migration check needs the new model imported

### 11.4 Frontend (modify)
- `frontend/src/lib/api.ts`
- `frontend/src/context/AuthContext.tsx`
- `frontend/src/pages/LoginPage.tsx` (D6)
- `frontend/vite.config.ts` (a `test` block)
- `frontend/package.json` (`devDependencies` and a `"test": "vitest run"` script)
- `frontend/package-lock.json` (updated by the install)

### 11.5 Frontend (new)
- `frontend/src/lib/session.ts`
- `frontend/src/lib/session.test.ts`
- `frontend/src/lib/api.test.ts`
- `frontend/src/lib/redirect.ts` (`safeNext`, 7.9)
- `frontend/src/lib/redirect.test.ts`

### 11.6 Dependencies
| Dependency | Where | Why | When |
|---|---|---|---|
| `vitest` | frontend, **dev only** (`npm install -D vitest`) | Frontend unit tests (approved in principle earlier) | Step 4, only after explicit approval (D5). The version must be compatible with the installed Vite 8; it will be checked before installing |

- **No other dependency.**
  - No jsdom or Testing Library: the tests run in Node with fakes.
  - No new Python package.
  - No runtime frontend package.

### 11.7 Not touched
`.env` files, credentials, `.claude/`, the original project and its database, the development database, Phase 3.9 files beyond what is listed (none).

---

## 12. Order of work (after approval)
1. Migration, models, and the model-versus-migration check (PostgreSQL test database only).
2. Server protocol, logout, password reset and settings; SQLite tests.
3. PostgreSQL concurrency and migration tests.
4. Vitest install (after approval), `session.ts`, the interceptor, AuthContext, the login page; Vitest tests.
5. Browser check in the scratch environment.
6. Full SQLite and PostgreSQL suites; frontend build, lint and tests. **Stop for review.**

Nothing is staged or committed without approval.

---

## 13. Design questions

### 13.1 Decided: U1, the stale-parent policy

**Decision (review of version 2): revoke the family** (`reuse_stale_parent`) when the active parent is presented more than W = 120 s after an unconfirmed child was issued.

- **Why:**
  - a thief presenting a stolen parent after W is caught at once;
  - the alternative ("supersede and reissue") would let a thief who uses a stolen parent while the victim never returns go undetected until the 30-day absolute expiry.
- **Trade-off accepted:** a legitimate browser whose refresh response was lost, and which didn't get a retry to the server within W, is signed out. That covers:
  - a tab closed mid-refresh;
  - the browser quitting mid-refresh;
  - the device sleeping mid-refresh;
  - a long network outage;
  - a heavily throttled background tab.
  
  These are cases 2–4 in 6.6.
- **Monitoring:** every revocation logs `reason = reuse_stale_parent` with the bucketed time since the oldest pending child was issued (`<600 s`, `<3600 s`, `>=3600 s`). Counting these warnings by reason and bucket is the signal for false positives. A high rate of short-interval `reuse_stale_parent` would justify revisiting this decision.

### 13.2 Still open (none block implementation)

| # | Question | Current plan | Alternative |
|---|---|---|---|
| U2 | How often do browsers apply `Set-Cookie` from an abandoned request, and does the 30 s quarantine cover real delays? | Measured in the browser check (10.4, Chromium only); monitored through `reuse_superseded` and its time bucket | Adjust the quarantine, or revisit per-generation cookie names |
| U3 | Offer "sign out everywhere" (revoke every family of the user)? | Not in 3.7; only password reset does this | Add an endpoint later |
| U4 | Retention of revoked families and old tokens | Kept; grows without bound | A clean-up job for families ended more than N days ago (fits Phase 3.8 retention work) |
| U5 | Zero-downtime deployment | Stop, migrate, start (8.5) | Expand/contract migration |
| U6 | Browsers without Web Locks | The server absorbs concurrency through K and W | None needed; listed for awareness |
| U7 | `safeNext` rejects any backslash or control character, even encoded inside a query value (for example a search for `a\b`) | Reject; fall back to `/applications` | Allow encoded backslashes after the path only; not proposed (simpler and safer as is) |

---

## 14. Assumptions
- **A1:** PostgreSQL runs at READ COMMITTED (the default), and the refresh path holds no other locks.
- **A2:** One cookie jar per browser profile. All tabs of the profile share it and the Web Lock namespace (same origin).
- **A3:** The frontend and API are same-site, so the `SameSite=Lax` cookie is sent. In development that means both on `localhost`, or both on `127.0.0.1` (an existing known issue).
- **A4:** The server clock is the only clock used for W, idle expiry, absolute expiry and the migration time. Client clocks are used only for the client's own deadline and quarantine; a quarantine marker dated in the future is ignored.
- **A5:** The access-token lifetime stays 15 minutes; refresh normally happens about every 15 minutes of activity.
- **A6:** An authentication 401 is produced before any endpoint work runs, which makes retrying a POST after a 401 safe (7.5).
- **A7:** The Fetch-standard cookie behaviour described in 6.2 holds in current Chromium, Firefox and Safari. Only Chromium (the app's browser pane) is available for the check in 10.4; the others are not verified.
- **A8:** No production users exist yet, so the stop-migrate-start deployment in 8.5 is acceptable.
- **A9:** The frontend is served from one origin, and `window.location.origin` is the application origin that `safeNext` compares against.
- **A10:** Only the backend produces a 503 with code `refresh_busy`. A proxy or load balancer never adds that code, so any other 503 is treated as ambiguous.
- **A11:** On SQLite, the migration's set-based backfill and Alembic batch mode give the same result as on PostgreSQL. This is verified by running the migration tests on both where possible; PostgreSQL is authoritative.
- **A12:** No rate limiter exists in the application today (6.2). If one is added, the 429 classification stays ambiguous until that limiter's ordering is proven by tests.

---

## 15. Decision register

| # | Decision | Status |
|---|---|---|
| D1 | Client timing: an **absolute 90 s deadline**; each attempt's timeout `min(15 s, remaining)`; backoff 1, 3, 7, 15 s; no attempt starts after the deadline; server `lock_timeout` 5 s | **Accepted** (with the absolute-deadline correction) |
| D2 | 30-second quarantine, shared across tabs through `localStorage`, recorded **only for ambiguous outcomes** (timeout, network failure without a response, 429, non-definitive 5xx); not for 401, 403 or 503 `refresh_busy`. Version 4: 429 moved to ambiguous because no rate limiter in the application can prove it rejects before refresh processing | **Accepted** (with the ambiguous-outcome correction) |
| D3 | Refresh also requires `is_verified`; an inactive or unverified user's family is revoked | **Accepted** |
| D4 | Revoke access tokens on logout (a session-ID claim checked on every request) | **Deferred**; up to 15 minutes of access after logout or revocation stays a documented limit |
| D5 | Install `vitest` as a frontend dev dependency (no jsdom) | **Approved only at implementation step 4**, after its compatibility with the installed Vite 8 is checked |
| D6 | Return to the previous page after sign-in, with `next` parsed against the application origin and accepted only on an exact origin match (7.9) | **Accepted** (with strict same-origin parsing) |
| D7 | Add the four setting names with comments to `backend/.env.example` only; no `.env` file touched | **Accepted** |
| D8 | On idle expiry, refuse the token without revoking the family | **Accepted** |
| U1 | Revoke the family when the active parent is presented more than 120 s after an unconfirmed child was issued (13.1) | **Decided** |
| V4-4 | Login re-checks the password hash under `FOR SHARE` on the user row inside its family transaction (4.5) | **Superseded by V5-1** (kept for history) |
| V5-1 | The credential re-check in `start_session` reads columns directly while taking `FOR SHARE`, so it can't use a stale identity-mapped `User`. All other post-lock reads use `populate_existing=True`. Argon2 stays outside the lock; re-check, family creation and the single commit stay inside the transaction (4.2, 4.5). **V5-1 supersedes the V4-4 proposal:** it keeps V4-4's lock and hash re-check, and corrects how the user's values are read | **Correction in version 5; for review** |
| V5-2 | A family, token or user that has vanished (concurrent account deletion) gives the controlled invalid-session 401 (`session_gone`), never a 500, and no revocation is attempted (4.1, 4.2, 4.3) | **Correction in version 5; for review** |
| V6-1 | `_pending_children` selects scalar columns (`id`, `created_at`) after the family lock, so the W and K decisions never use stale identity-mapped objects (4.2) | **Correction in version 6; for review** |

All other approved architecture and scope are unchanged from version 2:
- random distinct pending successors;
- confirm-on-use;
- W = 120 s, K = 3, 30-day absolute lifetime;
- the family lock with a mandatory re-read;
- Web Locks;
- BroadcastChannel logout coordination;
- DPoP deferred;
- the same file list plus `frontend/src/lib/redirect.ts` and its test.

**I will not start any implementation until version 6 is approved.**
