# Wallet-Based Per-Minute Session Billing

Backend for a paid 1:1 consultation session: a prepaid wallet, a mock recharge flow, a session state machine, and per-minute billing that ends the session automatically when the wallet cannot cover the next minute.

Stack: Django 5.2, Django REST Framework, PostgreSQL, JWT (simplejwt), pytest.

## Brief note: how it is built

- **State transitions:** one table of allowed moves; anything else returns 400. Every change is stored in a history table.
- **Billing:** prepaid per minute. One function, `bill_session`, charges only the minutes that are due and not yet charged.
- **Insufficient balance:** if the next minute cannot be paid, the system ends the session and the wallet stays unchanged (never negative).
- **Daemon thread:** every 5 seconds it finds `in_progress` sessions and calls `bill_session` for each, so billing and auto-end happen without any API call. The `/bill/` endpoint calls the same function.
- **Idempotency:** unique `gateway_payment_id` (recharge callback credits once) and unique (session, minute) (a minute is billed once), backed by row locks.

More detail: [docs/IMPLEMENTATION_NOTES.md](docs/IMPLEMENTATION_NOTES.md).

## Setup

Requirements: Python 3.12+ and a running PostgreSQL.

```bash
# 1. virtualenv + dependencies
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 2. database (the user needs CREATEDB so pytest can create its own test database)
psql -U postgres -c "CREATE USER assapp2_user WITH PASSWORD 'Pass@123' CREATEDB;"
psql -U postgres -c "CREATE DATABASE wallet_billing OWNER assapp2_user;"

# 3. migrate and run
python manage.py migrate
python manage.py runserver
```

DB settings are in `config/settings.py` (`DATABASES`): database `wallet_billing`, user `assapp2_user`, host `localhost`, port `5432`. Edit them to match your machine. SQLite also works for quick local runs if you change the engine, but the concurrency tests are meant for PostgreSQL.

The API is served at `http://127.0.0.1:8000/api/v1/`.

## What the assignment evaluates, and where to find it

The assignment focuses on: State transitions, Wallet balance, Per-minute billing, Insufficient balance, Idempotency, Tests. Here is each one in plain words, with the code and the test that proves it.

| Focus area | How it is handled | Code | Test |
|---|---|---|---|
| **State transitions** | One table of allowed moves (`unassigned -> assigned -> accepted_by_provider -> in_progress -> completed`). Any other move returns HTTP 400 with a clear message. Every change is saved in a history table. | `consultations/state_machine.py` | `test_invalid_transition_returns_400`, `test_edge_cases.py` |
| **Wallet balance** | Money is only added by a successful recharge and only taken by billing. A database check makes a negative balance impossible. A session cannot start unless balance >= 5 x per-minute rate. | `wallet/models.py`, `wallet/services.py` | `test_cannot_start_below_five_minutes_of_balance`, `test_wallet_debit_never_goes_negative` |
| **Per-minute billing** | Each started minute is charged once at the session's frozen rate (3 minutes at Rs 50 = Rs 150). One function does all billing, and it can be called any time. | `consultations/services.py` (`_bill_locked`) | `test_happy_flow`, `test_exact_three_minutes_costs_three_minutes` |
| **Insufficient balance** | If the wallet cannot pay the next minute: the session ends automatically, the wallet stays unchanged (never negative), the reason `system: Insufficient Balance` is recorded, and the paid talk time is saved. | `consultations/services.py` (`_end_by_system`) | `test_balance_runs_out_ends_session_by_system` |
| **Idempotency** | Recharge: the gateway's `gateway_payment_id` is unique, so the same callback many times credits once. Billing: each (session, minute) can be saved only once, so a minute is never charged twice. Safe under parallel requests too (row locks). | `wallet/services.py`, `consultations/models.py` (`BillingEntry`) | `test_duplicate_callback_credits_only_once`, `test_duplicate_billing_does_not_charge_twice`, `test_concurrency.py` |
| **Tests** | All 6 required scenarios plus edge cases, permissions and real-thread concurrency tests. A fake clock is used, so no test waits for real minutes. | `*/tests/` | run `pytest` |

## Run the tests

```bash
pytest            # everything (about 30 seconds)
pytest -v         # verbose
pytest consultations/tests/test_concurrency.py   # only the real-thread concurrency tests
```

No test sleeps: a fake clock simulates minutes passing.

### Required scenarios

| # | Scenario | Test |
|---|---|---|
| 1 | Insufficient balance cannot start | `consultations/tests/test_session_flow.py::test_cannot_start_below_five_minutes_of_balance` |
| 2 | Happy path | `consultations/tests/test_session_flow.py::test_happy_flow` |
| 3 | Balance runs out | `consultations/tests/test_session_flow.py::test_balance_runs_out_ends_session_by_system` |
| 4 | Invalid state transition returns 400 | `consultations/tests/test_session_flow.py::test_invalid_transition_returns_400` |
| 5 | Duplicate recharge callback | `wallet/tests/test_wallet_api.py::test_duplicate_callback_credits_only_once` |
| 6 | Duplicate billing | `consultations/tests/test_session_flow.py::test_duplicate_billing_does_not_charge_twice` |

