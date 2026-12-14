# Implementation Notes

Short notes on the important decisions and the trade-offs behind them.

## 1. Billing model: prepaid, per started minute

- Each minute is charged when it starts. Minute 1 is charged on `start`.
  `billable_minutes(now) = max(1, ceil((now - started_at) / 60))`: minute k is due once elapsed time is past `(k - 1) x 60` seconds.
- This matches the assignment's insufficient-balance rule: "cannot pay the *next* minute" ends the session and the wallet stays untouched (e.g. balance 40, rate 50: nothing is charged, session ends).
- Consequence: any started minute is a full minute. 2m30s is billed 3 minutes, and ending right after start still pays minute 1.
- Exact boundary: a session of exactly 3:00 costs 3 minutes (the spec's Rs 150 example at Rs 50/min); 3:01 costs 4. A test covers both.
- The rate is copied from the provider onto the session when it starts (`Session.rate_per_min`) and never changes afterwards, even if the provider changes their price.
- To start, the wallet needs `balance >= 5 x rate`.

## 2. One idempotent billing function, several triggers

`bill_session` charges only the minutes that are due and not yet billed. Nothing depends on how often it is called, so it can be triggered from anywhere:

- `POST /sessions/{id}/bill/` (the "billing operation" the assignment asks for)
- `end` (bills any due minute first)
- a background daemon thread (see below)
- `python manage.py bill_active_sessions [--loop N]` (for cron, or a separate process)

Calling it late catches up all missed minutes (a test bills after 10 silent minutes). Calling it twice for the same minute charges once.

**Background worker.** A daemon thread started from `AppConfig.ready()` (only under `runserver`) wakes every 5 seconds, loads `in_progress` sessions and calls the same function. This is what ends a session by itself when nobody calls the API. It is deliberately simple (the assignment says synchronous billing is enough):

- It is per process. Under gunicorn with several workers each would run one; that is still correct (idempotent) but wasteful, so use the management command there instead.
- A system end can lag by up to the interval, but the money is always correct on the next billing call.

## 3. Idempotency

| Case | Mechanism |
|---|---|
| Duplicate recharge callback | `gateway_payment_id` is the idempotency key (unique in the DB, like a Razorpay payment id). The wallet is credited only on the `pending -> success` change, inside one transaction with the recharge row and wallet row locked. Repeats return `credited: false`. |
| Callback authentication | The webhook needs a shared secret in the `X-API-Token` header (`RECHARGE_CALLBACK_TOKEN` setting / env var). Missing or wrong token returns 401 and nothing is credited. It fails closed: with no secret configured every call is rejected. The comparison is constant-time. |
| Same payment id for another recharge | Rejected with 400 (unique constraint + pre-check). |
| Duplicate billing | `BillingEntry (session, minute_index)` is unique, and `billed_minutes` is only advanced under the session lock. |

A recharge that is already final (`success` or `failed`) ignores later callbacks, so a late `success` after `failed` does not credit.

## 4. Concurrency and locking

- Lock order is always **session, then wallet**, so there are no deadlocks.
- `select_for_update` on both rows for every money-moving operation.
- The owner's wallet lock also acts as a per-user mutex in `start`, so two sessions of the same user cannot both start at once. The partial unique index (one `in_progress` per user) is the final backstop, and an `IntegrityError` there is converted to a clean 400, never a 500.
- Real-thread tests cover: parallel bill calls plus the worker, parallel starts of two sessions, parallel user and provider end, parallel starts of one session, parallel duplicate callbacks.

## 5. State machine

- Transitions live in one dict `{(status, action): next_status}` in `consultations/state_machine.py`. Anything not in it raises `InvalidTransition` (HTTP 400 with the current status in the message).
- Every successful transition writes a `SessionStateHistory` row in the same transaction as the status change (1 session : many rows, `actor` null = system). `Session.status` is the current state; history is the audit trail.
- Role and ownership checks are separate: wrong role or someone else's session is 403, a wrong state is 400, an unknown id is 404.

## 6. Automatic end on insufficient balance

When the wallet cannot pay the next minute: wallet unchanged, session `completed`, `ended_by = "system: Insufficient Balance"`, history row `end_system` with reason, and `ended_at = started_at + billed_minutes` so the persisted talk time is the time actually paid for (not the time the check happened to run).

## 7. Data and auth choices

- Custom `User` model (`role`, `rate_per_min`) instead of a profile table or groups: two fixed roles do not need more, and `request.user.role` stays simple. It had to be set before the first migration.
- JWT (`djangorestframework-simplejwt`): access token 60 minutes, refresh 1 day, `Authorization: Bearer <access>`.
- Money is `Decimal` (12,2). Single currency.
- DB checks as a safety net on top of the application rules: `balance >= 0`, `amount > 0`, `rate > 0`.
- Apps: `accounts` (users, JWT), `wallet` (wallet, recharge), `consultations` (sessions, state machine, billing, worker). Business rules live in each app's `services.py`; views stay thin.

## 8. Testing approach

- A fake clock (`consultations.clock.now` is patched) simulates minutes passing, so no test sleeps.
- The six required scenarios are covered, plus edge cases for transitions, roles, ownership, boundaries, late billing and concurrency (see the README table).

## 9. Known limitations / not done

- No cancellation paths (optional in the assignment); sessions only end through `completed`.
- The recharge callback is protected by a shared API token, not a payload signature. A real gateway (e.g. Razorpay) would need HMAC signature verification of the body.
- The worker is a single in-process thread, not a production job queue (out of scope).
- Local DB credentials are plain text in `config/settings.py` for convenience; move them to environment variables before deploying.
- Some 400 messages show the internal action name (for example `end_user`).
