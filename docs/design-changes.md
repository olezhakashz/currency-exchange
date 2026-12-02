# Design changes since M1 (tag `part1`, commit 9c29997)

Rows 1 to 15 are from Lab 05, 16 to 18 from Lab 06, 19 to 26 from Lab 07.

M1 is the Part 1 design report (Lab 04). These are the places where the
code written in Lab 05 differs from that design, and why.

| # | Area | M1 design | Now (Lab 05) | Why |
| --- | --- | --- | --- | --- |
| 1 | Money in the database | `DECIMAL(12,2)` and `DECIMAL(10,4)` | Whole numbers: `amount_minor` (1/100 units) and `*_e4` (rate × 10 000) | SQLite has no exact decimal type; it would store floats and lose grosze. Integers are exact. The API still uses normal decimals. |
| 2 | `orders` table | No copy of the answer | New column `response_json` | A repeated `requestId` must get exactly the first answer (N5), including the balances at that time. Rebuilding it later would show today's balances. |
| 3 | `orders` table | Only rate used | New column `pln_minor` | Stores how many PLN were paid or received, so an order can be checked without recomputing rounding. |
| 4 | `orders` CHECKs, `balances` CHECK | `amount >= 0` as a note | Real `CHECK` constraints (`amount_minor >= 0`, `side IN ...`, `status IN ...`) | The database itself refuses a negative balance even if the code had a bug (N8). |
| 5 | Dates and times | `DATE`, `TIMESTAMP` | ISO-8601 `TEXT` | SQLite stores dates as text anyway; ISO text sorts correctly. |
| 6 | Tokens | Not specified (no table) | Signed tokens (HMAC-SHA256 with `SECRET_KEY`), 24 h expiry | No token table needed; the secret stays in `.env`, out of Git. |
| 7 | Input errors | Reasons `INVALID_AMOUNT`, `UNKNOWN_CURRENCY` listed next to order rejections | Bad input gives `400` with one error format `{"error": {"code", "message", "details"}}` and is **not** saved as an order. Only `RATE_CHANGED` and `INSUFFICIENT_FUNDS` are saved as `REJECTED` (409). | A typo in the request is not an order. The app can fix the input and try again with the same `requestId`. |
| 8 | New error codes | Not specified | `VALIDATION_ERROR`, `MALFORMED_JSON`, `INVALID_RATE`, `UNAUTHORIZED`, `TOKEN_EXPIRED`, `BAD_CREDENTIALS`, `EMAIL_TAKEN`, `REQUEST_ID_REUSED`, `RATES_UNAVAILABLE`, `INTERNAL_ERROR` | The app needs a stable code for each case to show the right message (see `docs/api.md`). |
| 9 | Repeated `requestId` | Always `200` | Same status as the first answer (200 or 409) plus header `Idempotent-Replayed: true`. Same `requestId` with a *different* order gives `409 REQUEST_ID_REUSED`. | A refused order must stay refused when repeated; a reused ID must not hide a different order. |
| 10 | `GET /orders/{id}` of another user | Not specified | `404 NOT_FOUND`, same as an unknown ID | Doesn't leak other users' order IDs. |
| 11 | New endpoint | None | `GET /health` (database check and Git revision) | Easy startup check, and ties the demo to a Git revision. |
| 12 | NBP client | Server fetches table A at most once per hour | Not yet: `rates` is filled from `data/nbp-table-a-sample.json` (simulated, same JSON shape) | Lab 05 asks for the service and database foundation with test data; the NBP client is the next step and can write into the same table. |
| 13 | Stale flag | "older than the latest NBP publication day" | Computed: newest expected table is today after 12:30 Warsaw time on weekdays, otherwise the previous weekday. Holidays are ignored. | Needed a concrete rule to code. Holidays can make it say "stale" when it isn't; fine for now. |
| 14 | Concurrency | "one database transaction" | `BEGIN IMMEDIATE` (write lock before reading the balance) and `UPDATE ... WHERE amount_minor >= ?` | Two orders at the same time cannot both spend the same money (S11). Tested with 4 parallel orders. |
| 15 | Order limits | Not specified | Amount > 0, at most 2 decimals, at most 1 000 000; `seenRate` at most 4 decimals; PLN cannot be ordered | Concrete boundary rules for validation. |
| 16 | CORS (Lab 06) | Not specified | Optional, set with `CORS_ORIGINS` in `.env`; off by default. Allows `GET`/`POST`, the headers the app sends, and exposes `Idempotent-Replayed`. | Needed only for the Flutter web build (the evidence run). The Android app is not a browser and does not need it. |
| 17 | Request log (Lab 06) | Not specified | One log line per request: method, path, `X-Client` header, status | Shows in the demo that the app's request (not curl) reached the service. |
| 18 | Offline check on the phone (Lab 06) | `ConnectivityMonitor` blocks the button before sending (S1) | Not yet. The app sends and reacts to the missing answer: "No connection: result not known yet", then asks `GET /orders/{id}` | One code path covers offline, wrong address and server down. The monitor and the local cache come in a later lab. |

