# Lab log

## Lab 01
- Working alone; chose the currency exchange topic (NBP API).
- Created the repository, wrote README, architecture sketch, user journeys, risks.
- Next: start the web service and fetch rates from NBP.

## Lab 02
- Wrote functional and non-functional requirements (docs/requirements.md).
- Wrote the network-scenario matrix (docs/network-scenarios.md).
- Decision: actions are blocked offline, reads come from a labelled cache.
- Next: start the web service and the rates endpoint.

## Lab 03
- Drew use cases, classes for the app and the server, and three flows (read, buy, lost reply) in PlantUML.
- Matched every requirement to a use case and a class.
- Made the project smaller: dropped rate history, top up and transaction history, and updated the Lab 02 requirements to match.
- Next: start the server and get rates from NBP.

## Lab 04
- Wrote the Part 1 design report from the course template (docs/report.pdf, docx is the editable version).
- Added the ERD and an architecture diagram in PlantUML, and an API outline (docs/api.md).
- Tagged the version shown for review as `part1`.
- Next: start coding the web service (rates endpoint and NBP client).

## Lab 05
- Built the web service (FastAPI) and the database (SQLite) in `backend/`.
- Schema in `backend/app/schema.sql`: users, balances, orders, rates, with CHECK constraints so a balance can't go below zero.
- Read path: `GET /rates`, `GET /wallet`, `GET /orders/{requestId}`. Write path: `POST /orders` (buy/sell), balances and order saved in one transaction, at most once per `requestId`.
- Input is checked at the service boundary; every error has a `code` the app can use (docs/api.md).
- Test data: simulated NBP table A in `backend/data/`, a demo user made by `seed.py`. Secrets only in `backend/.env` (ignored by Git), `.env.example` committed.
- Demo output in `docs/lab05-demo-output.txt`; 28 automated tests pass.
- Design changes since M1 are in `docs/design-changes.md`.
- Tagged the reviewed version as `lab05`.
- Next: NBP client that refreshes the rates table at most once per hour.

## Lab 06
- Built the mobile client in Flutter (`mobile/`): log in, rates (read), wallet (read) and buy/sell (data-changing action) over HTTP, talking to the Lab 05 service.
- Every call has a loading, success and error state. A tap only asks for the order; "Confirmed" appears only after the service answers CONFIRMED.
- Errors are told apart: 400 from the service = "Please check the input" (orange, field error under the amount), no answer = "No connection to the service" (red, wifi icon). An order without an answer is "result not known yet", never "failed", and the app asks `GET /orders/{requestId}`; a retry reuses the same `requestId`.
- Small service changes: optional CORS for the web build, one log line per request with the `X-Client` header (docs/design-changes.md rows 16 to 18).
- Evidence: the app ran against the service and database; log and SQL rows in `docs/lab06-demo-output.txt`, screenshots in `docs/screenshots/`, step-by-step in `docs/mobile-states.md`. 13 Flutter tests and 31 backend tests pass.
- Tagged the reviewed version as `lab06`.
- Next: local cache of rates and wallet for offline use, and a connectivity check that disables actions offline.

## Lab 07
- Registration and login connect each user to their own records: every token names one user, and every protected endpoint takes the user id from the token, never from the request.
- Caller identification in `AuthService.identify()`: signed token `<id>.<version>.<expiry>.<signature>`, then the user row is read on every request (role, disabled, token version).
- Authorisation rules in one module (`backend/app/authz.py`): own account, wallet and orders; `/users/{id}/...` for that user or ADMIN; `/admin/...` for ADMIN only. New: roles, logout, disable / enable accounts, admin rate correction, `admin_actions` log.
- Unauthorised requests are refused by the service itself (401 / 403), checked with curl and tests, not only by hiding the Admin tab. A test walks every route and checks each protected one refuses a request without a token.
- App: create account, Account tab (own orders, log out), Admin tab for admins. Offline the user stays signed in with a banner and sees the last balances the service confirmed, with their time; only a 401 / `ACCOUNT_DISABLED` answer ends the session. Nothing is shown as done without the service's answer.
- Evidence: 54 backend tests, 22 Flutter tests, `docs/lab07-demo-output.txt` (10 valid and refused paths with curl), `docs/lab07-app-run.txt` and 13 screenshots in `docs/screenshots/lab07/`. Rules and evidence table in `docs/authorisation.md`.
- Models updated where the code differs: use cases, server and mobile classes, ERD, new identify/authorise flow; design changes 19 to 26.
- Short note on the Week 07 lecture (DATA ON AIR) in `docs/lecture07-data-on-air.md`: rates could be broadcast, orders can't.
- Tagged the reviewed version as `lab07`.
- Next: keep the token and the last data on the phone's disk, and a connectivity check that disables actions offline.

## Lab 08 (M2)
- External data: the service gets **current and historical NBP rates** (table A) through `NbpClient` (`backend/app/nbp.py`), saves them, and logs each call in `rate_fetches`. New endpoint `GET /rates/{code}/history?days=1..93`.
- External-data boundary: 5 s time limit, NBP's answer is checked before it is saved, failures are `UNAVAILABLE` / `NO_DATA` / `BAD_DATA`, NBP asked at most once per refresh period. Orders never call NBP.
- When NBP fails, the service serves the saved rates and says so (`source`); 503 `NBP_UNAVAILABLE` only if nothing is saved. The app shows an amber "NBP could not be reached" banner or "Exchange-rate source unavailable", different from "No connection to the service". New currency screen with history chart.
- Test substitute `tools/fake_nbp.py` (same paths and JSON, simulated rates, modes down / slow / bad / nodata). Used for the recorded runs because `api.nbp.pl` was not reachable from that computer; rows are marked `NBP_SUBSTITUTE` and the app labels them as test data.
- Week 08 lecture (mobile transactions): the buy was already one transaction with `BEGIN IMMEDIATE`, at most once per `requestId`, with an outcome query. Added a failure-injection test (credit step fails after the debit: nothing changes) and a lost-reply test; mapping in `docs/lecture08-transactions.md`.
- M2 evidence in `docs/m2-evidence.md`: revision, startup notes, function list, external-data boundary, substitute and unavailable sources, known gaps. Demo `docs/lab08-demo-output.txt`, app run `docs/lab08-app-run.txt`, 14 screenshots in `docs/screenshots/lab08/`. 83 backend and 31 Flutter tests pass.
- Models: server classes, ERD, new `flow-external`; design changes 27 to 33.
- Tagged the reviewed version as `m2` (and `lab08`).
- Next: keep token and last data on the phone's disk; run the demo against the real NBP.

