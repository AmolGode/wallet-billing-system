# Diagrams

## 1. Session state diagram

```mermaid
stateDiagram-v2
    [*] --> unassigned: create (USER)
    unassigned --> assigned: assign (USER)
    assigned --> accepted_by_provider: accept (PROVIDER)
    accepted_by_provider --> in_progress: start (USER) - balance >= 5 x rate, minute 1 charged
    in_progress --> completed: end (USER)
    in_progress --> completed: end (PROVIDER)
    in_progress --> completed: end (SYSTEM) - balance cannot cover next minute
    completed --> [*]
```

Plain text version:

```
 create        assign          accept                 start                end (user | provider | system)
[ ] ---> unassigned ---> assigned ---> accepted_by_provider ---> in_progress ---------------------> completed
```

Allowed transitions (anything else returns HTTP 400):

| Action | Who | From | To |
|---|---|---|---|
| assign | USER (owner) | unassigned | assigned |
| accept | PROVIDER (assigned one) | assigned | accepted_by_provider |
| start | USER (owner) | accepted_by_provider | in_progress |
| end_user | USER (owner) | in_progress | completed |
| end_provider | PROVIDER (assigned one) | in_progress | completed |
| end_system | system (balance ran out) | in_progress | completed |

## 2. ER diagram

```mermaid
erDiagram
    USER ||--|| WALLET : has
    USER ||--o{ RECHARGE_TRANSACTION : makes
    USER ||--o{ SESSION : "books (user)"
    USER ||--o{ SESSION : "serves (provider)"
    SESSION ||--o{ SESSION_STATE_HISTORY : records
    SESSION ||--o{ BILLING_ENTRY : "charged by"

    USER {
        int id PK
        string username
        string role "USER or PROVIDER"
        decimal rate_per_min "providers only"
    }
    WALLET {
        int id PK
        int user_id FK "unique"
        decimal balance "CHECK balance >= 0"
    }
    RECHARGE_TRANSACTION {
        int id PK
        int user_id FK
        decimal amount "CHECK amount > 0"
        string reference "unique"
        string gateway_payment_id "unique, idempotency key"
        string status "pending, success, failed"
    }
    SESSION {
        int id PK
        int user_id FK
        int provider_id FK
        string status
        decimal rate_per_min "frozen at start"
        datetime started_at
        datetime ended_at
        int billed_minutes
        decimal total_charged
        string ended_by "user, provider, system: Insufficient Balance"
    }
    SESSION_STATE_HISTORY {
        int id PK
        int session_id FK
        string from_status
        string to_status
        string action
        int actor_id FK "null = system"
        string reason
        datetime created_at
    }
    BILLING_ENTRY {
        int id PK
        int session_id FK
        int minute_index "unique with session"
        decimal amount
    }
```

Key constraints:

- `Wallet.balance >= 0` (DB check): the balance can never go negative.
- `RechargeTransaction.reference` and `gateway_payment_id` are unique: idempotent recharge callbacks.
- `BillingEntry (session, minute_index)` is unique: a minute can never be charged twice.
- `Session (user)` is unique where `status = in_progress`: one active session per user.

## 3. Billing flow (one call of bill_session)

```
lock Session row, then lock owner's Wallet row
due = max(1, ceil((now - started_at) / 60))       # minute 1 is charged at start; exactly 3:00 = 3 minutes
for minute in (billed_minutes + 1) .. due:
    if wallet.balance >= rate:
        wallet -= rate
        BillingEntry(session, minute)             # unique (session, minute)
        session.billed_minutes = minute
    else:
        session -> completed, ended_by = "system: Insufficient Balance"
        ended_at = started_at + billed_minutes    # actual paid talk time
        stop                                      # wallet unchanged, never negative
commit
```