| 19 | Roles (Lab 07) | One kind of user | `users.role` = `USER` / `ADMIN`. Registration always makes `USER`; an admin is made only by `seed.py` (`ADMIN_PASSWORD`, `--make-admin`). The role is read from the database on every request, not stored in the token. | The lab asks for administrative functions. Taking the role from the database means a demoted admin loses access on the next request. |
| 20 | Caller identification (Lab 07) | `checkToken(token) : userId` | `AuthService.identify()` returns a `Caller(id, email, role)`; token is now `<id>.<token_version>.<exp>.<sig>` | Endpoints and rules need the role as well as the id. |
| 21 | Ending sessions (Lab 07) | Token valid until expiry, no logout | `POST /auth/logout` and admin "disable" raise `users.token_version`; older tokens get `401 TOKEN_REVOKED`. A disabled account gets `403 ACCOUNT_DISABLED` for any token and at login. | Stateless tokens can't be deleted; a version number in the user row ends them without a session table. Logout ends all of the user's sessions, not only this phone's (simpler; noted as a limitation). |
| 22 | Authorisation rules (Lab 07) | "the user's own wallet" implied | One module `app/authz.py`: own data from the token; `/users/{id}/...` for that user or ADMIN (`403 FORBIDDEN`, checked before the lookup so unknown ids look the same); `/admin/...` for ADMIN only; other users' orders stay `404` (row 10). A test walks all routes and checks each protected one refuses a request without token. | The service must refuse unauthorised calls even if the app has a bug or someone uses curl. |
| 23 | New endpoints (Lab 07) | Not in M1 | `/auth/logout`, `/me`, `GET /orders`, `/users/{id}`, `/users/{id}/wallet`, `/users/{id}/orders`, `/admin/users`, `/admin/users/{id}/disable` and `/enable`, `PUT /admin/rates/{code}`, `/admin/actions` | Account view in the app, and the admin functions. `PUT /admin/rates` replaces `seed.py --set-rate` with an authorised API call. |
| 24 | New table `admin_actions` (Lab 07) | Not in M1 | `admin_id`, `action`, `target`, `detail`, `created_at` | Every admin change has an author and a time. |
| 25 | "Reservations" (Lab 07) | Our topic has orders, not reservations | The lab's "reservations" are our **orders**: the record a user's action creates. Same rules: only the owner sees or makes them. | Course text is generic across topics. |
| 26 | Signed-in view when offline (Lab 07) | `LocalCache`, `ConnectivityMonitor` (S1) | `Session` in memory: no answer never signs out; a banner says "Offline. Still signed in"; the wallet shows the last balances the **service** confirmed, with their time. Only a 401 / `ACCOUNT_DISABLED` answer ends the session. Logout offline forgets the token on the phone and says the service wasn't told. Still no disk cache: closing the app logs out. | Lab 07 asks to explain the signed-in view during connection loss without inventing success. Disk storage of the token and cache is a later lab. |
| 27 | NBP client (Lab 08) | Server fetches table A at most once per hour | Done (`app/nbp.py`). Table A is asked when the newest saved table is older than the newest expected one, at most once per `NBP_REFRESH_SECONDS` (default 600 s) for the same data, success or failure. Replaces row 12. | Asking only when a newer table can exist keeps NBP calls to about one per working day; the limit also covers failures, so a down NBP is not hammered. |
| 28 | Rate history (Lab 08) | Dropped in Lab 03 | `GET /rates/{code}/history?days=1..93`, from NBP `/exchangerates/rates/A/{code}/{from}/{to}/`, saved in the same `rates` table | The Lab 08 handbook asks for current **and historical** NBP rates. 93 days is NBP's own limit per call. |
| 29 | External-data boundary (Lab 08) | "NBP data is trusted" (implicit) | Every NBP answer is checked (shape, codes, dates, mid > 0) before saving; one bad value rejects the answer; failures become `UNAVAILABLE` / `NO_DATA` / `BAD_DATA`; 5 s time limit | Data from outside must not reach the database unchecked, and a slow NBP must not make the phone wait past its own 10 s timeout. |
| 30 | Failure visible to the app (Lab 08) | `stale` flag only | `source` object in `/rates` and history (status, checkedAt, message); 503 `NBP_UNAVAILABLE` only when nothing is saved. App: amber banner over saved rates; "Exchange-rate source unavailable" view; both differ from "No connection to the service". | The user must be able to tell "NBP failed, these are saved rates" from "our service is not reachable". |
| 31 | Where a rate came from (Lab 08) | Not stored | `rates.source` = `NBP` / `NBP_SUBSTITUTE` / `SAMPLE` / `ADMIN`. NBP data replaces sample and substitute rows of the same day, never `ADMIN` corrections. New table `rate_fetches` logs every NBP call. | Simulated data must never be mistaken for real NBP data, and an admin correction (Lab 07) must survive the next refresh. |
| 32 | Test substitute (Lab 08) | Simulated JSON file | `tools/fake_nbp.py`: same paths and JSON as NBP, simulated rates, failure modes `down` / `slow` / `bad` / `nodata` and a publication lag; header `X-Data: SIMULATED` | NBP can't be made to fail on demand, and was not reachable from the environment of the recorded run. Same client code for both. |
| 33 | Orders and NBP (Lab 08) | Not specified | `POST /orders` never calls NBP; it uses the saved rate and the Lab 05 `seenRate` check | The write path (one database transaction) does not depend on an outside service being up; tested with NBP down. |

The ERD source `docs/diagrams/erd.puml` is updated to match the real
schema (`backend/app/schema.sql`). `docs/api.md` is updated with the error
format and codes.

Lab 07: the diagrams that changed are redrawn from the code:
`docs/diagrams/use-cases.puml` (visitor, user, administrator),
`classes-server.puml` (Caller, Authz, AccountService, AdminService),
`classes-mobile.puml` (Session, Account and Admin screens; the parts still
missing are listed in a note), `erd.puml` (new user columns and
`admin_actions`) and the new `flow-auth.puml` (identify, then authorise).

Lab 08: `classes-server.puml` (RateService, NbpClient, NbpError, NBP),
`erd.puml` (`rates.source`, `rate_fetches`) and the new
`flow-external.puml` (reading rates across the external-data boundary).
