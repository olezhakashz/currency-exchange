# M2 evidence (Lab 08): working client/server prototype

Currency exchange: Flutter mobile app, FastAPI web service, SQLite
database, and the NBP Web API as the external data source.

## 1. Repository and demonstrated revision

| Item | Value |
| --- | --- |
| Repository | `https://github.com/olezhakashz/currency-exchange` |
| Tag | `m2` (also `lab08`) |
| Demonstrated revision | `fd14ba5`: the code that ran in the demo (`GET /health` returns it as `revision`). The tag `m2` is on the next commit, which only adds these evidence files and changes no code. |

All Lab 08 evidence was recorded on 2026-12-02 on the student's PC at
revision `fd14ba5` (clean working tree): `lab08-demo-output.txt` and
`lab08-server-log.txt` (curl demo), `lab08-app-run.txt` (service log while
the app ran) and the 14 screenshots in `docs/screenshots/lab08/` (Android
emulator, Pixel 7).

## 2. Startup notes

Needs Python 3.11+, Flutter 3.35+ (tested with 3.50.1), and an Android
emulator or a browser. From a fresh clone:

```bash
# Web service and database
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env          # set SECRET_KEY, DEMO_PASSWORD, ADMIN_PASSWORD
python seed.py --reset        # tables, demo + admin users, sample rates (source SAMPLE)
uvicorn app.main:create_app --factory --port 8000
curl http://127.0.0.1:8000/health      # status ok, database ok, revision, externalSource

# Mobile app (second terminal)
cd mobile
flutter pub get
flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000    # Android emulator
```

Log in as `demo@example.com` with `DEMO_PASSWORD`.

**External source.** By default `NBP_BASE_URL=https://api.nbp.pl/api` (the
real NBP, no key). Without internet, or to show failures on purpose, use the
test substitute:

```bash
python tools/fake_nbp.py --port 8090              # third terminal, in backend/
# backend/.env:  NBP_BASE_URL=http://127.0.0.1:8090/api   NBP_REFRESH_SECONDS=5
curl http://127.0.0.1:8090/_mode/down             # or ok, slow, bad, nodata
```

`NBP_BASE_URL=` (empty) turns the external source off: the service serves only
what is in the database (this is what the older tests use).

## 3. Implemented functions

| # | Function | Where (service / app) | Kind | Since |
| --- | --- | --- | --- | --- |
| 1 | Register, log in, log out | `/auth/*`; login screen, Account tab | action | Lab 07 |
| 2 | Identify the caller from a signed token; roles USER / ADMIN | `AuthService.identify`, `authz.py` | rule | Lab 07 |
| 3 | **Current NBP rates** (table A, 8 currencies), saved in the database, `stale` flag, `source` | `GET /rates`; Rates tab | public read, external | Lab 08 |
| 4 | **Historical NBP rates** of one currency, 7 / 30 / 90 days, chart and list | `GET /rates/{code}/history`; tap a currency | public read, external | Lab 08 |
| 5 | **External-data failure shown in the client**: saved rates with an amber "NBP could not be reached" banner; "Exchange-rate source unavailable" when nothing is saved; different from "No connection to the service" | `source` field, 503 `NBP_UNAVAILABLE`; `SourceBanner`, `ProblemKind.external` | read | Lab 08 |
| 6 | **Authenticated read**: own wallet balances | `GET /wallet` (token); Wallet tab | read | Lab 05/06 |
| 7 | **Database-backed write**: buy / sell at the saved rate; debit, credit and order row in one transaction | `POST /orders` (token); order screen | action | Lab 05/06 |
| 8 | At most once per `requestId`; outcome query after a lost answer; "result not known yet" state | `GET /orders/{requestId}`; order screen | read / action | Lab 05/06 |
| 9 | Own order list | `GET /orders`; Account tab | read | Lab 07 |
| 10 | Admin: list users, disable / enable, correct a rate, action log | `/admin/*`; Admin tab | action | Lab 07 |
| 11 | Signed-in view while offline: banner, last balances confirmed by the service | `Session`; all tabs | client | Lab 07 |
| 12 | Startup check with Git revision and external-source state | `GET /health` | read | Lab 05, Lab 08 |
| 13 | NBP test substitute with failure modes | `backend/tools/fake_nbp.py` | tool | Lab 08 |

Tests: **83 backend** (`python -m pytest -q`, 29 of them new in
`tests/test_lab08.py`) and **31 Flutter** (`flutter test`, 9 new in
`test/lab08_test.dart`).

## 4. The external-data boundary

```
 phone ──HTTP──> web service ──HTTPS──> NBP Web API (api.nbp.pl)
                   │  RateService               or tools/fake_nbp.py
                   │  NbpClient  <── the boundary: time limit, checks
                   └─ SQLite: rates (+source), rate_fetches
```

Diagram: `docs/diagrams/flow-external.png`. Code: `backend/app/nbp.py`.

- **Only the service talks to NBP.** The app never does; it gets rates from
  our API with a `source` object that says whether NBP answered.
- **What crosses the boundary is checked** before anything is saved: JSON
  shape, 3-letter codes, ISO dates, 0 < mid ≤ 100 000. One bad value
  rejects the whole answer (`BAD_DATA`).
- **Failures have names.** No answer, timeout, HTTP 5xx or 429 =
  `UNAVAILABLE`; 404 "Brak danych" = `NO_DATA`; anything unexpected =
  `BAD_DATA`. Each call is a row in `rate_fetches` (target, URL, outcome,
  duration).
