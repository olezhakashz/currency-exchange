# Backend: web service and database

Python + FastAPI web service with a SQLite database. Lab 05 builds the
foundation: the schema, login, the read path (rates, wallet, order status)
and the write path (buy/sell order).

## Requirements

- Python 3.11 or newer (tested with 3.13)
- No database server: SQLite is built into Python
- For `demo.sh`: bash and curl (Git Bash works on Windows)

## Startup steps (from a fresh clone)

All commands run in the `backend/` folder.

```bash
cd backend

# 1. Virtual environment and packages (versions are pinned)
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 2. Secrets: make your own .env from the example (never commit .env)
cp .env.example .env               # Windows: copy .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"
#    paste the output as SECRET_KEY in .env, and set DEMO_PASSWORD

# 3. Database: create tables, load simulated sample rates, create the demo user
python seed.py --reset

# 4. Start the service
uvicorn app.main:create_app --factory --port 8000
```

Check it runs: open http://127.0.0.1:8000/health (shows the Git revision)
and http://127.0.0.1:8000/docs (interactive API docs).

For the Flutter **web** build only, set `CORS_ORIGINS` in `.env` to the
address the web app is served from (for example `http://127.0.0.1:8080`).
The Android app does not need it.

## External data: NBP (Lab 08)

The service gets current (table A) and historical rates from the NBP Web API
through `app/nbp.py`, saves them in `rates`, and logs each call in
`rate_fetches`. Settings in `.env`: `NBP_BASE_URL` (default
`https://api.nbp.pl/api`, empty = off), `NBP_TIMEOUT_SECONDS` (5),
`NBP_REFRESH_SECONDS` (600), `RATE_CURRENCIES`.

Test substitute (simulated rates, can fail on purpose), in a separate terminal:

```bash
python tools/fake_nbp.py --port 8090        # NBP_BASE_URL=http://127.0.0.1:8090/api in .env
curl http://127.0.0.1:8090/_mode/down       # ok | down | slow | bad | nodata
curl http://127.0.0.1:8090/_lag/1           # pretend today's table is not out yet
```

Details and the reasons: `docs/m2-evidence.md` sections 4 and 5.

If `SECRET_KEY` is missing or still the example value, the service refuses
to start and says what to do.

## Demo and tests

With the service running, in a second terminal (also in `backend/`):

```bash
bash demo.sh | tee ../docs/lab05-demo-output.txt   # end-to-end demo with curl
python -m pytest -v                                 # 83 automated tests
bash demo_auth.sh | tee ../docs/lab07-demo-output.txt   # Lab 07: valid and refused access
bash demo_lab08.sh | tee ../docs/lab08-demo-output.txt  # Lab 08: NBP and its failures (needs fake_nbp.py)
python db_state.py                                  # orders and balances stored now
```

The tests use their own temporary database, so they don't touch
`data/exchange.db`.

## Files

| File | What it is |
| --- | --- |
| `app/schema.sql` | Tables and constraints |
| `app/main.py` | HTTP endpoints (controllers) and request models |
| `app/services.py` | `RateService` (rates from NBP through the saved copy, Lab 08), `WalletRepository`, `OrderService` (decides if an order succeeded) |
| `app/nbp.py` | Lab 08: `NbpClient`, the external-data boundary (time limit, checks, `NbpError`) |
| `tools/fake_nbp.py` | Lab 08: test substitute for the NBP API (simulated rates, failure modes) |
| `app/auth.py` | `AuthService`: password hashing, signed tokens, identifies the caller (`Caller`), logout |
| `app/authz.py` | Authorisation rules: own data, that user or ADMIN, ADMIN only (Lab 07) |
| `app/accounts.py` | `AccountService` (accounts, wallets, orders by user) and `AdminService` (Lab 07) |
| `app/errors.py` | One error format for the whole API |
| `app/money.py` | Exact money maths (integers in the DB) |
| `app/config.py` | Reads settings from environment / `.env` |
| `seed.py` | Creates the database and test data |
| `data/nbp-table-a-sample.json` | Simulated rates in the NBP table A JSON shape |
| `demo.sh` | End-to-end demo script |
| `db_state.py` | Prints users, orders, balances, admin actions, EUR rates and NBP calls (Lab 06/07/08 evidence) |
| `demo_auth.sh` | Lab 07 demo: registration, login, valid and refused access paths |
| `demo_lab08.sh` | Lab 08 demo: NBP current and history, NBP failures, authenticated read, write, outcome query |
| `tests/test_api.py`, `test_lab06.py`, `test_lab07.py`, `test_lab08.py` | Automated tests (Lab 08: NBP boundary and failures, atomic buy, lost reply) |
| `.env.example` | Which settings exist (the real `.env` is ignored by Git) |

## Users and roles (Lab 07)

`seed.py` creates `demo@example.com` (role USER, password `DEMO_PASSWORD`) and
`admin@example.com` (role ADMIN, password `ADMIN_PASSWORD`) from `.env`.
Anyone can register through the API, always as USER. To make an existing
user an admin: `python seed.py --make-admin someone@example.com`.

A database made in Lab 05/06 gets the new columns automatically when the
service starts; `python seed.py --reset` is still the cleanest start.

## Useful commands

```bash
python seed.py --set-rate EUR 4.2710   # pretend NBP published a new EUR rate
                                       # (or, as admin: PUT /admin/rates/EUR {"mid": 4.2710})
python seed.py --reset                 # start again with a clean database
python seed.py --reset --no-sample     # Lab 08: no sample rates; the first table comes from NBP
```
