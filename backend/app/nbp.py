"""Lab 08: client for the external data source, the NBP Web API (table A, mid rates).

This module is the *external-data boundary*. Everything that comes from NBP
passes through here and is checked before the service saves it:

  * the call has a time limit (NBP_TIMEOUT_SECONDS), so a slow NBP cannot
    hold a phone's request for longer than the phone waits (10 s);
  * the answer must have the documented JSON shape, 3-letter codes, dates
    YYYY-MM-DD and mid rates > 0. One bad value rejects the whole answer:
    nothing half-checked reaches the database;
  * every failure becomes one NbpError with an `outcome` the service records:
      UNAVAILABLE  no answer, timeout, or HTTP 5xx / 429 (try again later)
      NO_DATA      HTTP 404 "Brak danych": no table for that day or range
                   (weekend, holiday, before publication). Not an error for
                   history, it just means an empty list.
      BAD_DATA     NBP answered, but not with what the documentation describes

API used (https://api.nbp.pl/, no key):
  GET {base}/exchangerates/tables/A/?format=json                   current table
  GET {base}/exchangerates/rates/A/{code}/{from}/{to}/?format=json one currency, range (max 93 days)

The same paths are served by tools/fake_nbp.py, the documented test
substitute, so the client is the same in tests, in the demo and in real use.
"""
from __future__ import annotations

import json
import re
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Callable

CODE_RE = re.compile(r"^[A-Z]{3}$")
MAX_RANGE_DAYS = 93          # NBP refuses longer ranges (400 "Przekroczony limit 93 dni")
USER_AGENT = "currency-exchange-lab/0.8 (student project)"

# fetch(url, timeout) -> (http_status, body_bytes). Replaceable in tests.
Fetch = Callable[[str, float], tuple[int, bytes]]


class NbpError(Exception):
    def __init__(self, outcome: str, message: str, http_status: int | None = None):
        super().__init__(message)
        self.outcome = outcome
        self.message = message
        self.http_status = http_status


@dataclass(frozen=True)
class Table:
    effective_date: str
    rates: dict[str, Decimal]       # code -> mid


@dataclass(frozen=True)
class Series:
    code: str
    points: list[tuple[str, Decimal]]   # (effective_date, mid), oldest first


def urllib_fetch(url: str, timeout: float) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status, res.read(2_000_000)
    except urllib.error.HTTPError as e:            # NBP answered with 4xx / 5xx
        return e.code, e.read(10_000)
    except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as e:
        reason = getattr(e, "reason", e)
        raise NbpError("UNAVAILABLE", f"NBP could not be reached: {reason}") from e


class NbpClient:
    def __init__(self, base_url: str, timeout: float = 5.0, fetch: Fetch | None = None):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._fetch = fetch or urllib_fetch
        self.last_url = ""
        self.last_duration_ms = 0

    # ---- public calls -----------------------------------------------------
    def current_table(self) -> Table:
        data = self._get_json("/exchangerates/tables/A/")
        if not isinstance(data, list) or not data:
            raise NbpError("BAD_DATA", "Expected a non-empty list of tables.")
        return _parse_table(data[-1])

    def series(self, code: str, start: date, end: date) -> Series:
        if not CODE_RE.match(code):
            raise ValueError(f"bad currency code {code!r}")
        if (end - start).days + 1 > MAX_RANGE_DAYS or end < start:
            raise ValueError("range must be 1 to 93 days")
        data = self._get_json(f"/exchangerates/rates/A/{code}/{start.isoformat()}/{end.isoformat()}/")
        return _parse_series(data, code)

    # ---- plumbing ---------------------------------------------------------
    def _get_json(self, path: str):
        url = f"{self.base_url}{path}?format=json"
        self.last_url = url
        started = time.monotonic()
        try:
            status, body = self._fetch(url, self.timeout)
        finally:
            self.last_duration_ms = int((time.monotonic() - started) * 1000)
        if status == 404:
            raise NbpError("NO_DATA", "NBP has no data for this day or range (404).", 404)
        if status == 429 or status >= 500:
            raise NbpError("UNAVAILABLE", f"NBP answered HTTP {status}.", status)
        if status != 200:
            text = body[:200].decode("utf-8", "replace").strip()
            raise NbpError("BAD_DATA", f"NBP answered HTTP {status}: {text}", status)
        try:
            return json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise NbpError("BAD_DATA", "NBP answer is not JSON.", status) from None


# ---- checks at the boundary -----------------------------------------------
def _check_date(value) -> str:
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        raise NbpError("BAD_DATA", f"Bad effectiveDate {value!r}.") from None


def _check_mid(value, code: str) -> Decimal:
    try:
        mid = Decimal(str(value))
    except InvalidOperation:
        raise NbpError("BAD_DATA", f"Bad mid rate for {code}: {value!r}.") from None
    if isinstance(value, bool) or not mid.is_finite() or mid <= 0 or mid > 100000:
        raise NbpError("BAD_DATA", f"Mid rate for {code} out of range: {value!r}.")
    return mid.quantize(Decimal("0.0001"))


def _parse_table(t) -> Table:
    if not isinstance(t, dict) or not isinstance(t.get("rates"), list):
        raise NbpError("BAD_DATA", "Table has no 'rates' list.")
    day = _check_date(t.get("effectiveDate"))
    rates: dict[str, Decimal] = {}
    for r in t["rates"]:
        code = r.get("code") if isinstance(r, dict) else None
        if not isinstance(code, str) or not CODE_RE.match(code):
            raise NbpError("BAD_DATA", f"Bad currency code {code!r}.")
        rates[code] = _check_mid(r.get("mid"), code)
    if not rates:
        raise NbpError("BAD_DATA", "Table has no rates.")
    return Table(day, rates)


def _parse_series(data, code: str) -> Series:
    if not isinstance(data, dict) or data.get("code") != code or not isinstance(data.get("rates"), list):
        raise NbpError("BAD_DATA", f"Expected the series of {code}.")
    points = []
    for r in data["rates"]:
        if not isinstance(r, dict):
            raise NbpError("BAD_DATA", "Bad item in series.")
        points.append((_check_date(r.get("effectiveDate")), _check_mid(r.get("mid"), code)))
    points.sort()
    return Series(code, points)