- **Time limit** 5 s (`NBP_TIMEOUT_SECONDS`), so the phone (10 s) still gets
  an answer: demo F4, answered in 5.01 s with the saved rates.
- **Not hammered.** At most one call per `NBP_REFRESH_SECONDS` for the same
  data, success or failure (demo N4).
- **Saved copy as fallback.** If NBP fails, the saved rates are served and
  marked; 503 only when nothing is saved.
- **Write path is inside our system.** `POST /orders` uses the saved rate and
  never waits for NBP (demo M3, screenshot 08: buy confirmed while NBP is
  down).
- **Where each value came from** is stored in `rates.source`: `NBP`,
  `NBP_SUBSTITUTE`, `SAMPLE`, `ADMIN`. NBP data replaces sample and substitute
  rows of the same day, never an admin correction.

## 5. Test substitute, and sources that were unavailable

| Source | Status | What was used instead |
| --- | --- | --- |
| NBP Web API `https://api.nbp.pl/api` | **Reachable** from the student's PC: last section of `lab08-demo-output.txt`: `OK: table of 2026-12-02, 32 currencies, EUR 4.4320 (123 ms)`; the service's own answer is in `lab08-real-nbp.json`. It was **not reachable** from the computer of the earlier app run (its network proxy refused `api.nbp.pl`), so that run used the substitute. | `backend/tools/fake_nbp.py` for the failure cases |
| NBP at a chosen moment of failure | NBP cannot be made to fail on demand | `fake_nbp.py` modes `down` (HTTP 503), `slow` (8 s), `bad` (HTML instead of JSON), `nodata` (404), lag (today's table "not yet published"), process stopped (connection refused) |

About the substitute:

- Same paths and JSON shapes as NBP table A (`tables/A/`,
  `tables/A/{from}/{to}/`, `rates/A/{code}/{from}/{to}/`), 93-day limit,
  404 text "Brak danych", weekends and fixed Polish holidays have no table.
- Rates are **simulated** from `data/nbp-table-a-sample.json` with a small
  deterministic change per day. They are not real NBP values. Every answer
  has the header `X-Data: SIMULATED`; the service marks the rows
  `NBP_SUBSTITUTE` and sends `official: false`, and the app shows "Test
  data: NBP substitute (simulated rates, not real NBP values)" (see the
  screenshots).
- The client code is identical for both: only `NBP_BASE_URL` changes.

**Real NBP on the student's PC (2026-12-02, 20:11 Warsaw time):** with
`NBP_BASE_URL=https://api.nbp.pl/api` the service fetched table A of
2026-12-02, saved 8 currencies with `source: NBP`, and answered
`"status": "OK", "official": true` (saved in `docs/lab08-real-nbp.json`).
So the client works against the real source; the substitute is used only
to cause failures on purpose.

**To show the real NBP**, set `NBP_BASE_URL=https://api.nbp.pl/api`. The
last section of `demo_lab08.sh` calls NBP directly. In the app the
substitute label disappears and rows are marked `NBP`.

## 6. Evidence index

| Requirement | Evidence |
| --- | --- |
| App, service and database together | `lab08-app-run.txt` (service log of the app's requests), screenshots `docs/screenshots/lab08/01` to `14` |
| Current NBP rates | demo N2, screenshot 02 |
| Historical NBP rates | demo N3, screenshots 03 (30 days), 04 (90 days) |
| External-data failure in the client | screenshots 01 (nothing saved), 05 (saved rates, NBP down), 06 (history, NBP down), 13 vs 05 (our service vs NBP), 14 (recovered); demo N1, F1 to F4 |
| Authenticated read | demo M1 (401 without token), M2; screenshot 09 |
| Database-backed write | demo M3 to M5 and the SQL rows after them; screenshots 07, 08 |
| Unresolved state, outcome query, safe retry (Week 08) | screenshots 10 to 12; `lecture08-transactions.md` |
| Git revision | `/health` in demo step 0 |
| Tests | 83 backend + 31 Flutter, both also passed on the student's Windows PC (Python 3.15) on 2026-12-02 |

## 7. Known gaps

1. **NBP failures are shown with the substitute**, because the real NBP
   cannot be made to fail on demand (section 5). The real NBP itself works
   from the student's PC.
2. **No storage on the phone.** Token, rates and wallet are kept in memory;
   closing the app logs out and forgets the last data. No connectivity check
   before sending (the app sends and reacts to the missing answer).
3. **Publication rule is approximate.** "New table expected" = working day
   after 12:30 Warsaw time; Polish holidays are not in that rule. On a
   holiday the service asks NBP once per refresh period and, if NBP answers
   with the older table, does not mark it stale.
4. **Two simultaneous refreshes may both call NBP.** Harmless (the same rows
   are upserted) but not prevented.
5. **History is "the last N days" (1 to 93)**, not any date range; only table
   A mid rates (no buy/sell spread from table C).
6. **8 currencies** by default (`RATE_CURRENCIES`); empty means all of table A.
7. **Admin rate corrections stay** until the next NBP day, even if NBP's value
   for the same day differs.
8. **Not deployed.** Plain HTTP on the local network for development; SQLite;
   no HTTPS certificate.
9. **Logout ends every session** of the user, not only this phone's (Lab 07).