Edge cases (invalid transitions, roles and ownership, one active session, minute boundaries, late billing, frozen rate, worker robustness) are in `consultations/tests/test_edge_cases.py` and `wallet/tests/test_wallet_edge_cases.py`. Concurrency (parallel billing, starts, ends, callbacks) is in `consultations/tests/test_concurrency.py` and `wallet/tests/test_wallet_api.py`.

## API summary

Base path `/api/v1`. All endpoints except register, login, refresh and the recharge callback need `Authorization: Bearer <access token>`. The recharge callback is the payment-gateway webhook: it does not use a user JWT, it needs the shared secret in the `X-API-Token` header. Set it with the `RECHARGE_CALLBACK_TOKEN` environment variable (local default: `dev-callback-token`); missing or wrong returns 401.

| Method and path | Who | What |
|---|---|---|
| `POST /auth/register/` | public (no login) | `{username, password, role, rate_per_min?}` (a PROVIDER needs `rate_per_min`) returns `access` + `refresh` |
| `POST /auth/login/` | public (no login) | returns `access`, `refresh`, `role` |
| `POST /auth/refresh/` | public (needs a refresh token) | `{refresh}` returns a new `access` |
| `GET /wallet/` | logged-in USER or PROVIDER | current balance |
| `POST /wallet/recharge/` | logged-in USER or PROVIDER | `{amount}` creates a `pending` recharge with a `reference` |
| `POST /wallet/recharge/callback/` | mock gateway | `{reference, gateway_payment_id, status}`; idempotent; needs header `X-API-Token: <RECHARGE_CALLBACK_TOKEN>` |
| `POST /sessions/` | USER | create (`unassigned`) |
| `POST /sessions/{id}/assign/` | USER owner | `{provider_id}` |
| `POST /sessions/{id}/accept/` | assigned PROVIDER | accept |
| `POST /sessions/{id}/start/` | USER owner | start; needs balance >= 5 x rate; charges minute 1 |
| `POST /sessions/{id}/bill/` | user or provider of the session | charge due minutes |
| `POST /sessions/{id}/end/` | user or provider of the session | end |
| `GET /sessions/{id}/` | user or provider of the session | detail with state history |
| `GET /sessions/` | logged-in USER or PROVIDER | my sessions only (as user or provider) |

Errors: `400` invalid state transition or business rule (clear message in `detail`), `401` missing or invalid token (JWT, or the webhook API token), `403` wrong role or not your session, `404` unknown id.

### Try it

Ready-made request collections with saved example responses for every important case (happy flow, duplicate callback, duplicate billing, balance runs out, errors):

- Postman: import `api_collection/postman/wallet_billing.postman_collection.json` and the environment file next to it.
- Bruno: open the folder `api_collection/bruno/` as a collection and choose the `local` environment.

Run the folders in order. Tokens and ids are saved into variables automatically.

## How billing works (short)

- Prepaid per minute: each minute is charged when it starts, so minute 1 is charged on `start`. `minutes = max(1, ceil(elapsed / 60))`, so exactly 3:00 costs 3 minutes (Rs 150 at Rs 50/min) and 3:01 costs 4.
- The rate is frozen on the session when it starts.
- `bill_session` charges only the minutes that are due and not yet billed, so calling it twice, or late, never double-charges.
- If the wallet cannot pay the next minute, the session is completed with `ended_by = "system: Insufficient Balance"`, the wallet is left unchanged, and the paid time is stored.
- A background daemon thread (started with `runserver`, every 5 seconds) triggers billing automatically. For other setups use `python manage.py bill_active_sessions --loop 5` or cron. Both call the same function as the `/bill/` endpoint.

More detail: [docs/IMPLEMENTATION_NOTES.md](docs/IMPLEMENTATION_NOTES.md). Diagrams (state diagram, ER diagram, billing flow): [docs/DIAGRAMS.md](docs/DIAGRAMS.md).

## Project layout

```
config/          settings, root urls
accounts/        custom User (role, rate_per_min), register, login, JWT
wallet/          Wallet, RechargeTransaction, mock recharge + idempotent callback
consultations/   Session, state machine, billing, history, background worker
api_collection/  Postman and Bruno collections
docs/            diagrams and implementation notes
```

Business rules live in each app's `services.py`; views stay thin.

## AI tool disclosure

This project was built with the help of an AI coding assistant (Claude Code, Claude Sonnet 5.5, by Anthropic). It was used for planning the approach, writing the code and tests, and generating the API collections and documentation. I reviewed the design decisions (prepaid billing, `gateway_payment_id` as the idempotency key, JWT, the background worker approach) and I am ready to explain any part of the code.
