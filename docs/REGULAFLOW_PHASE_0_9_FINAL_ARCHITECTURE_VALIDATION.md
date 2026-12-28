# REGULAFLOW — PHASE 0.9: FINAL ARCHITECTURE VALIDATION REPORT

**Date:** Phase 0.9 Architecture Closure  
**Status:** Final pre-implementation validation  
**Scope:** Architecture review only. No code, migrations, or containers were created.

---

## TABLE OF CONTENTS

1. [Executive Summary](#1-executive-summary)
2. [Phase 0.8 Findings](#2-phase-08-findings)
3. [Blocker A — Refresh-Token Family Concurrency](#3-blocker-a--refresh-token-family-concurrency)
4. [Blocker B — Refresh-Token RLS and Tenant Integrity](#4-blocker-b--refresh-token-rls-and-tenant-integrity)
5. [Blocker C — Browser Refresh Coordination](#5-blocker-c--browser-refresh-coordination)
6. [Final Architecture Overview](#6-final-architecture-overview)
7. [Final Database Schema and Relationship Corrections](#7-final-database-schema-and-relationship-corrections)
8. [Complete RLS Policy Matrix](#8-complete-rls-policy-matrix)
9. [Database Role and Privilege Matrix](#9-database-role-and-privilege-matrix)
10. [Authentication and Refresh-Token Transaction Flows](#10-authentication-and-refresh-token-transaction-flows)
11. [Browser Coordination Design](#11-browser-coordination-design)
12. [Security-Definer Function Inventory](#12-security-definer-function-inventory)
13. [Audit Architecture](#13-audit-architecture)
14. [Regulatory Provenance Architecture](#14-regulatory-provenance-architecture)
15. [Psycopg 3 and SQLAlchemy Configuration](#15-psycopg-3-and-sqlalchemy-configuration)
16. [Complete Test Matrix](#16-complete-test-matrix)
17. [Remaining Risks and Accepted Trade-offs](#17-remaining-risks-and-accepted-trade-offs)
18. [Phase 1 Implementation Scope and Prerequisites](#18-phase-1-implementation-scope-and-prerequisites)
19. [Final Verdict](#19-final-verdict)

---

## 1. EXECUTIVE SUMMARY

This report closes the three architectural blockers identified in Phase 0.9, resolves a residual locking-order ambiguity from Phase 0.8, corrects one factual error in the psycopg3 `prepare_threshold` specification (already corrected in Phase 0.8), and produces the complete final architecture before Phase 1 implementation begins.

**Three blockers resolved:**

**Blocker A — Token-family concurrency:** Phase 0.8 introduced `refresh_token_families` and `SELECT FOR UPDATE` but did not establish a consistent lock order across the family row and the token row. This created a potential deadlock and left the question of whether a token rotation could succeed after its family was concurrently revoked. Resolution: lock the family row first, always. All operations — rotation, logout, membership deactivation, user deactivation, family revocation — acquire `SELECT ... FOR UPDATE` on `refresh_token_families` before accessing any `refresh_tokens` row. The family's `is_revoked` flag is revalidated after the lock is acquired, before any rotation proceeds. This prevents rotation into a revoked family and eliminates the deadlock vector.

**Blocker B — Token RLS with normalized ownership:** After removing `organization_id` from `refresh_tokens`, the RLS policy on that table cannot directly use `organization_id`. Phase 0.8 did not fully specify how the child table derives tenant authorization from its family. Resolution: `refresh_tokens` retains a denormalized `organization_id` column, populated at insert time from `refresh_token_families.organization_id`. This eliminates the recursive JOIN in the RLS policy and matches the established pattern for all other tenant-owned tables. A composite foreign key `(organization_id, family_id)` on `refresh_tokens` referencing `refresh_token_families(organization_id, family_id)` enforces that the denormalized column cannot diverge from the family's ownership.

**Blocker C — Browser refresh coordination:** Phase 0.8 relied on TanStack Query single-flight (which deduplicates within one tab but not across tabs) and BroadcastChannel with a 100ms window (which is a timing heuristic, not mutual exclusion). Resolution: the Web Locks API provides true cross-tab mutual exclusion scoped to the origin. It is supported by all major modern browsers (Chrome, Firefox, Edge, Safari 15.4+). BroadcastChannel is used for notification only — not for coordination. A graceful fallback handles browsers where the Web Locks API is unavailable.

**Key architectural principle confirmed throughout:** The application process (`regulaflow_app`) is the cryptographic trust boundary. JWT signature verification in FastAPI is the authentication step. PostgreSQL enforces structural integrity (RLS, composite FKs, unique constraints) but cannot verify the identity of the HTTP user who caused a database call. This is explicitly documented and is not a deficiency — it is the standard architecture for web applications.

**Verdict:** All three blockers are resolved. No critical architectural issues remain. The architecture is ready for Phase 1 implementation.

---

## 2. PHASE 0.8 FINDINGS

Phase 0.8 introduced the following, which are confirmed correct and carried forward:

| Finding | Status |
|---|---|
| `refresh_token_families` table replacing trigger-based family consistency | Carried forward with corrections in Blocker A and B |
| Strict rotation: any presentation of a rotated token triggers family revocation | Confirmed. No grace-window heuristic. |
| Client-side single-flight to reduce (not eliminate) duplicate refresh requests | Retained; upgraded to Web Locks API in Blocker C |
| `prepare_threshold = None` disables prepared statements; `= 0` prepares immediately | Confirmed correct (corrected from earlier error) |
| Six security-definer functions | Retained; `create_organization_with_membership` added as F7 |
| Organizational tables: permissive `pol_app_tenant` + `pol_owner_bypass` | Confirmed |
| `users` and `organizations` tables: no RLS; application-enforced access | Confirmed with documented limitations |

**Phase 0.8 issues not fully resolved (addressed in this report):**

1. Lock order between `refresh_token_families` and `refresh_tokens` was unspecified — Blocker A.
2. RLS on `refresh_tokens` after removing its `organization_id` was not fully specified — Blocker B.
3. Browser coordination relied on timing heuristics and incorrectly attributed deduplication to TanStack Query — Blocker C.
4. The Phase 0.8 conclusion "READY FOR OWNER APPROVAL" was premature because the three blockers above were not resolved.

---

## 3. BLOCKER A — REFRESH-TOKEN FAMILY CONCURRENCY

### 3.1 The Problem

Phase 0.8 introduced `SELECT ... FOR UPDATE` on the token row in `refresh_tokens` but did not lock the `refresh_token_families` row. This created two distinct failure modes:

**Failure 1 — Rotation after family revocation:**  
- Thread A begins revoking the family (UPDATE on `refresh_token_families`).  
- Thread B acquires `FOR UPDATE` on the token row in `refresh_tokens`, sees the token as active, and begins rotation.  
- Thread A commits the family revocation.  
- Thread B commits the rotation, inserting a new token into a now-revoked family.  
- Result: a valid token exists in a revoked family.

**Failure 2 — Deadlock:**  
- Thread A locks token T1 first, then tries to lock the family row.  
- Thread B locks the family row first, then tries to lock T1 (e.g., during family revocation that includes T1).  
- Classic deadlock.

### 3.2 Resolution: Lock the Family Row First, Always

**Consistent lock order:** Every operation that modifies tokens or families must acquire locks in this order:
1. `SELECT ... FOR UPDATE` on `refresh_token_families` WHERE `family_id = :fid`
2. `SELECT ... FOR UPDATE` on `refresh_tokens` WHERE `family_id = :fid` (or WHERE `id = :token_id`)

This order is enforced uniformly across all operations. Because every operation locks the family before the token, no two operations can hold locks in conflicting orders. Deadlock via this pair is impossible when the order is consistent.

**Why family-first:**  
The family row is the authority for whether the entire family is valid. Locking it first prevents any token-level operation from proceeding unless the family is confirmed active.

### 3.3 Database Constraints Preventing Rotation into Revoked Families

After acquiring both locks, the application revalidates:
- `refresh_token_families.is_revoked = FALSE` (family is still active)
- `refresh_tokens.is_revoked = FALSE` and `expires_at > NOW()` (token is still active)

If either check fails after lock acquisition, the operation is aborted and the appropriate response is returned.

Additionally, a database CHECK constraint prevents inserting a new token into a revoked family:

```sql
-- Applied via a BEFORE INSERT trigger on refresh_tokens:
-- If the referenced family is revoked, raise an exception.
-- Trigger name: trg_refresh_tokens_check_family_active
-- Owner: regulaflow_owner, SECURITY DEFINER
-- SET search_path = regulaflow, pg_catalog, pg_temp
-- Logic:
--   SELECT is_revoked INTO family_revoked
--   FROM regulaflow.refresh_token_families
--   WHERE family_id = NEW.family_id
--   FOR KEY SHARE;  -- share lock prevents concurrent revocation during insert
--   IF family_revoked THEN
--     RAISE EXCEPTION 'Cannot insert token into revoked family';
--   END IF;
```

`FOR KEY SHARE` on the family row during the INSERT trigger prevents concurrent `UPDATE` on `is_revoked` (which requires `FOR UPDATE`) from completing while the insert is in progress. This closes the TOCTOU gap between reading `is_revoked` and completing the insert.

### 3.4 Complete Transaction Sequences

**All sequences use READ COMMITTED isolation (PostgreSQL default).**  
Under READ COMMITTED, `SELECT FOR UPDATE` that blocks on a locked row reads the **committed state** of the row after the competing lock is released — confirmed from PostgreSQL 16 documentation.

---

#### Sequence 1: Normal Refresh

```
Pre-transaction (autocommit):
  hash = SHA-256(raw_cookie_value)
  CALL lookup_refresh_token_with_family(hash)
  → Returns: {token_id, family_id, user_id, org_id, membership_id,
              rotation_counter, token_is_revoked, token_expires_at,
              family_is_revoked}
  If zero rows: return 401

BEGIN TRANSACTION:
  SET LOCAL app.current_organization_id = :org_id
  
  STEP 1 — Lock family row (family-first order):
    SELECT family_id, user_id, organization_id, membership_id, is_revoked,
           current_rotation_counter
    FROM regulaflow.refresh_token_families
    WHERE family_id = :family_id
    FOR UPDATE
  
  STEP 2 — Revalidate family state (locked committed state):
    If family.is_revoked = TRUE:
      ROLLBACK; return 403 "Session revoked"
  
  STEP 3 — Lock specific token row:
    SELECT id, token_hash, rotation_counter, is_revoked, expires_at
    FROM regulaflow.refresh_tokens
    WHERE id = :token_id
    FOR UPDATE
  
  STEP 4 — Revalidate token state (locked committed state):
    Assert token.id = :token_id (matches pre-transaction lookup)
    Assert token.family_id = :family_id
    If token.is_revoked = TRUE:
      → Revoke all active tokens in family
      → UPDATE refresh_token_families SET is_revoked=TRUE ...
      COMMIT; (security audit on separate connection); return 401
    If token.expires_at < NOW():
      ROLLBACK; return 401 "Token expired"
  
  STEP 5 — Validate membership:
    CALL validate_membership(:membership_id, :user_id, :org_id)
    If FALSE:
      → Revoke family and all tokens
      COMMIT; return 403 "Membership inactive"
  
  STEP 6 — Rotate:
    UPDATE refresh_tokens SET is_revoked=TRUE, revocation_reason='rotated' WHERE id=:token_id
    INSERT INTO refresh_tokens (family_id, organization_id, token_hash,
                                rotation_counter, expires_at)
      VALUES (:family_id, :org_id, :new_hash, :counter+1, now()+7days)
    UPDATE refresh_token_families SET current_rotation_counter=:counter+1
      WHERE family_id=:family_id
    INSERT INTO audit_logs (...) VALUES (...)
  
  COMMIT
  
Post-transaction:
  Issue new JWT (after COMMIT)
  Set new HttpOnly cookie
  Return 200
```

---

#### Sequence 2: Two Simultaneous Refresh Requests (R1 and R2) with Same Token T1

```
Both call lookup_refresh_token_with_family(hash_T1) → both get T1 as active.

R1: BEGIN; SET LOCAL; SELECT family FOR UPDATE → acquires lock
R2: BEGIN; SET LOCAL; SELECT family FOR UPDATE → BLOCKS (waiting for R1)

R1: Locks T1 (Step 3). Validates (Steps 4-5). Rotates T1 → T2. COMMITS.

R2: Family lock granted. R2 reads committed family state: family.is_revoked=FALSE,
    current_rotation_counter = counter+1 (updated by R1).
    R2: SELECT T1 FOR UPDATE → R2 reads committed state: T1.is_revoked=TRUE.
    R2 Step 4: token is revoked → triggers family revocation.
    R2: UPDATE family SET is_revoked=TRUE; UPDATE all tokens SET is_revoked=TRUE (family_revoked)
    R2: COMMITS. Security audit on separate connection. Returns 401.

Result: T2 is revoked. User must re-authenticate.

Unavoidable UX consequence: If the browser sent two simultaneous refresh requests
(before single-flight coordination), one succeeds and the other invalidates the
successful session. The user is forced to log in again. This is the accepted
trade-off of strict rotation. Browser-side coordination (Blocker C) makes this
scenario rare in practice by ensuring only one refresh request is in flight at a time.
```

---

#### Sequence 3: Logout Racing with Refresh

```
Refresh R (has T1):
  BEGIN; SET LOCAL
  STEP 1: SELECT family FOR UPDATE → acquires lock

Logout L (same session):
  BEGIN
  SELECT family FOR UPDATE → BLOCKS

Refresh R:
  Validates: family.is_revoked=FALSE, T1.is_revoked=FALSE
  Rotates T1 → T2
  COMMITS

Logout L:
  Family lock granted. Reads committed family: is_revoked=FALSE, counter=N+1.
  Proceeds with logout revocation:
  UPDATE family SET is_revoked=TRUE, revocation_reason='logout'
  UPDATE tokens SET is_revoked=TRUE WHERE family_id=:fid AND is_revoked=FALSE
  COMMITS. Returns 200 "Logged out".

Result: T2 is revoked immediately by logout. The refresh HTTP response may have
already been sent to the browser with the new cookie, but the token in that cookie
is now revoked. The next API call with the new JWT will fail (JWT is still valid
for up to 15 minutes), but the next token refresh will find T2 revoked and force
re-login. This is correct logout behavior.
```

---

#### Sequence 4: Membership Deactivation Racing with Refresh

```
Refresh R (has T1):
  BEGIN; SET LOCAL
  SELECT family FOR UPDATE → acquires lock
  Validates family and token: both active.

Membership Deactivation D:
  BEGIN
  SELECT family FOR UPDATE → BLOCKS

Refresh R:
  Rotates T1 → T2. COMMITS.

Deactivation D:
  Family lock granted. Reads committed family: active, counter=N+1.
  Deactivation proceeds:
  UPDATE organization_memberships SET is_active=FALSE WHERE id=:mid
  UPDATE refresh_token_families SET is_revoked=TRUE, revocation_reason='membership_deactivated'
  UPDATE refresh_tokens SET is_revoked=TRUE WHERE family_id=:fid AND is_revoked=FALSE
  COMMITS. Returns 200.

Result: T2 immediately revoked. Next refresh with T2 triggers replay detection.
User is forced to re-login. Correct deactivation behavior.
```

---

#### Sequence 5: User Deactivation Racing with Refresh

Same as Sequence 4. The `deactivate_user` function acquires the family lock before proceeding. All token families for the user are revoked. The calling convention is: iterate over all active families for the user, acquire each family lock in family_id order (to avoid deadlock across multiple families), revoke each.

**Deadlock prevention for multi-family revocation:** When revoking all families for a user (at logout-all or user deactivation), families must be locked in a consistent order. The consistent order is ascending `family_id` UUID. This ensures two concurrent operations (e.g., user deactivation and a refresh on a different device) cannot deadlock.

---

#### Sequence 6: Family Revocation Racing with Refresh

```
Revocation V (admin action on the family):
  BEGIN
  SELECT family FOR UPDATE WHERE family_id=:fid → acquires lock
  UPDATE family SET is_revoked=TRUE ...
  UPDATE tokens SET is_revoked=TRUE ...
  COMMITS.

Refresh R (started before or after, presents T1):
  BEGIN
  SELECT family FOR UPDATE → acquires lock (after revocation commits)
  Reads committed family: is_revoked=TRUE
  STEP 2: Family is revoked → ROLLBACK. Return 403 "Session revoked".

Result: Refresh correctly rejected. No rotation proceeds into revoked family.
```

### 3.5 Database Constraints Summary

| Constraint | Mechanism | Enforcement |
|---|---|---|
| Family uniqueness | PRIMARY KEY on `family_id` | DB (PostgreSQL) |
| Token belongs to one family | FK `family_id → refresh_token_families(family_id)` | DB (PostgreSQL) |
| Token's `organization_id` matches family | Composite FK `(organization_id, family_id) → refresh_token_families(organization_id, family_id)` | DB (PostgreSQL) |
| Token hash uniqueness | UNIQUE constraint on `token_hash` | DB (PostgreSQL) |
| Cannot insert into revoked family | `trg_refresh_tokens_check_family_active` trigger | DB (trigger) |
| Multi-family lock order | Ascending `family_id` UUID | Application-enforced |

### 3.6 Rollback Behavior

If any step in the rotation transaction fails (network error, constraint violation, timeout):
- PostgreSQL automatically rolls back all uncommitted changes.
- The old token T1 remains `is_revoked=FALSE` and usable.
- The new token was never inserted.
- The browser retries with T1 (same cookie, since the server never set a new cookie).
- The retry proceeds as a normal rotation.

This is the correct "at-most-once" behavior for token rotation.

---

## 4. BLOCKER B — REFRESH-TOKEN RLS AND TENANT INTEGRITY

### 4.1 The Problem

Phase 0.8 removed `organization_id`, `user_id`, and `membership_id` from `refresh_tokens`, moving them to `refresh_token_families`. This broke the standard RLS pattern (`organization_id = current_setting(...)::uuid`) because `refresh_tokens` no longer had a direct `organization_id` column.

The alternative (a JOIN in the RLS policy expression) creates risks:
- **Recursive RLS evaluation:** If `refresh_token_families` itself has RLS, and `refresh_tokens`' policy queries `refresh_token_families`, PostgreSQL may apply the families' RLS policy during the tokens' policy evaluation, depending on the query context. This is unpredictable and difficult to test exhaustively.
- **Performance:** A correlated subquery or join in a RLS USING expression executes for every row examined, adding overhead to every query.

### 4.2 Resolution: Denormalized `organization_id` on `refresh_tokens`

`refresh_tokens` retains its own `organization_id` column, populated at insert time from `refresh_token_families.organization_id`. A composite foreign key ensures the two values cannot diverge.

```
refresh_token_families:
  family_id (PK)
  organization_id  ← the authoritative tenant column
  user_id
  membership_id
  ...

refresh_tokens:
  id (PK)
  family_id        ← FK to refresh_token_families
  organization_id  ← DENORMALIZED; must equal the family's organization_id
  token_hash
  ...
  CONSTRAINT uq_refresh_tokens_family_org
    UNIQUE (organization_id, family_id)
  CONSTRAINT fk_refresh_tokens_family_org
    FOREIGN KEY (organization_id, family_id)
    REFERENCES refresh_token_families (organization_id, family_id)
```

**Why this is safe:**
- The composite FK guarantees that `refresh_tokens.organization_id` always matches `refresh_token_families.organization_id` for the same `family_id`. This is database-enforced.
- The RLS policy on `refresh_tokens` can use the direct `organization_id` column without any JOIN.
- No recursive RLS evaluation occurs.
- The pattern is consistent with all other tenant-owned tables.

**Why not a pure JOIN in RLS:**
- PostgreSQL does not guarantee that RLS policies on a queried table are bypassed when that table is JOINed inside another table's policy. The documentation warns against complex subqueries in RLS policies due to race conditions and unpredictable locking behavior.
- Denormalization is explicit and testable. The composite FK makes the invariant machine-verifiable.

### 4.3 Final Schema for `refresh_token_families` and `refresh_tokens`

```
TABLE regulaflow.refresh_token_families:
  family_id          UUID        PRIMARY KEY DEFAULT gen_random_uuid()
  organization_id    UUID        NOT NULL  REFERENCES regulaflow.organizations(id)
  user_id            UUID        NOT NULL  REFERENCES regulaflow.users(id)
  membership_id      UUID        NOT NULL  REFERENCES regulaflow.organization_memberships(id)
  is_revoked         BOOLEAN     NOT NULL DEFAULT FALSE
  revoked_at         TIMESTAMPTZ
  revocation_reason  TEXT
    CHECK (revocation_reason IN (
      'logout', 'logout_all', 'membership_deactivated',
      'user_deactivated', 'replay_detected', 'admin'
    ))
  current_rotation_counter  INTEGER NOT NULL DEFAULT 0
  created_at         TIMESTAMPTZ NOT NULL DEFAULT now()
  updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()

  UNIQUE (organization_id, family_id)   -- required for composite FK from child
  INDEX: (user_id, organization_id)
  INDEX: (membership_id)

TABLE regulaflow.refresh_tokens:
  id                 UUID        PRIMARY KEY DEFAULT gen_random_uuid()
  family_id          UUID        NOT NULL
  organization_id    UUID        NOT NULL   -- denormalized; enforced by composite FK
  token_hash         TEXT        NOT NULL
  rotation_counter   INTEGER     NOT NULL
  is_revoked         BOOLEAN     NOT NULL DEFAULT FALSE
  revoked_at         TIMESTAMPTZ
  revocation_reason  TEXT
    CHECK (revocation_reason IN (
      'rotated', 'family_revoked', 'logout', 'replay_detected',
      'membership_deactivated', 'user_deactivated', 'admin'
    ))
  expires_at         TIMESTAMPTZ NOT NULL
  issued_at          TIMESTAMPTZ NOT NULL DEFAULT now()

  CONSTRAINT uq_refresh_tokens_hash UNIQUE (token_hash)
  CONSTRAINT uq_refresh_tokens_family_org UNIQUE (organization_id, family_id, id)
  CONSTRAINT fk_refresh_tokens_family_org
    FOREIGN KEY (organization_id, family_id)
    REFERENCES regulaflow.refresh_token_families (organization_id, family_id)
    ON DELETE RESTRICT

  INDEX: (token_hash)              -- primary lookup
  INDEX: (family_id, is_revoked)   -- family revocation scan
```

**Note on `UNIQUE(organization_id, family_id, id)`:** This creates the composite unique constraint needed for child tables (if any) to reference a specific token with tenant-scoping. The simpler `UNIQUE(token_hash)` is the operational uniqueness constraint. Both are needed.

### 4.4 RLS Policies

```sql
-- refresh_token_families:

ALTER TABLE regulaflow.refresh_token_families ENABLE ROW LEVEL SECURITY;
ALTER TABLE regulaflow.refresh_token_families FORCE ROW LEVEL SECURITY;

CREATE POLICY pol_owner_bypass ON regulaflow.refresh_token_families
  AS PERMISSIVE TO regulaflow_owner USING (true) WITH CHECK (true);

CREATE POLICY pol_app_tenant ON regulaflow.refresh_token_families
  AS PERMISSIVE TO regulaflow_app
  USING (
    organization_id = NULLIF(
      current_setting('app.current_organization_id', TRUE), ''
    )::uuid
  )
  WITH CHECK (
    organization_id = NULLIF(
      current_setting('app.current_organization_id', TRUE), ''
    )::uuid
  );

-- refresh_tokens: same pattern; direct organization_id column

ALTER TABLE regulaflow.refresh_tokens ENABLE ROW LEVEL SECURITY;
ALTER TABLE regulaflow.refresh_tokens FORCE ROW LEVEL SECURITY;

CREATE POLICY pol_owner_bypass ON regulaflow.refresh_tokens
  AS PERMISSIVE TO regulaflow_owner USING (true) WITH CHECK (true);

CREATE POLICY pol_app_tenant ON regulaflow.refresh_tokens
  AS PERMISSIVE TO regulaflow_app
  USING (
    organization_id = NULLIF(
      current_setting('app.current_organization_id', TRUE), ''
    )::uuid
  )
  WITH CHECK (
    organization_id = NULLIF(
      current_setting('app.current_organization_id', TRUE), ''
    )::uuid
  );
```

**How pre-auth operations work:**  
The token lookup (`lookup_refresh_token_with_family`) is a SECURITY DEFINER function owned by `regulaflow_owner`. It runs with owner privileges, bypassing RLS. It is called before tenant context is established, which is correct — the lookup is the step that provides the `organization_id` needed to establish tenant context.

**How cross-tenant access is prevented:**  
1. Pre-auth: only the security-definer function accesses token data, and it returns at most one row matching the specific hash.
2. Post-auth (rotation, revocation): tenant context is set via `SET LOCAL`; RLS `pol_app_tenant` restricts all access to the current tenant's rows.
3. Composite FK: `refresh_tokens.organization_id` must match `refresh_token_families.organization_id` for the same `family_id` — DB-enforced.

**How insertion into a revoked family is prevented:**  
- Application re-checks `family.is_revoked` after acquiring the family lock.  
- `trg_refresh_tokens_check_family_active` trigger provides a database-level backstop.

**SQL privileges:**

```sql
GRANT SELECT, INSERT, UPDATE ON regulaflow.refresh_token_families TO regulaflow_app;
GRANT SELECT, INSERT, UPDATE ON regulaflow.refresh_tokens TO regulaflow_app;
-- No DELETE on either table.
```

### 4.5 Cross-Tenant Token Guarantees

| Guarantee | Enforcement mechanism | Layer |
|---|---|---|
| Token belongs to exactly one family | FK `family_id → refresh_token_families(family_id)` | DB (FK) |
| Token's org matches family's org | Composite FK `(org_id, family_id) → families(org_id, family_id)` | DB (composite FK) |
| Family belongs to exactly one user, org, membership | FKs on `refresh_token_families` | DB (FK) |
| Token hash is globally unique | UNIQUE constraint on `token_hash` | DB (unique index) |
| Application cannot read another org's tokens | RLS `pol_app_tenant` on both tables | DB (RLS) |
| New token cannot be inserted into revoked family | Trigger `trg_refresh_tokens_check_family_active` | DB (trigger) |
| Family membership consistency (membership belongs to user and org) | Application-enforced at login | Application |

---

## 5. BLOCKER C — BROWSER REFRESH COORDINATION

### 5.1 Analysis of Phase 0.8 Limitations

Phase 0.8 proposed:
1. TanStack Query single-flight — deduplicates requests within a single React render cycle in one tab. It does not deduplicate across tabs, and it does not prevent two separate component trees from simultaneously triggering a refresh.
2. BroadcastChannel with a 100ms window — a timing heuristic that provides notification, not mutual exclusion.

Neither mechanism provides true mutual exclusion across browser tabs. The 100ms window is a timing assumption, not a lock.

### 5.2 Web Locks API — Confirmed Availability

Confirmed from MDN Web Docs (retrieved this session):
- The Web Locks API (`navigator.locks.request()`) is a W3C standard.
- It provides true mutual exclusion via exclusive locks scoped to an origin.
- It is supported in Chrome, Firefox, Edge (all current versions), and Safari 15.4+.
- It works across tabs, iframes, and workers within the same origin.
- It supports AbortSignal for timeout-based deadlock prevention.
- It does not work in contexts where `window` is unavailable (service workers use `self.navigator.locks`).

### 5.3 Selected Design: Web Locks API for Cross-Tab Mutual Exclusion

**Architecture:**

```
Single lock name: "regulaflow_token_refresh"
Scope: origin (regulaflow.vercel.app)
Mode: exclusive

When any tab needs to refresh:
  1. Request the lock (with 10-second timeout)
  2. While holding the lock:
     a. Check if the current in-memory access token is still valid
        (another tab may have refreshed while this tab was queued)
     b. If token is still valid: release lock without refreshing
     c. If token is expired/absent: perform the refresh HTTP request
     d. Store new access token in-memory
     e. Broadcast new token via BroadcastChannel (notification only)
  3. Lock is automatically released when the async callback returns
```

**BroadcastChannel role (notification only, not coordination):**

```
Channel name: "regulaflow_auth"
Message types:
  { type: "token_refreshed", timestamp: number }
  { type: "logout" }

A tab receiving "token_refreshed" that is waiting for the lock
does NOT use the broadcast token value directly.
Instead, after acquiring the lock, it checks whether its own
in-memory token is still valid (the broadcast serves as a signal
that the token was likely refreshed, prompting the check).
The HttpOnly cookie with the new token was set by the server
and is available to any tab making a subsequent request to the same origin.
```

**Why BroadcastChannel cannot carry the access token:**  
The access token (JWT) is stored in memory only — never in localStorage or any persistent storage. It cannot be safely transmitted via BroadcastChannel because that channel is accessible to any script in the same origin (including injected scripts). The correct behavior is for waiting tabs to request a fresh access token using the HttpOnly refresh cookie, which the server already set on the winning tab's response and which is available to all tabs at the same origin.

### 5.4 Detailed Coordination Scenarios

**Scenario A — Same-tab simultaneous API calls (both get 401):**
```
Both calls receive 401 → both trigger the refresh logic.
Both call navigator.locks.request("regulaflow_token_refresh").
One acquires the lock; the other queues.
Acquiring tab: in-memory token is expired → performs refresh → gets new JWT.
Waiting tab: acquires lock → checks in-memory token → token is now valid
  (set by the first tab) → skips refresh → releases lock.
Both original API calls retry with the new JWT.
Result: One network refresh request, both calls succeed.
```

**Scenario B — Two tabs simultaneously get 401:**
```
Tab 1 and Tab 2 both call navigator.locks.request("regulaflow_token_refresh").
One acquires the lock; the other queues.
Acquiring tab (say Tab 1): refreshes → server rotates T1 → T2 → sets new cookie.
Tab 1: stores new JWT in memory, broadcasts "token_refreshed".
Tab 2: acquires lock → checks in-memory token (absent in Tab 2's memory).
Tab 2: token absent → performs refresh using HttpOnly cookie (now T2).
Server: rotates T2 → T3. Sets new cookie.
Tab 2: stores new JWT in memory.
Both tabs are now authenticated with fresh tokens.
Result: Two sequential refresh requests. This is correct and safe.
Note: If Tab 2 tried to refresh with T1 (old cookie), the server would detect
replay and revoke the family. The Web Lock prevents this: Tab 2 waits until
Tab 1's refresh is complete, and by that time the browser's HttpOnly cookie
has been updated to T2 (by Tab 1's server response).
```

**Scenario C — Lost HTTP response after DB commit (the unavoidable case):**
```
Tab 1 performs refresh. Server commits T1→T2 rotation. HTTP response lost.
Tab 1 receives no response (network error). The Web Lock is released when the
async callback throws or times out.
Tab 2 (or Tab 1 on retry) attempts to refresh using the same old cookie (T1).
Server: T1 is revoked. Server revokes entire family. Returns 401.
Both tabs must re-authenticate (login page).

Consequence: This is a known, unavoidable limitation of strict rotation.
Mitigation: The Web Locks API reduces the frequency by ensuring only one
tab attempts a refresh at a time. The lost-response case requires the
network to drop a committed response — this is rare but possible.
For a banking compliance platform, forced re-login on network failure
is acceptable and preferable to weakening the rotation policy.
```

**Scenario D — Web Locks API unavailable:**
```
Availability check: if (!navigator.locks) { ... }

Fallback behavior:
  - Each tab manages its own in-memory refresh state.
  - Within a tab, TanStack Query single-flight prevents duplicate refreshes.
  - Across tabs: no coordination. If two tabs refresh simultaneously,
    one will trigger family revocation and both will be forced to re-login.
  - This fallback is documented as a known degraded-mode behavior.
  - The compliance platform's target browsers (Chrome, Firefox, Edge, Safari 15.4+)
    all support the Web Locks API; this fallback covers only legacy browsers
    or private browsing modes that restrict the API.
  - In degraded mode, users may experience unexpected logouts in multi-tab scenarios.
    A banner ("Please use a single tab for this session") can be shown when
    navigator.locks is unavailable.
```

**Scenario E — AbortSignal timeout for Web Lock acquisition:**
```
If the lock cannot be acquired within 10 seconds (possible if the holder
is stuck due to a network hang), the lock request is aborted.
The aborting tab returns 401 to the user and redirects to the login page.
This prevents indefinite waiting if a tab crashes while holding the lock.
```

### 5.5 TanStack Query Configuration

TanStack Query handles within-tab query deduplication and retry. Configuration:

```
queryClient configuration (specification, not code):
  defaultOptions.queries.retry: false for auth-related queries
    (do not retry 401s automatically; let the auth layer handle them)
  defaultOptions.queries.staleTime: depends on endpoint
  
onError global handler:
  If status === 401 and not on /auth/login route:
    trigger Web Lock refresh flow
  If refresh fails (family revoked):
    redirect to /login
```

TanStack Query does NOT automatically deduplicate refresh requests across different components in different React trees. The Web Lock is the cross-component, cross-tab deduplication mechanism.

### 5.6 Summary: What Each Layer Prevents

| Scenario | Prevented by | Remaining risk |
|---|---|---|
| Same-tab duplicate refresh | Web Lock (queuing) | None |
| Cross-tab duplicate refresh (most cases) | Web Lock (cross-tab mutex) | Lost HTTP response case |
| Cross-tab, Web Locks unavailable | None | Both tabs may refresh simultaneously |
| Attacker replay of rotated token | Server strict rotation | None (server always revokes) |
| Lost HTTP response | None (accepted limitation) | User must re-login |

---

## 6. FINAL ARCHITECTURE OVERVIEW

```
┌─────────────────────────────────────────────────────────────────────┐
│          Browser (React SPA, Vite, TypeScript, shadcn/ui)           │
│  Web Locks API (cross-tab mutex) + BroadcastChannel (notification)  │
│  TanStack Query (within-tab dedup) + React Hook Form + Zod          │
└──────────────────────────┬──────────────────────────────────────────┘
                           │ HTTPS  (via Vercel rewrite proxy in production)
                           │ Access token: Authorization: Bearer header (memory only)
                           │ Refresh token: HttpOnly cookie (SameSite=Strict)
┌──────────────────────────▼──────────────────────────────────────────┐
│                        FastAPI Backend                               │
│  JWT middleware → Membership validation → RBAC dependency           │
│  Pydantic v2 · SQLAlchemy 2.x · Psycopg 3 async                   │
└──────┬──────────────────┬──────────────────────────────────────────┘
       │                  │
┌──────▼──────┐   ┌───────▼──────────────────────────────────────────┐
│ PostgreSQL  │   │               Redis                               │
│ + pgvector  │   │  Celery broker · rate-limit counters              │
│ 7 sec-def   │   │  (JWT denylist in Phase 4+)                       │
│ functions   │   └───────────────────┬──────────────────────────────┘
│ RLS on all  │                       │
│ tenant tbl  │   ┌────────────────────▼─────────────────────────────┐
└─────────────┘   │               Celery Workers                     │
                  │  Document ingestion · AI graphs (Phase 2+)       │
                  └──────────────────────────────────────────────────┘
```

**Deployment (production, free tier):**
- Frontend: Vercel (static SPA) with rewrites proxying `/api/*` to Render
- Backend: Render free tier (FastAPI)
- Database: Supabase free tier (PostgreSQL 15+)
- Redis: Upstash free tier
- Object storage: Cloudflare R2 free tier (Phase 2+)
- Ollama: local only (no free hosting available for LLM inference)

---

## 7. FINAL DATABASE SCHEMA AND RELATIONSHIP CORRECTIONS

### 7.1 Corrections from Phase 0.8

| Table | Correction |
|---|---|
| `refresh_tokens` | `organization_id` column **retained** (denormalized; enforced by composite FK) |
| `refresh_token_families` | `UNIQUE(organization_id, family_id)` added for composite FK support |
| `refresh_tokens` | Composite FK `(organization_id, family_id) → families(organization_id, family_id)` added |
| `refresh_tokens` | `trg_refresh_tokens_check_family_active` trigger added |
| All org-domain parent tables | `UNIQUE(organization_id, id)` confirmed required for composite FK children |

### 7.2 Schema Domains

**Shared regulatory domain** (no `organization_id`; RLS write-restricted to `regulaflow_platform`):
- `regulatory_documents`
- `document_versions`
- `document_chunks` (with `page_start`, `page_end`, `section_reference`, `embedding vector(384)`)
- `regulatory_circulars`
- `regulatory_requirements`
- `regulatory_relationships`

**Auth and membership domain**:
- `organizations` (no RLS; tenant anchor)
- `users` (no RLS; global identity; `hashed_password` column-grant restricted)
- `organization_memberships` (RLS: `pol_app_tenant`)
- `roles` (RLS; `UNIQUE(organization_id, name)`, `UNIQUE(organization_id, id)`)
- `permissions` (global catalogue; SELECT only)
- `role_permissions` (RLS; composite FK on role)
- `membership_roles` (RLS; composite FKs on membership and role)
- `refresh_token_families` (RLS: `pol_app_tenant`)
- `refresh_tokens` (RLS: `pol_app_tenant`; denormalized `organization_id`)

**Organizational compliance domain** (all with RLS: `pol_app_tenant`):
- `departments`, `products`, `processes`
- `policies`, `policy_versions`
- `controls`
- `regulatory_obligations`
- `obligation_control_mappings`
- `compliance_assessments`
- `compliance_gaps`
- `remediation_tasks`
- `evidence`
- `approval_requests`, `approval_history`
- `agent_runs`, `agent_steps`
- `audit_logs`

### 7.3 Cross-Domain Reference Pattern

```
regulatory_requirements (shared, no org_id)
        ↑  referenced by simple FK
regulatory_obligations (tenant, has org_id)
        ↑  referenced by composite FK (org_id, obligation_id)
compliance_assessments (tenant, has org_id)
```

Shared tables are referenced by simple FK from tenant tables. Tenant tables reference other tenant tables via composite `(organization_id, id)` FKs. This prevents cross-tenant references at the database level.

### 7.4 Composite FK Requirements

The following parent tables require `UNIQUE(organization_id, id)` for child composite FKs:

| Parent table | Child tables using composite FK |
|---|---|
| `roles` | `role_permissions`, `membership_roles` |
| `organization_memberships` | `membership_roles` |
| `refresh_token_families` | `refresh_tokens` |
| `departments` | `processes`, `controls`, `remediation_tasks`, `regulatory_obligations` |
| `products` | `regulatory_obligations` |
| `policies` | `policy_versions` |
| `controls` | `obligation_control_mappings` |
| `regulatory_obligations` | `obligation_control_mappings`, `compliance_assessments` |
| `compliance_assessments` | `compliance_gaps`, `evidence`, `approval_requests` |
| `compliance_gaps` | `remediation_tasks` |
| `approval_requests` | `approval_history` |
| `agent_runs` | `agent_steps` |

---

## 8. COMPLETE RLS POLICY MATRIX

### Policy Naming Convention

- `pol_owner_bypass` — permissive; `TO regulaflow_owner`; `USING (true)`
- `pol_app_tenant` — permissive; `TO regulaflow_app`; `USING (org_id = current_setting(...)::uuid)`
- `pol_platform_all` — permissive; `TO regulaflow_platform`; `USING (true)` (shared tables only)
- `pol_app_read` — permissive; `TO regulaflow_app`; `FOR SELECT USING (true)` (shared tables)
- `pol_app_insert` — permissive; `TO regulaflow_app`; `FOR INSERT WITH CHECK (org_id = ...)`
- `pol_audit_reader_select` — permissive; `TO regulaflow_audit_reader`; `FOR SELECT` with tenant scope
- `pol_platform_insert` — permissive; `TO regulaflow_platform`; `FOR INSERT WITH CHECK (true)`

### Key: Policy Evaluation Rule

Access is granted when: (at least one PERMISSIVE policy USING = TRUE) AND (all RESTRICTIVE policies USING = TRUE).  
If no permissive policy applies → no access (default-deny).  
No restrictive policies are used in this design — the permissive policies are themselves narrowly scoped.

| Table | Shared/Tenant | RLS | FORCE RLS | Policies | SELECT | INSERT | UPDATE | DELETE | Notes |
|---|---|---|---|---|---|---|---|---|---|
| `regulatory_documents` | Shared | ✅ | ✅ | `pol_owner_bypass`, `pol_platform_all`, `pol_app_read` | app: yes (read-only) | app: no; platform: yes | app: no; platform: yes | app: no; platform: yes | — |
| `document_versions` | Shared | ✅ | ✅ | Same as above | Same | Same | Same | Same | — |
| `document_chunks` | Shared | ✅ | ✅ | Same as above | Same | Same | Same | Same | — |
| `regulatory_circulars` | Shared | ✅ | ✅ | Same as above | Same | Same | Same | Same | — |
| `regulatory_requirements` | Shared | ✅ | ✅ | Same as above | Same | Same | Same | Same | `reference_code` NOT NULL |
| `regulatory_relationships` | Shared | ✅ | ✅ | Same as above | Same | Same | Same | Same | — |
| `permissions` | Global | ✅ | ✅ | `pol_owner_bypass`, `pol_app_read` | app: yes | app: no | app: no | app: no | — |
| `organizations` | Anchor | No RLS | No | n/a | app: yes (column grant) | via function only | limited column grant | no | No RLS by design |
| `users` | Global | No RLS | No | n/a | column grant | via function only | limited column grant | no | No RLS by design |
| `organization_memberships` | Tenant | ✅ | ✅ | `pol_owner_bypass`, `pol_app_tenant` | app: tenant-scoped | app: tenant-scoped | app: tenant-scoped | app: no | Pre-auth via sec-definer |
| `roles` | Tenant | ✅ | ✅ | `pol_owner_bypass`, `pol_app_tenant` | tenant-scoped | tenant-scoped | tenant-scoped | tenant-scoped | — |
| `role_permissions` | Tenant | ✅ | ✅ | `pol_owner_bypass`, `pol_app_tenant` | tenant-scoped | tenant-scoped | tenant-scoped | tenant-scoped | Composite FK |
| `membership_roles` | Tenant | ✅ | ✅ | `pol_owner_bypass`, `pol_app_tenant` | tenant-scoped | tenant-scoped | tenant-scoped | tenant-scoped | Composite FKs |
| `refresh_token_families` | Tenant | ✅ | ✅ | `pol_owner_bypass`, `pol_app_tenant` | tenant-scoped | tenant-scoped | tenant-scoped | no | Pre-auth via sec-definer |
| `refresh_tokens` | Tenant | ✅ | ✅ | `pol_owner_bypass`, `pol_app_tenant` | tenant-scoped | tenant-scoped | tenant-scoped | no | Denormalized org_id; composite FK |
| `departments` | Tenant | ✅ | ✅ | `pol_owner_bypass`, `pol_app_tenant` | tenant-scoped | tenant-scoped | tenant-scoped | tenant-scoped | — |
| `products` | Tenant | ✅ | ✅ | `pol_owner_bypass`, `pol_app_tenant` | tenant-scoped | tenant-scoped | tenant-scoped | tenant-scoped | — |
| `processes` | Tenant | ✅ | ✅ | `pol_owner_bypass`, `pol_app_tenant` | tenant-scoped | tenant-scoped | tenant-scoped | tenant-scoped | — |
| `policies` | Tenant | ✅ | ✅ | `pol_owner_bypass`, `pol_app_tenant` | tenant-scoped | tenant-scoped | tenant-scoped | tenant-scoped | — |
| `policy_versions` | Tenant | ✅ | ✅ | `pol_owner_bypass`, `pol_app_tenant` | tenant-scoped | tenant-scoped | tenant-scoped | tenant-scoped | Composite FK |
| `controls` | Tenant | ✅ | ✅ | `pol_owner_bypass`, `pol_app_tenant` | tenant-scoped | tenant-scoped | tenant-scoped | tenant-scoped | — |
| `regulatory_obligations` | Tenant | ✅ | ✅ | `pol_owner_bypass`, `pol_app_tenant` | tenant-scoped | tenant-scoped | tenant-scoped | tenant-scoped | FK to shared requirements |
| `obligation_control_mappings` | Tenant | ✅ | ✅ | `pol_owner_bypass`, `pol_app_tenant` | tenant-scoped | tenant-scoped | tenant-scoped | tenant-scoped | Composite FKs |
| `compliance_assessments` | Tenant | ✅ | ✅ | `pol_owner_bypass`, `pol_app_tenant` | tenant-scoped | tenant-scoped | tenant-scoped | tenant-scoped | — |
| `compliance_gaps` | Tenant | ✅ | ✅ | `pol_owner_bypass`, `pol_app_tenant` | tenant-scoped | tenant-scoped | tenant-scoped | tenant-scoped | FK to shared requirements |
| `remediation_tasks` | Tenant | ✅ | ✅ | `pol_owner_bypass`, `pol_app_tenant` | tenant-scoped | tenant-scoped | tenant-scoped | tenant-scoped | — |
| `evidence` | Tenant | ✅ | ✅ | `pol_owner_bypass`, `pol_app_tenant` | tenant-scoped | tenant-scoped | tenant-scoped | tenant-scoped | — |
| `approval_requests` | Tenant | ✅ | ✅ | `pol_owner_bypass`, `pol_app_tenant` | tenant-scoped | tenant-scoped | tenant-scoped | tenant-scoped | CHECK(requester ≠ assignee) |
| `approval_history` | Tenant | ✅ | ✅ | `pol_owner_bypass`, `pol_app_tenant` | tenant-scoped | tenant-scoped | no | no | Composite FK |
| `agent_runs` | Tenant/Shared | ✅ | ✅ | `pol_owner_bypass`, `pol_app_tenant` (non-null org), `pol_platform_shared` (null org) | tenant-scoped | tenant-scoped | tenant-scoped | no | Nullable org_id |
| `agent_steps` | Tenant/Shared | ✅ | ✅ | Same as agent_runs | tenant-scoped | tenant-scoped | tenant-scoped | no | Trigger validates parent org |
| `audit_logs` | Tenant/System | ✅ | ✅ | `pol_owner_bypass`, `pol_app_insert`, `pol_platform_insert`, `pol_audit_reader_select` | audit_reader: tenant-scoped | app: tenant-scoped (IS NOT NULL org); platform: any | no | no | Append-only |

---

## 9. DATABASE ROLE AND PRIVILEGE MATRIX

### Role Definitions

| Role | SUPERUSER | LOGIN | INHERIT | BYPASSRLS | Owns tables | Purpose |
|---|---|---|---|---|---|---|
| `postgres` | Yes | Yes | Yes | Yes (implicit) | No | Initial setup only; never used by application |
| `regulaflow_owner` | No | No | Yes | No (FORCE RLS applies with owner bypass policy) | Yes — all application tables | Table owner; migration DDL; sec-definer function owner |
| `regulaflow_migrate` | No | Yes | No | No | No | Alembic migrations; `SET ROLE regulaflow_owner` for DDL |
| `regulaflow_app` | No | Yes | No | **No** | No | FastAPI runtime; Celery workers |
| `regulaflow_platform` | No | Yes | No | No | No | Document ingestion pipeline; shared regulatory content |
| `regulaflow_audit_reader` | No | Yes | No | No | No | Audit log read access only |

### FORCE ROW LEVEL SECURITY Behavior

`FORCE ROW LEVEL SECURITY` subjects the table owner (`regulaflow_owner`) to RLS policies. Without it, the owner bypasses RLS by default. With it, `regulaflow_owner` is subject to policies but is explicitly granted unrestricted access via `pol_owner_bypass` (permissive, `USING (true)`). This means:
- `regulaflow_owner` can access all rows (via its bypass policy).
- `regulaflow_app` is restricted to tenant-scoped rows (via `pol_app_tenant`).
- `regulaflow_platform` is restricted to its explicitly defined policies.
- Superusers always bypass RLS (this cannot be changed).

### Application Role (`regulaflow_app`) Grants

```sql
-- Schema: USAGE only, not CREATE
REVOKE CREATE ON SCHEMA regulaflow FROM regulaflow_app;
GRANT USAGE ON SCHEMA regulaflow TO regulaflow_app;

-- users (no RLS; restricted column access):
GRANT SELECT (id, email, full_name, is_active, default_organization_id,
              last_login_at, created_at, updated_at)
  ON regulaflow.users TO regulaflow_app;
GRANT UPDATE (full_name, default_organization_id, last_login_at, updated_at)
  ON regulaflow.users TO regulaflow_app;
GRANT INSERT ON regulaflow.users TO regulaflow_app;
-- hashed_password: not granted; accessible only via verify_user_credentials()
-- is_active: not in UPDATE grant; accessible only via deactivate_user()

-- organizations (no RLS; restricted access):
GRANT SELECT ON regulaflow.organizations TO regulaflow_app;
GRANT UPDATE (name, settings, updated_at) ON regulaflow.organizations TO regulaflow_app;
-- INSERT: via create_organization_with_membership() function only
-- is_active UPDATE: via deactivate_organization() function only

-- All organizational domain tables: full DML (RLS restricts to tenant scope)
GRANT SELECT, INSERT, UPDATE, DELETE ON [all org-domain tables] TO regulaflow_app;

-- Shared regulatory tables: SELECT only
GRANT SELECT ON [all shared regulatory tables] TO regulaflow_app;

-- audit_logs: INSERT only (no SELECT; SELECT via audit_reader role)
GRANT INSERT ON regulaflow.audit_logs TO regulaflow_app;
```

---

## 10. AUTHENTICATION AND REFRESH-TOKEN TRANSACTION FLOWS

### 10.1 Login Flow

```
1. Client → POST /api/v1/auth/login {email, password}
   (no JWT, no tenant context)

2. Backend: CALL verify_user_credentials(email)
   → {user_id, hashed_password, full_name, is_active}
   If zero rows or is_active=FALSE: return 401

3. Argon2id comparison in Python. If mismatch: return 401.

4. CALL get_user_memberships(user_id, user_id)
   → [{membership_id, org_id, org_name, role_names, joined_at}]
   If empty: return 403 "No active memberships"

5. Select default org:
   - If exactly one membership: use it.
   - If multiple: use users.default_organization_id if set and valid.
   - If none selected: return list of memberships for client selection.

6. BEGIN TRANSACTION:
   SET LOCAL app.current_organization_id = :org_id
   
   INSERT INTO refresh_token_families
     (family_id, organization_id, user_id, membership_id)
     VALUES (gen_random_uuid(), :org_id, :user_id, :membership_id)
   
   new_raw = secrets.token_bytes(32)
   new_hash = SHA-256(new_raw)
   INSERT INTO refresh_tokens
     (family_id, organization_id, token_hash, rotation_counter, expires_at)
     VALUES (:family_id, :org_id, :new_hash, 0, now()+7days)
   
   INSERT INTO audit_logs (action='auth.login_success', ...)
   
   COMMIT

7. Issue JWT:
   {sub: user_id, org: org_id, membership_id: membership_id,
    roles: [...], permissions: [...], jti: uuid, exp: now+15min}

8. Set HttpOnly cookie: rf_token=<raw_token>
   HttpOnly; Secure (prod); SameSite=Strict; Path=/api/v1/auth; Max-Age=604800

9. Return 200 {access_token: <jwt>}
```

### 10.2 Authenticated Request Flow

```
1. Client → API request with Authorization: Bearer <access_token>
   (HttpOnly cookie is sent automatically on same-origin requests)

2. JWT middleware: verify signature, expiry, extract {sub, org, membership_id, permissions}

3. Membership validation dependency:
   CALL validate_membership(:membership_id, :user_id, :org_id)
   If FALSE: return 403 "Membership inactive or invalid"

4. BEGIN TRANSACTION:
   SET LOCAL app.current_organization_id = :org_id
   -- All subsequent queries are RLS-restricted to this tenant.

5. RBAC permission check (from JWT claims).
   For elevated operations: re-query DB roles.

6. Execute business logic.

7. Write audit log in-transaction.

8. COMMIT.
```

### 10.3 Token Rotation Flow

See Section 3.4 Sequence 1 for the complete token rotation transaction.

### 10.4 `set_config` vs `SET LOCAL`

Both are equivalent:
- `SET LOCAL app.current_organization_id = :value` (SQL command)
- `SELECT set_config('app.current_organization_id', :value, true)` (function; `is_local=true`)

The function form is preferred in SQLAlchemy event listeners (`after_begin`) because it integrates cleanly with parameterized queries. Both are transaction-scoped and reset automatically at transaction end.

---

## 11. BROWSER COORDINATION DESIGN

See Section 5 for the complete design. Summary:

| Mechanism | Purpose | Scope |
|---|---|---|
| Web Locks API (exclusive lock) | Mutual exclusion for refresh | Cross-tab, same origin |
| BroadcastChannel | Notification that refresh occurred | Cross-tab, same origin |
| TanStack Query deduplication | Prevents duplicate API calls | Within a single React tree |
| In-memory JWT storage | Prevents persistent token exposure | Per-tab |
| HttpOnly cookie | Secure refresh credential | Browser-managed, all tabs |
| AbortSignal (10s timeout) | Prevents indefinite lock waiting | Per refresh attempt |
| `navigator.locks` availability check | Feature detection | Per-session |

---

## 12. SECURITY-DEFINER FUNCTION INVENTORY

All functions: owner = `regulaflow_owner`; `SECURITY DEFINER`; `SET search_path = regulaflow, pg_catalog, pg_temp`; schema-qualified references; EXECUTE from PUBLIC revoked in same transaction as CREATE.

| # | Function | Purpose | Args | Returns | Modifies | Tenant context required | Trust boundary |
|---|---|---|---|---|---|---|---|
| 1 | `get_user_memberships` | Load user memberships at login | `(p_user_id UUID, p_calling_user_id UUID)` | Table of memberships + roles | No (STABLE) | No (pre-auth) | App-enforced: both args are app-supplied |
| 2 | `validate_membership` | Per-request membership liveness | `(p_membership_id UUID, p_user_id UUID, p_organization_id UUID)` | BOOLEAN | No (STABLE) | No (called before SET LOCAL) | App-enforced: all args app-supplied |
| 3 | `lookup_refresh_token_with_family` | Pre-auth token + family lookup | `(p_token_hash TEXT)` | Token + family record | No (STABLE) | No (pre-auth) | Hash uniqueness guarantees single row |
| 4 | `verify_user_credentials` | Login credential lookup | `(p_email TEXT)` | {user_id, hashed_password, full_name, is_active} | No (STABLE) | No (pre-auth) | App-enforced: hashed_password in memory only; never logged |
| 5 | `write_security_audit_event` | Out-of-transaction security event | `(p_action TEXT, p_actor_id UUID, p_organization_id UUID, p_ip TEXT, p_detail JSONB)` | VOID | Yes (VOLATILE) | No (security events may be pre-auth) | p_action must be in allowlist; attribution is app-enforced |
| 6 | `deactivate_user` | Controlled deactivation | `(p_target UUID, p_requesting UUID, p_org UUID)` | VOID | Yes (VOLATILE) | Yes (SET LOCAL inside function) | Role check is app-enforced; function provides defense-in-depth |
| 7 | `create_organization_with_membership` | Atomic org+user+membership+roles | `(org_name TEXT, org_slug TEXT, user_email TEXT, hashed_password TEXT)` | {org_id, user_id, membership_id} | Yes (VOLATILE) | No (creates the tenant context) | Input validation required; org_slug uniqueness enforced by DB |

**Critical: Functions do not create autonomous transactions.**  
A SECURITY DEFINER function called within a transaction participates in that transaction. Only `write_security_audit_event`, which must survive a business transaction rollback, must be called on a **separate database connection** in autocommit mode.

**`get_user_memberships` enumeration risk:**  
If the application passes an arbitrary `p_user_id` without prior authentication, the function returns that user's memberships. The `p_calling_user_id` check provides documentation intent but is not a database-enforced security boundary. The primary control is FastAPI: the endpoint only accepts `p_user_id = jwt.sub` after JWT verification. A compromised application process can enumerate memberships — this is a standard, documented web application limitation.

---

## 13. AUDIT ARCHITECTURE

### 13.1 Write Paths

| Write path | Mechanism | Atomicity | Use case |
|---|---|---|---|
| Tenant business events | `INSERT INTO audit_logs` within the business transaction | Atomic with business change | Obligation updated, assessment created, etc. |
| Security events (pre-auth or post-rollback) | `write_security_audit_event` on a separate connection in autocommit | Independent of business transaction | Failed login, replay detected, family revoked |

### 13.2 Database Guarantees

| Property | Guarantee | Mechanism |
|---|---|---|
| `organization_id` matches current tenant | DB-enforced | RLS `pol_app_insert` WITH CHECK |
| App role cannot insert `org_id = NULL` | DB-enforced | RLS WITH CHECK includes `IS NOT NULL` |
| No UPDATE or DELETE by app role | DB-enforced | Grant table: INSERT only for `regulaflow_app` |
| Tenant-scoped read access | DB-enforced | RLS `pol_audit_reader_select` on `regulaflow_audit_reader` |

### 13.3 Application-Enforced Properties

| Property | Mechanism | Layer |
|---|---|---|
| `actor_id` matches the authenticated user | FastAPI sets `actor_id = jwt.sub` | Application-enforced |
| `action` string is accurate | FastAPI middleware writes correct action | Application-enforced |
| Audit write failure during critical operations | Business transaction rolls back; logged to stdout | Application-enforced |

### 13.4 Audit Failure Behavior

- In-transaction audit write failure: the entire business transaction rolls back. No partial state. The operation must be retried. This is correct — a business change without an audit record is worse than no change.
- Out-of-transaction security event failure: the HTTP response is returned (401 or 403). The security event is logged to stdout as fallback. The client is not informed of the audit failure.

---

## 14. REGULATORY PROVENANCE ARCHITECTURE

### 14.1 Date Model (confirmed from prior phases)

| Column | Table | Meaning | NULL allowed? |
|---|---|---|---|
| `publication_date` | `regulatory_documents` | Official publication date | Yes — unknown until verified |
| `effective_date` | `regulatory_documents` | Legal effective date | **Yes — unknown dates stay NULL** |
| `amendment_date` | `regulatory_documents` | Most recent amendment | Yes |
| `superseded_date` | `regulatory_documents` | Supersession date | Yes |
| `withdrawal_date` | `regulatory_documents` | Withdrawal/repeal date | Yes |
| `ingested_at` | `regulatory_documents` | Platform ingestion timestamp | No — `DEFAULT now()` |
| `version_created_at` | `document_versions` | Platform version record creation | No — `DEFAULT now()` |
| `superseded_at` | `document_versions` | When this version was superseded | Yes — NULL if current |

**Unknown legal effective dates remain NULL. The platform never invents effective dates.**

### 14.2 Source Citations

Each `document_chunks` row carries:
- `document_version_id` → chain to `regulatory_documents`
- `page_start` and `page_end` (integer page numbers, 1-based)
- `section_reference` (nullable text, e.g., "§3.2(a)")
- `chunk_index` for ordered reconstruction
- `token_count` (measured at chunking time using the same tokenizer as the embedding model)

A complete citation resolves to:
```
{issuing_body} {reference_number} — {title}
Published: {publication_date or "unknown"}
Effective: {effective_date or "unknown"}
Version: {version_number}
Page(s): {page_start}–{page_end}
Section: {section_reference or N/A}
Source: {source_url}
```

### 14.3 Embedding Dimensions (confirmed from Phase 0.3)

Model: `sentence-transformers/all-MiniLM-L6-v2`  
`word_embedding_dimension`: 384 (from `1_Pooling/config.json`)  
`max_seq_length` (Sentence Transformers runtime): 256 (from `sentence_bert_config.json`)  
Chunk target: 220 tokens (leaves 36 for `[CLS]`, `[SEP]`, safety margin)  
pgvector column type: `vector(384)`

### 14.4 Requirement Version History

Each `regulatory_requirements` row chains via `previous_version_id` (self-referencing FK). `is_current = TRUE` for the latest version. Partial unique index on `(regulatory_document_id, reference_code) WHERE is_current = TRUE` enforces at-most-one-current constraint. `reference_code` is NOT NULL.

### 14.5 Copyright and IP Notice

`regulatory_documents.copyright_notice` stores the verbatim IP notice.  
`is_public_domain` defaults to `FALSE`. RBI documents are publicly accessible under India's official government publication framework, but "publicly accessible" ≠ "public domain." Platform administrators explicitly set `is_public_domain = TRUE` after legal review. The platform never infers this.

---

## 15. PSYCOPG 3 AND SQLALCHEMY CONFIGURATION

### 15.1 Verified Package Facts

| Property | Value | Source |
|---|---|---|
| Package | `psycopg[binary]` | PyPI |
| Version (as of Phase 0.9) | 3.3.11 | PyPI (retrieved Phase 0.8 session) |
| `requires_python` | `>=3.10` | PyPI metadata |
| Python 3.11.9 compatible | ✅ | Confirmed |

### 15.2 `prepare_threshold` Behavior (corrected)

| Setting | Behavior |
|---|---|
| `prepare_threshold = None` | **Disables** automatic prepared statements entirely |
| `prepare_threshold = 0` | Prepares statements **immediately** on first execution |
| `prepare_threshold = N` (default 5) | Auto-prepares after N executions on the same connection |

**For direct PostgreSQL (development, no pooler):** Use default (`prepare_threshold = 5`). Prepared statements improve performance.  
**For Supabase (uses PgBouncer in transaction-pooling mode):** Use `prepare_threshold = None`. PgBouncer in transaction-pooling mode does not support prepared statements unless PgBouncer ≥ 1.22 with `max_prepared_statements > 0` and libpq ≥ 17 — which cannot be assumed on Supabase free tier.

### 15.3 SQLAlchemy URLs

```
Async application engine:
  postgresql+psycopg_async://regulaflow_app:PWD@postgres:5432/regulaflow

Sync Alembic engine:
  postgresql+psycopg://regulaflow_migrate:PWD@postgres:5432/regulaflow

Sync audit reader pool:
  postgresql+psycopg://regulaflow_audit_reader:PWD@postgres:5432/regulaflow
```

### 15.4 Tenant Context Setup per Transaction

SQLAlchemy event listener on `after_begin`:

```python
# Specification — describes configuration intent, not implementation code:
# @event.listens_for(async_session_factory, "after_begin")
# async def set_tenant_context(session, transaction, connection):
#     org_id = current_org_id_context_var.get(None)
#     if org_id:
#         await connection.execute(
#             text("SELECT set_config('app.current_organization_id', :org_id, true)"),
#             {"org_id": str(org_id)}
#         )
```

`set_config(..., true)` with `is_local=true` is equivalent to `SET LOCAL`. The value is transaction-scoped and resets automatically at transaction end. This is confirmed from PostgreSQL 16 documentation (retrieved this session).

### 15.5 Connection Pool Reset

When connections return to the pool, the search_path may have been modified. The pool reset hook issues `DISCARD ALL` or at minimum `RESET search_path` to restore session defaults. This prevents search_path modification from persisting across pooled connections.

### 15.6 `app.current_organization_id` Cleanup

`SET LOCAL` / `set_config(..., true)` is transaction-scoped. When the transaction ends (commit or rollback), the value is automatically reset. No explicit cleanup is needed within the transaction. Pool reset handles the case where a connection is returned outside a transaction context.

---

## 16. COMPLETE TEST MATRIX

**Test status notation:**  
- `[PROPOSED]` — test design is specified; not yet executed  
- `[PENDING IMPL]` — requires Phase 1 or later implementation before execution  

No test in this matrix has been executed. All tests are proposed.

### 16.1 RLS Tests

| ID | Purpose | Setup | Expected result | Property | Layer |
|---|---|---|---|---|---|
| RLS-01 | Tenant A cannot read Tenant B data | Connect as `regulaflow_app`; set Org A context; query org-domain table | Only Org A rows returned | Tenant isolation | DB (RLS) `[PROPOSED]` |
| RLS-02 | Tenant A cannot insert Tenant B data | Connect as `regulaflow_app`; set Org A context; INSERT with Org B org_id | RLS WITH CHECK violation | Tenant isolation | DB (RLS) `[PROPOSED]` |
| RLS-03 | No context denies access | Connect as `regulaflow_app`; no SET LOCAL; SELECT org-domain table | 0 rows | Missing context → empty | DB (RLS) `[PROPOSED]` |
| RLS-04 | Runtime role cannot bypass RLS | Connect as `regulaflow_app`; verify no BYPASSRLS attribute | SELECT pg_roles WHERE rolname = 'regulaflow_app' AND rolbypassrls = FALSE | Least privilege | DB `[PROPOSED]` |
| RLS-05 | Platform role cannot access tenant data | Connect as `regulaflow_platform`; set any context; SELECT from regulatory_obligations | 0 rows | Platform isolation | DB (RLS) `[PROPOSED]` |
| RLS-06 | Audit reader cannot read another tenant | Connect as `regulaflow_audit_reader`; set Org A context; SELECT audit_logs WHERE org=Org B | 0 rows | Audit isolation | DB (RLS) `[PROPOSED]` |
| RLS-07 | Audit reader cannot read system events | Connect as `regulaflow_audit_reader`; set any org context; SELECT audit_logs WHERE org IS NULL | 0 rows | System event restriction | DB (RLS) `[PROPOSED]` |
| RLS-08 | App role cannot INSERT audit with wrong org | Connect as `regulaflow_app`; Org A context; INSERT audit_logs with org=Org B | RLS WITH CHECK violation | Audit integrity | DB (RLS) `[PROPOSED]` |
| RLS-09 | App role cannot INSERT audit with NULL org | Connect as `regulaflow_app`; Org A context; INSERT audit_logs with org=NULL | RLS WITH CHECK violation | System event write path | DB (RLS) `[PROPOSED]` |
| RLS-10 | Shared table is read-only for app | Connect as `regulaflow_app`; INSERT regulatory_documents | ERROR: permission denied | Shared write restriction | DB (grant + RLS) `[PROPOSED]` |

### 16.2 Tenant Integrity Tests

| ID | Purpose | Setup | Expected result | Property | Layer |
|---|---|---|---|---|---|
| TI-01 | Cross-tenant FK rejection | Org A context; INSERT obligation_control_mappings with Org B control_id | Composite FK violation | Cross-tenant FK | DB (FK) `[PROPOSED]` |
| TI-02 | Cross-org role assignment rejection | Org A context; INSERT membership_roles with Org B role_id | Composite FK violation | Role scoping | DB (FK) `[PROPOSED]` |
| TI-03 | Cross-org approval history rejection | Org A context; INSERT approval_history with Org B approval_request_id | Composite FK violation | Approval integrity | DB (FK) `[PROPOSED]` |
| TI-04 | Cross-org agent step rejection | INSERT agent_steps with org_id mismatch to agent_run | Trigger exception | Agent step integrity | DB (trigger) `[PROPOSED]` |
| TI-05 | Refresh token org matches family | INSERT refresh_tokens with org_id differing from family | Composite FK violation | Token family integrity | DB (FK) `[PROPOSED]` |
| TI-06 | Cannot insert token into revoked family | Revoke family; attempt INSERT into refresh_tokens | Trigger exception | Revocation integrity | DB (trigger) `[PROPOSED]` |
| TI-07 | Approval self-assignment rejected | INSERT approval_requests with requested_by = assigned_to | CHECK constraint violation | Separation of duties | DB (CHECK) `[PROPOSED]` |
| TI-08 | Evidence must have at least one parent | INSERT evidence with both obligation_id and assessment_id NULL | CHECK constraint violation | Evidence integrity | DB (CHECK) `[PROPOSED]` |

### 16.3 Authentication Tests

| ID | Purpose | Setup | Expected result | Property | Layer |
|---|---|---|---|---|---|
| AT-01 | Invalid credentials | POST /auth/login with wrong password | 401 | Credential verification | App `[PROPOSED]` |
| AT-02 | Inactive user | Login with is_active=FALSE user | 401 | User state | App `[PROPOSED]` |
| AT-03 | Inactive membership | Valid JWT with deactivated membership | 403 | Membership validation | App (sec-definer) `[PROPOSED]` |
| AT-04 | JWT with wrong org claim | Valid JWT but org_id not in user's memberships | 403 | Org claim validation | App `[PROPOSED]` |
| AT-05 | Expired refresh token | Present token with expires_at in past | 401 | Token expiry | App + DB `[PROPOSED]` |
| AT-06 | Normal token rotation | Present valid token; verify T2 issued, T1 revoked | 200 + new cookie; T1.is_revoked=TRUE | Rotation | App + DB `[PROPOSED]` |
| AT-07 | Replay of rotated token | Present T1 after T1→T2 rotation | Family revoked; 401 | Replay detection | App + DB `[PROPOSED]` |
| AT-08 | Concurrent refresh, same token | Two simultaneous requests with T1 | One 200; one 401; family revoked by loser | Concurrency | App + DB `[PROPOSED]` |
| AT-09 | Logout races with refresh | Logout and refresh concurrent on same session | Either order: session terminated | Race safety | App + DB `[PROPOSED]` |
| AT-10 | Membership deactivation races with refresh | Deactivation and refresh concurrent | Either order: session terminated | Deactivation safety | App + DB `[PROPOSED]` |
| AT-11 | DB failure before COMMIT | Simulate connection drop during rotation | T1 unchanged; retry with T1 succeeds | Rollback safety | DB `[PROPOSED]` |
| AT-12 | Family revoked before rotation | Revoke family; then present token from that family | 403 "Session revoked" (family lock check) | Post-lock revalidation | App + DB `[PROPOSED]` |
| AT-13 | Multi-family lock order (ascending UUID) | User with two sessions; deactivate user | No deadlock; both families revoked | Deadlock prevention | App `[PROPOSED]` |

### 16.4 Browser Tests

| ID | Purpose | Setup | Expected result | Property | Layer |
|---|---|---|---|---|---|
| BR-01 | Simultaneous 401 responses, one tab | Two API calls get 401 simultaneously | One refresh request sent; both calls succeed | Single-flight (Web Locks) | Browser `[PROPOSED]` |
| BR-02 | Multiple tabs, Web Locks available | Two tabs both get 401 | Sequential refreshes; no server collision | Cross-tab mutex | Browser (Web Locks) `[PROPOSED]` |
| BR-03 | Web Locks unavailable | Disable navigator.locks; two tabs get 401 | Degraded mode: may cause collision; user shown warning | Fallback behavior | Browser `[PROPOSED]` |
| BR-04 | Lost refresh response | Commit succeeds; response lost; tab retries | Family revoked; user re-authenticates | Strict rotation UX | Server + Browser `[PROPOSED]` |
| BR-05 | Re-authentication fallback | Family revoked | Browser redirects to /login | Auth failure UX | App `[PROPOSED]` |
| BR-06 | Web Lock timeout (10s) | Lock holder hangs | Waiting tab aborts; redirects to /login | Deadlock prevention | Browser `[PROPOSED]` |
| BR-07 | BroadcastChannel notification | Tab 1 refreshes; Tab 2 receives "token_refreshed" | Tab 2 acquires lock, finds valid token, skips refresh | Cross-tab notification | Browser `[PROPOSED]` |

### 16.5 Audit Tests

| ID | Purpose | Setup | Expected result | Property | Layer |
|---|---|---|---|---|---|
| AU-01 | Audit INSERT by app role with correct org | Org A context; INSERT into audit_logs | Succeeds | Tenant insert | DB (RLS) `[PROPOSED]` |
| AU-02 | Audit INSERT with wrong org | Org A context; INSERT with org=Org B | RLS violation | Attribution integrity | DB (RLS) `[PROPOSED]` |
| AU-03 | Business + audit atomicity | Business UPDATE + audit INSERT in one txn; commit | Both rows present | Atomicity | DB `[PROPOSED]` |
| AU-04 | Rollback removes both | Business UPDATE + audit INSERT in one txn; rollback | Neither row present | Atomicity | DB `[PROPOSED]` |
| AU-05 | Security event survives rollback | Separate connection writes security event after main txn rollback | Event row present; business row absent | Pattern B atomicity | App + DB `[PROPOSED]` |
| AU-06 | Audit immutability (UPDATE attempt) | `regulaflow_app` attempts UPDATE on audit_logs | ERROR: permission denied | Append-only | DB (grant) `[PROPOSED]` |
| AU-07 | Audit immutability (DELETE attempt) | `regulaflow_app` attempts DELETE on audit_logs | ERROR: permission denied | Append-only | DB (grant) `[PROPOSED]` |

### 16.6 Architecture Tests

| ID | Purpose | Expected result | Layer |
|---|---|---|---|
| AR-01 | No AI implementation in Phase 1 | No LangGraph, Ollama, or embedding code committed in Phase 1 | Process `[PROPOSED]` |
| AR-02 | No hardcoded RBI obligations | No RBI circular content in Phase 1 schema migrations | Process `[PROPOSED]` |
| AR-03 | No fake AI responses | No mock LLM responses that present fabricated output as genuine AI analysis | Process `[PROPOSED]` |
| AR-04 | No cross-tenant regulatory assessment leakage | Compliance assessments are tenant-scoped; RLS verified | DB (RLS) `[PROPOSED]` |

---

## 17. REMAINING RISKS AND ACCEPTED TRADE-OFFS

### Critical — None Remaining

All critical architectural blockers identified across Phase 0.1 through 0.9 have been resolved.

### Important Before Production

| # | Item | Type | Phase |
|---|---|---|---|
| P-01 | Supabase PgBouncer compatibility: set `prepare_threshold=None` in production env | Deployment config | Phase 6 |
| P-02 | Vercel proxy VV-01 through VV-10 unverified by live test | Deployment verification | Phase 6 |
| P-03 | `deactivate_organization` function not yet formally specified | Schema/function | Phase 2 |
| P-04 | Multi-family lock order (ascending UUID) must be consistently implemented | Implementation discipline | Phase 1 |
| P-05 | `write_security_audit_event` must be called on a separate connection | Implementation discipline | Phase 1 |
| P-06 | Web Locks API fallback behavior: show warning banner when unavailable | Frontend implementation | Phase 1 |
| P-07 | Search-path reset on connection return must be configured | Application config | Phase 1 |
| P-08 | `trg_refresh_tokens_check_family_active` trigger specification must be in Phase 1 DDL | Schema | Phase 1 |

### Accepted Portfolio Limitations

| # | Limitation | Rationale |
|---|---|---|
| L-01 | Strict rotation forces re-login on lost HTTP response | Accepted trade-off for clean security model; rare event; user re-logs in |
| L-02 | Organization name/settings writable by compromised app process (no RLS on organizations table) | Standard web application limitation; audit log captures changes |
| L-03 | Audit actor attribution is application-enforced | Cryptographic audit signing out of scope for portfolio |
| L-04 | `get_user_memberships` enumeration risk if application process is compromised | Standard web application trust model; documented |
| L-05 | Web Locks API unavailable in some private/legacy browser contexts | Degraded mode: single-tab single-flight only; user shown warning |
| L-06 | Ollama LLM inference cannot run on free cloud hosting | AI pipeline runs locally; demo mode shows AI-unavailable indicator |
| L-07 | `deactivate_user` internal role check is defense-in-depth, not independent security control | Primary control is FastAPI RBAC; documented |

---

## 18. PHASE 1 IMPLEMENTATION SCOPE AND PREREQUISITES

### Environment Prerequisites (verify before writing a single line of code)

```
[ ] docker ps                    — Docker Desktop is running
[ ] python --version             — Returns 3.11.9
[ ] node --version               — Returns v22.13.0
[ ] npm --version                — Returns 10.9.2
[ ] git --version                — Returns 2.51.0.windows.1
[ ] dir c:\                      — ≥ 20 GB free disk space (confirmed ~27 GB available)
[ ] GPU check via DxDiag        — Record result; determines Ollama model selection in Phase 2
```

### Phase 1 Scope

Phase 1 establishes the project skeleton, database infrastructure, and development tooling. No authentication workflows, no tenant-facing features, and no AI components are built in Phase 1.

**Repository structure:**
```
regulaflow/
  backend/
    app/
      core/          # config, database, security utilities
      api/           # routers (empty in Phase 1)
      models/        # SQLAlchemy ORM models (Phase 1: schema only)
    alembic/
    tests/
    pyproject.toml   # or requirements.txt
    Dockerfile
  frontend/
    src/
      components/
      hooks/
      pages/
      lib/
    package.json
    vite.config.ts
    tsconfig.json
  infra/
    docker-compose.yml
    docker-compose.override.yml
  docs/
    architecture/    # this report lives here
  .env.example
  .gitignore
  README.md
```

**Backend deliverables (Phase 1):**
- Python virtualenv using `python -m venv .venv`
- `pyproject.toml` or `requirements.txt` with pinned packages (versions verified before install)
- FastAPI application scaffold with lifespan context manager
- SQLAlchemy async engine configured with psycopg3
- Alembic initialized; `alembic.ini` and `env.py` configured for `regulaflow_migrate`
- Database health check (`SELECT 1`) in the lifespan startup
- Redis health check (`PING`) in the lifespan startup
- `GET /api/v1/health` endpoint returning DB and Redis status
- Ruff and MyPy configured; zero violations on empty scaffold
- Pytest configured with asyncio mode; at least one passing test

**What Phase 1 does NOT include:**
- Authentication endpoints
- Security-definer functions
- RLS policies
- Tenant schema tables
- Any AI, ingestion, or compliance logic

**Frontend deliverables (Phase 1):**
- Vite + React + TypeScript scaffold (`npm create vite@latest`)
- Tailwind CSS configured
- shadcn/ui initialized with Button, Input, Card
- `src/lib/apiClient.ts` with Axios instance and base URL from env
- `src/lib/healthCheck.ts` calling `GET /api/v1/health`
- TypeScript strict mode; zero `tsc --noEmit` errors
- Vitest configured; at least one passing component test

**Infrastructure deliverables (Phase 1):**
- `docker-compose.yml` with:
  - `postgres`: `pgvector/pgvector:pg16` image
  - `redis`: `redis:7-alpine`
  - `backend`: custom image (FastAPI)
- `docker-compose.override.yml` for local development overrides
- `.env.example` with all required variables documented
- pgvector extension confirmed loaded: `SELECT extname FROM pg_extension WHERE extname = 'vector'`
- `docker compose up` starts all services without errors

### Phase 1 Acceptance Criteria

| Criterion | Verification method |
|---|---|
| `docker compose up` starts cleanly | Manual observation |
| `GET /api/v1/health` returns 200 with DB and Redis status | HTTP request |
| pgvector extension loaded | `SELECT extname FROM pg_extension WHERE extname = 'vector'` |
| Redis reachable from backend | PING from backend container |
| `ruff check .` returns zero violations | CI command |
| `mypy .` returns zero errors | CI command |
| `pytest` passes (minimum 5 tests) | CI command |
| `tsc --noEmit` returns zero errors | CI command |
| `vitest run` passes (minimum 3 tests) | CI command |
| Frontend renders at `http://localhost:5173` | Manual browser check |
| Backend API accessible at `http://localhost:8000` | HTTP request |

---

## 19. FINAL VERDICT

All three blockers identified in Phase 0.9 are resolved:

**Blocker A** — Token-family concurrency is resolved by establishing a consistent lock order (family row before token row) across all operations, with post-lock revalidation of both family and token state. Database constraints prevent insertion into revoked families.

**Blocker B** — Token RLS is resolved by retaining a denormalized `organization_id` on `refresh_tokens`, enforced by a composite foreign key to `refresh_token_families`. The standard `pol_app_tenant` RLS pattern applies without recursive evaluation.

**Blocker C** — Browser coordination is resolved by using the Web Locks API for true cross-tab mutual exclusion, with BroadcastChannel for notification only, and a documented fallback for environments where the Web Locks API is unavailable.

The final architecture validation spanning Phase 0.1 through 0.9 is complete.

---

**READY FOR PHASE 1 IMPLEMENTATION**

---

*Report generated: Phase 0.9 Final Architecture Closure*  
*Architecture only — no code, migrations, or containers were created*  
*All tests listed in Section 16 are proposed and have not been executed*
