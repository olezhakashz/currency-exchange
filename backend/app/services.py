"""Service layer: RateService, WalletRepository and OrderService (see classes-server.puml).

OrderService is the only place that decides whether an order succeeded.
Its decision is the row it writes to the `orders` table.
"""
import json
import logging
import re
import sqlite3
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from .errors import ApiError
from .nbp import MAX_RANGE_DAYS, NbpClient, NbpError
from .money import decimals, from_minor, pln_value_minor, rate_from_e4, rate_to_e4, to_minor

WARSAW = ZoneInfo("Europe/Warsaw")
NBP_PUBLISH_TIME = time(12, 30)  # table A is out by about 12:15 Warsaw time
BASE = "PLN"
MAX_ORDER_AMOUNT = Decimal("1000000")
CODE_RE = re.compile(r"^[A-Z]{3}$")
log = logging.getLogger("uvicorn.error")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def expected_latest_nbp_day(now: datetime | None = None) -> date:
    """Newest table A that should exist now (weekends skipped, holidays ignored)."""
    now = (now or datetime.now(timezone.utc)).astimezone(WARSAW)
    day = now.date()
    if day.weekday() < 5 and now.time() >= NBP_PUBLISH_TIME:
        return day
    day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


# --------------------------------------------------------------------------
class RateService:
    """Rates from the external source (NBP), through the saved copy in the database.

    Lab 08. The phone never talks to NBP; it asks this service. The service:
      1. serves what is saved in `rates`;
      2. before that, asks NBP when the saved data may be out of date, at most
         once per `refresh_seconds` for the same data (`rate_fetches`);
      3. if NBP fails, still serves the saved copy and says so in `source`
         (status UNAVAILABLE / BAD_DATA, when, why), so the app can show it.
         Only when nothing is saved at all is the answer 503 NBP_UNAVAILABLE.

    Orders never call NBP: they use the saved rate, so a buy does not depend
    on the external source being up (the write path stays inside our system).
    """

    CURRENT = "table A"

    def __init__(self, conn: sqlite3.Connection, nbp: NbpClient | None = None,
                 refresh_seconds: int = 600, currencies: tuple[str, ...] = (), official: bool = True):
        self.conn = conn
        self.nbp = nbp
        self.refresh_seconds = refresh_seconds
        self.currencies = set(currencies)
        self.row_source = "NBP" if official else "NBP_SUBSTITUTE"

    # ---- current table ------------------------------------------------------
    def current_rates(self) -> dict:
        if self.nbp and self._saved_may_be_old() and not self._asked_recently(self.CURRENT):
            self._call(self.CURRENT, self._fetch_current)
        rows = self.conn.execute(
            """SELECT r.currency, r.effective_date, r.mid_e4, r.fetched_at, r.source FROM rates r
               WHERE r.effective_date = (SELECT MAX(effective_date) FROM rates WHERE currency = r.currency)
               ORDER BY r.currency"""
        ).fetchall()
        source = self._source(self.CURRENT)
        if not rows:
            if self.nbp:
                raise ApiError(503, "NBP_UNAVAILABLE",
                               "No saved exchange rates and NBP could not be reached. Try again later.",
                               [{"field": "source", "problem": source.get("message") or "no answer"}])
            raise ApiError(503, "RATES_UNAVAILABLE", "No saved exchange rates yet. Try again later.")
        effective = max(r["effective_date"] for r in rows)
        source["savedAt"] = max(r["fetched_at"] for r in rows)
        return {
            "effectiveDate": effective,
            "stale": self._is_stale(effective),
            "rates": [{"code": r["currency"], "mid": float(rate_from_e4(r["mid_e4"])), "source": r["source"]}
                      for r in rows],
            "source": source,
        }

    def _saved_may_be_old(self) -> bool:
        row = self.conn.execute("SELECT MAX(effective_date) AS d FROM rates").fetchone()
        return row["d"] is None or date.fromisoformat(row["d"]) < expected_latest_nbp_day()

    def _is_stale(self, effective: str) -> bool:
        """Newer rates should exist than the ones we have.

        Not stale when NBP itself was asked after the expected publication and
        had nothing newer (a holiday): then our copy is the newest there is.
        If that last call failed we cannot know, so it counts as stale."""
        expected = expected_latest_nbp_day()
        if date.fromisoformat(effective) >= expected:
            return False
        last = self.conn.execute(
            "SELECT outcome, created_at FROM rate_fetches WHERE target = ? ORDER BY id DESC LIMIT 1",
            (self.CURRENT,)).fetchone()
        published = datetime.combine(expected, NBP_PUBLISH_TIME, WARSAW)
        return not (last and last["outcome"] == "OK" and datetime.fromisoformat(last["created_at"]) >= published)

    def _fetch_current(self) -> tuple[int, str]:
        table = self.nbp.current_table()
        wanted = {c: m for c, m in table.rates.items() if not self.currencies or c in self.currencies}
        saved = self._save_rows((code, table.effective_date, mid) for code, mid in wanted.items())
        return saved, f"table of {table.effective_date}, {len(wanted)} currencies"

    # ---- history of one currency -------------------------------------------
    def history(self, code: str, days: int) -> dict:
        code = code.strip().upper()
        if not CODE_RE.match(code) or code == BASE:
            raise ApiError(400, "UNKNOWN_CURRENCY", "Currency must be a 3-letter code other than PLN.",
                           [{"field": "code", "problem": "expected 3 letters, e.g. EUR"}])
        if not 1 <= days <= MAX_RANGE_DAYS:
            raise ApiError(400, "INVALID_RANGE", f"days must be 1 to {MAX_RANGE_DAYS} (NBP limit).",
                           [{"field": "days", "problem": f"must be 1..{MAX_RANGE_DAYS}"}])
        if self.current_rate_e4(code) is None:
            raise ApiError(400, "UNKNOWN_CURRENCY", f"No NBP rate for currency {code}.",
                           [{"field": "code", "problem": "not in NBP table A"}])
        end = datetime.now(timezone.utc).astimezone(WARSAW).date()
        start = end - timedelta(days=days - 1)
        target = f"{code} {start}..{end}"
        if self.nbp and not self._asked_recently(target):
            self._call(target, lambda: self._fetch_series(code, start, end))
        rows = self.conn.execute(
            "SELECT effective_date, mid_e4, source FROM rates WHERE currency = ? "
            "AND effective_date BETWEEN ? AND ? ORDER BY effective_date",
            (code, start.isoformat(), end.isoformat())).fetchall()
        source = self._source(target)
        if not rows and source["status"] in ("UNAVAILABLE", "BAD_DATA"):
            raise ApiError(503, "NBP_UNAVAILABLE",
                           f"History of {code} is not saved and NBP could not be reached. Try again later.",
                           [{"field": "source", "problem": source.get("message") or "no answer"}])
        return {
            "code": code, "from": start.isoformat(), "to": end.isoformat(),
            "points": [{"date": r["effective_date"], "mid": float(rate_from_e4(r["mid_e4"])),
                        "source": r["source"]} for r in rows],
            "source": source,
        }

    def _fetch_series(self, code: str, start: date, end: date) -> tuple[int, str]:
        series = self.nbp.series(code, start, end)
        saved = self._save_rows((code, day, mid) for day, mid in series.points)
        return saved, f"{len(series.points)} days"

    # ---- shared -------------------------------------------------------------
    def _save_rows(self, rows) -> int:
        """One transaction: all rows of an answer are saved, or none."""
        now = _now_iso()
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            n = 0
            for code, day, mid in rows:
                cur = self.conn.execute(
                    """INSERT INTO rates (currency, effective_date, mid_e4, fetched_at, source)
                       VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(currency, effective_date) DO UPDATE
                       SET mid_e4 = excluded.mid_e4, fetched_at = excluded.fetched_at, source = excluded.source
                       WHERE rates.source IN ('SAMPLE', 'NBP_SUBSTITUTE')""",
                    (code, day, rate_to_e4(mid), now, self.row_source))
                n += cur.rowcount
            self.conn.execute("COMMIT")
            return n
        except Exception:
            if self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
            raise

    def _asked_recently(self, target: str) -> bool:
        row = self.conn.execute(
            "SELECT created_at FROM rate_fetches WHERE target = ? ORDER BY id DESC LIMIT 1", (target,)).fetchone()
        if row is None:
            return False
        age = datetime.now(timezone.utc) - datetime.fromisoformat(row["created_at"])
        return age.total_seconds() < self.refresh_seconds

    def _call(self, target: str, work) -> None:
        """Ask NBP once and record how it ended. Never raises for NBP problems."""
        rows, outcome, detail = 0, "OK", None
        try:
            rows, detail = work()
        except NbpError as e:
            outcome, detail = e.outcome, e.message
        log.info("NBP %s -> %s (%s ms) %s", target, outcome, self.nbp.last_duration_ms, detail or "")
        self.conn.execute(
            "INSERT INTO rate_fetches (target, url, outcome, detail, rows_saved, duration_ms, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (target, self.nbp.last_url, outcome, detail, rows, self.nbp.last_duration_ms, _now_iso()))

    def _source(self, target: str) -> dict:
        """What the app is told about the external source for this answer."""
        if not self.nbp:
            return {"provider": "NBP", "status": "OFF", "official": False,
                    "message": "No external source configured; saved rates only."}
        row = self.conn.execute(
            "SELECT outcome, detail, created_at FROM rate_fetches WHERE target = ? ORDER BY id DESC LIMIT 1",
            (target,)).fetchone()
        src = {"provider": "NBP", "official": self.row_source == "NBP", "url": self.nbp.base_url}
        if row is None:
            src.update(status="NOT_ASKED", message="Saved rates are current; NBP was not asked.")
        else:
            src.update(status=row["outcome"], checkedAt=row["created_at"], message=row["detail"])
        return src

    def current_rate_e4(self, currency: str) -> int | None:
        row = self.conn.execute(
            "SELECT mid_e4 FROM rates WHERE currency = ? ORDER BY effective_date DESC LIMIT 1", (currency,)
        ).fetchone()
        return row["mid_e4"] if row else None


# --------------------------------------------------------------------------
class WalletRepository:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def balances(self, user_id: int) -> dict:
        rows = self.conn.execute(
            "SELECT currency, amount_minor FROM balances WHERE user_id = ? "
            "ORDER BY currency <> 'PLN', currency",
            (user_id,),
        ).fetchall()
        return {r["currency"]: from_minor(r["amount_minor"]) for r in rows}

    def withdraw(self, user_id: int, currency: str, minor: int) -> bool:
        """Take money out only if there is enough. False means 'not enough'."""
        cur = self.conn.execute(
            "UPDATE balances SET amount_minor = amount_minor - ? "
            "WHERE user_id = ? AND currency = ? AND amount_minor >= ?",
            (minor, user_id, currency, minor),
        )
        return cur.rowcount == 1

    def deposit(self, user_id: int, currency: str, minor: int) -> None:
        self.conn.execute(
            "INSERT INTO balances (user_id, currency, amount_minor) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id, currency) DO UPDATE SET amount_minor = amount_minor + excluded.amount_minor",
            (user_id, currency, minor),
        )

    def available_minor(self, user_id: int, currency: str) -> int:
        row = self.conn.execute(
            "SELECT amount_minor FROM balances WHERE user_id = ? AND currency = ?", (user_id, currency)
        ).fetchone()
        return row["amount_minor"] if row else 0


# --------------------------------------------------------------------------
class OrderService:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.rates = RateService(conn)
        self.wallet = WalletRepository(conn)

    # ---- validation at the service boundary --------------------------------
    def validate(self, side: str, currency: str, amount: Decimal, seen_rate: Decimal) -> str:
        currency = currency.strip().upper()
        if not CODE_RE.match(currency):
            raise ApiError(400, "UNKNOWN_CURRENCY", "Currency must be a 3-letter ISO code.",
                           [{"field": "currency", "problem": "expected 3 letters, e.g. EUR"}])
        if currency == BASE:
            raise ApiError(400, "UNKNOWN_CURRENCY", "PLN is the wallet's base currency and cannot be ordered.",
                           [{"field": "currency", "problem": "choose a foreign currency"}])
        if not amount.is_finite() or amount <= 0:
            raise ApiError(400, "INVALID_AMOUNT", "Amount must be greater than 0.",
                           [{"field": "amount", "problem": "must be > 0"}])
        if decimals(amount) > 2:
            raise ApiError(400, "INVALID_AMOUNT", "Amount can have at most 2 decimal places.",
                           [{"field": "amount", "problem": "at most 2 decimal places"}])
        if amount > MAX_ORDER_AMOUNT:
            raise ApiError(400, "INVALID_AMOUNT", "Amount is above the limit of 1 000 000 per order.",
                           [{"field": "amount", "problem": "must be <= 1000000"}])
        if not seen_rate.is_finite() or seen_rate <= 0 or decimals(seen_rate) > 4:
            raise ApiError(400, "INVALID_RATE", "seenRate must be > 0 with at most 4 decimal places.",
                           [{"field": "seenRate", "problem": "must be > 0, max 4 decimals"}])
        if self.rates.current_rate_e4(currency) is None:
            raise ApiError(400, "UNKNOWN_CURRENCY", f"No NBP rate for currency {currency}.",
                           [{"field": "currency", "problem": "not in NBP table A"}])
        return currency

    # ---- write path --------------------------------------------------------
    def execute(self, user_id: int, request_id: str, side: str, currency: str,
                amount: Decimal, seen_rate: Decimal) -> tuple[int, dict, bool]:
        """Returns (http_status, body, replayed)."""
        currency = self.validate(side, currency, amount, seen_rate)
        amount_minor, seen_e4 = to_minor(amount), rate_to_e4(seen_rate)

        # BEGIN IMMEDIATE takes the write lock now, so two orders cannot
        # both read the same balance and both spend it (scenario S11).
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            saved = self.conn.execute("SELECT * FROM orders WHERE request_id = ?", (request_id,)).fetchone()
            if saved is not None:
                self.conn.execute("ROLLBACK")
                return self._replay(saved, user_id, side, currency, amount_minor, seen_e4)

            rate_e4 = self.rates.current_rate_e4(currency)
            pln_minor = pln_value_minor(amount_minor, rate_e4)

            if rate_e4 != seen_e4:
                status, body = 409, {
                    "requestId": request_id, "status": "REJECTED", "reason": "RATE_CHANGED",
                    "currentRate": float(rate_from_e4(rate_e4)),
                }
                self._save(request_id, user_id, side, currency, amount_minor, seen_e4, None, None, body)
            else:
                pay_cur, pay_minor, get_cur, get_minor = (
                    (BASE, pln_minor, currency, amount_minor) if side == "BUY"
                    else (currency, amount_minor, BASE, pln_minor)
                )
                if not self.wallet.withdraw(user_id, pay_cur, pay_minor):
                    status, body = 409, {
                        "requestId": request_id, "status": "REJECTED", "reason": "INSUFFICIENT_FUNDS",
                        "needed": {pay_cur: from_minor(pay_minor)},
                        "available": {pay_cur: from_minor(self.wallet.available_minor(user_id, pay_cur))},
                    }
                    self._save(request_id, user_id, side, currency, amount_minor, seen_e4, None, None, body)
                else:
                    self.wallet.deposit(user_id, get_cur, get_minor)
                    status, body = 200, {
                        "requestId": request_id, "status": "CONFIRMED", "side": side,
                        "currency": currency, "amount": from_minor(amount_minor),
                        "rateUsed": float(rate_from_e4(rate_e4)), "plnAmount": from_minor(pln_minor),
                        "balances": self.wallet.balances(user_id),
                    }
                    self._save(request_id, user_id, side, currency, amount_minor, seen_e4, rate_e4, pln_minor, body)
            self.conn.execute("COMMIT")
            return status, body, False
        except Exception:
            if self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
            raise

    def _save(self, request_id, user_id, side, currency, amount_minor, seen_e4, rate_e4, pln_minor, body):
        self.conn.execute(
            """INSERT INTO orders (request_id, user_id, side, currency, amount_minor, seen_rate_e4,
                                   rate_used_e4, pln_minor, status, reason, response_json, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (request_id, user_id, side, currency, amount_minor, seen_e4, rate_e4, pln_minor,
             body["status"], body.get("reason"), json.dumps(body), _now_iso()),
        )

    def _replay(self, saved, user_id, side, currency, amount_minor, seen_e4):
        same_order = (saved["user_id"], saved["side"], saved["currency"], saved["amount_minor"],
                      saved["seen_rate_e4"]) == (user_id, side, currency, amount_minor, seen_e4)
        if not same_order:
            raise ApiError(409, "REQUEST_ID_REUSED",
                           "This requestId was already used for a different order. Make a new requestId.",
                           [{"field": "requestId", "problem": "already used"}])
        body = json.loads(saved["response_json"])
        return (200 if saved["status"] == "CONFIRMED" else 409), body, True

    # ---- read path ---------------------------------------------------------
    def status(self, user_id: int, request_id: str) -> tuple[int, dict]:
        saved = self.conn.execute(
            "SELECT response_json, created_at FROM orders WHERE request_id = ? AND user_id = ?",
            (request_id, user_id),
        ).fetchone()
        if saved is None:
            # Another user's order also looks NOT_FOUND, so IDs leak nothing.
            return 404, {"requestId": request_id, "status": "NOT_FOUND"}
        body = json.loads(saved["response_json"])
        body["createdAt"] = saved["created_at"]
        return 200, body
