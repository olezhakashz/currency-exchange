# Week 08 lecture: mobile transactions, applied to this project

Source focus: Lecture.pptx, slides 13 and 14 (transactions; properties
specific to the mobile environment). "Insulation" on slide 13 is read as
isolation. This note maps each idea to the code and to a test or a piece of
evidence.

## The purchase as one transaction

A buy of 100 EUR does three things: take PLN from the wallet, add EUR to the
wallet, and record the order. In `OrderService.execute()`
(`backend/app/services.py`) all three run inside one SQLite transaction that
starts with `BEGIN IMMEDIATE` and ends with one `COMMIT`.

| Property | Rule in our domain | How the service keeps it | Checked by |
| --- | --- | --- | --- |
| **Atomicity** | No debit without the credit and the order row | One transaction; any exception means `ROLLBACK` | `test_buy_is_atomic_when_the_credit_step_fails` (Lab 08): the credit step is made to fail after the debit; the wallet is unchanged and no order row exists |
| **Consistency** | A balance never goes below zero; the price is the current saved rate | `UPDATE ... WHERE amount_minor >= ?` plus `CHECK (amount_minor >= 0)` in the schema; `seenRate` must equal the saved rate or the order is `REJECTED / RATE_CHANGED` | `test_insufficient_funds`, `test_rate_changed_is_rejected_and_saved` |
| **Isolation** ("Insulation") | Two purchases must not both spend the same old balance | `BEGIN IMMEDIATE` takes the write lock **before** the balance is read, so a second order waits and then sees the new balance | `test_two_parallel_orders_cannot_overspend` (4 orders at once, only those that fit succeed) |
| **Durability** | A confirmed order stays confirmed | The answer is sent only after `COMMIT`; the answer itself is stored in `orders.response_json` | `GET /orders/{requestId}` after a restart returns the same answer |

## The coordinating server

The phone only **asks** for a purchase. The web service is the coordinating
server: it decides, writes the decision (the `orders` row) and is the only
place where "it happened" is true. The app shows "Confirmed by the service"
only after a `CONFIRMED` answer (`mobile/lib/screens/order_screen.dart`). A
screen state alone proves nothing.

Lab 08 adds a second outside party, NBP. The transaction does **not** include
it: an order never calls NBP, it uses the rate the service has already saved
(`test_buy_works_while_nbp_is_down`, screenshot
`08-order-confirmed-nbp-down.png`). A transaction that waited for an external
service on every buy would be slower and would fail whenever NBP fails.

## Longevity, vulnerability to errors, heterogeneity

| Slide property | What it means here | What we do |
| --- | --- | --- |
| Longevity | The user may fill in the order, lose signal in a tram and come back much later | No locks are held while the user thinks. The transaction is a few milliseconds on the server. The phone keeps the `requestId` of the order it sent. |
| Vulnerability to errors | The request or the reply can be lost | Timeout = "result not known yet", never "failed"; outcome query; safe retry with the same `requestId` (below) |
| Heterogeneity | Android, iOS, web; Wi-Fi, LTE; a slow external source | One JSON API for all clients; `X-Client` in the log; the NBP call has its own 5 s limit so the phone's 10 s limit is not used up |

## After a timeout: the unresolved state

After a timeout the phone cannot know whether the service committed and
only the reply was lost. A blind repeat with a **new** id could buy twice.
What the app does (evidence: `docs/screenshots/lab08/10` to `12`):

1. **Stable operation identity.** Every order carries a `requestId` (UUID made
   on the phone). `orders.request_id` is the primary key, so the service runs
   an id at most once; a repeat gets the saved answer with
   `Idempotent-Replayed: true`.
2. **Unresolved state.** No answer shows "No connection to the service: result
   not known yet", red, with "Check order status". Nothing is shown as failed
   or done (`10-order-result-unknown.png`).
3. **Outcome query.** "Check order status" calls `GET /orders/{requestId}`:
   `CONFIRMED` / `REJECTED` (the server decided) or `NOT_FOUND` (it never
   arrived: "Not executed, you can send it again",
   `11-order-outcome-not-found.png`).
4. **Safe retry.** "Send the same order again" reuses the same `requestId`, so
   even if the first request did arrive in the meantime, only one purchase
   happens (`12-order-confirmed-after-retry.png`;
   `test_lost_reply_outcome_query_then_retry_runs_once`; demo steps M4 and M5
   in `docs/lab08-demo-output.txt`).

## Check questions

**Why is it risky for the phone to coordinate the transaction?** It can be
switched off or lose the network between steps, and it can be modified. If
it decided, a lost connection after "debit" could leave the wallet half
changed, and a modified app could confirm anything. The server is always on,
on the fixed network, and holds the database.

**Which property is hardest to keep when the device is offline?** Isolation
and consistency together: an offline phone can't see other orders or the
current rate, so anything it "commits" locally may conflict. That is why our
app does not commit orders offline at all; it only shows saved data, marked
with its time (Lab 07), and sends the order when it can reach the service.

**Is the history read a transaction?** It is a read with a side effect (it
may save new NBP rows). The rows of one NBP answer are saved in one
transaction (`RateService._save_rows`), so a half-saved table is impossible;
a failed or invalid answer saves nothing.
