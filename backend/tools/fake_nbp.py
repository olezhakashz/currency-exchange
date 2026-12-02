"""Lab 08: documented TEST SUBSTITUTE for the NBP Web API.

Serves the same paths and JSON shapes as https://api.nbp.pl/api for table A,
with SIMULATED rates (not real NBP values), so the service can be shown and
tested when the real NBP is unreachable (no internet in the lab, a proxy that
blocks api.nbp.pl, or NBP down) and so that NBP failures can be caused on
purpose. Every answer has the header `X-Data: SIMULATED`.

    python tools/fake_nbp.py --port 8090                 serve
    NBP_BASE_URL=http://127.0.0.1:8090/api               in backend/.env

Failure modes, switched while it runs (curl http://127.0.0.1:8090/_mode/down):
    ok      normal answers
    down    HTTP 503 for every call (NBP has a problem)
    slow    waits 8 s before answering (longer than NBP_TIMEOUT_SECONDS)
    bad     HTTP 200 with an HTML page instead of JSON
    nodata  HTTP 404 "Brak danych" for every call
Stopping the process gives "connection refused" (NBP unreachable).
    /_lag/1 pretends today's table is not out yet (newest = previous working
    day); /_lag/0 "publishes" it. Used to show a stale saved copy.

Paths served (same as NBP, ?format=json is accepted and ignored):
    /api/exchangerates/tables/A/
    /api/exchangerates/tables/A/{date}/
    /api/exchangerates/tables/A/{from}/{to}/
    /api/exchangerates/rates/A/{code}/
    /api/exchangerates/rates/A/{code}/{from}/{to}/

Rates are made from data/nbp-table-a-sample.json: each working day the mid
moves by a small amount computed from the date, so the same day always gives
the same value. Weekends and fixed Polish public holidays have no table.
"""
import argparse
import json
import math
import re
import sys
import threading
import time
import zlib
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

SAMPLE = Path(__file__).resolve().parent.parent / "data" / "nbp-table-a-sample.json"
WARSAW = ZoneInfo("Europe/Warsaw")
HOLIDAYS = {(1, 1), (1, 6), (5, 1), (5, 3), (8, 15), (11, 1), (11, 11), (12, 24), (12, 25), (12, 26)}
MODES = ("ok", "down", "slow", "bad", "nodata")

BASE = {r["code"]: (r["currency"], r["mid"]) for r in json.loads(SAMPLE.read_text(encoding="utf-8"))[0]["rates"]}


def is_table_day(d: date) -> bool:
    return d.weekday() < 5 and (d.month, d.day) not in HOLIDAYS


def latest_table_day(now: datetime | None = None) -> date:
    now = (now or datetime.now(WARSAW)).astimezone(WARSAW)
    d = now.date()
    if not (is_table_day(d) and now.hour * 60 + now.minute >= 12 * 60 + 15):
        d -= timedelta(days=1)
    while not is_table_day(d):
        d -= timedelta(days=1)
    return d


def newest_day() -> date:
    """Newest table this substitute admits to, after the simulated lag."""
    d = latest_table_day()
    for _ in range(State.lag):
        d -= timedelta(days=1)
        while not is_table_day(d):
            d -= timedelta(days=1)
    return d


def mid(code: str, d: date) -> float:
    """Simulated mid: base value +- about 2 %, smooth over days, fixed per date."""
    base = BASE[code][1]
    n = d.toordinal()
    wave = 0.012 * math.sin(n / 9.0 + len(code)) + 0.006 * math.sin(n / 3.1)
    jitter = ((zlib.crc32(f"{code}{d}".encode()) % 1000) / 1000 - 0.5) * 0.004
    return round(base * (1 + wave + jitter), 4)


def table_no(d: date) -> str:
    n = sum(1 for i in range(d.timetuple().tm_yday) if is_table_day(date(d.year, 1, 1) + timedelta(days=i)))
    return f"{n:03d}/A/NBP/{d.year}"


def table(d: date) -> dict:
    return {"table": "A", "no": table_no(d), "effectiveDate": d.isoformat(),
            "rates": [{"currency": name, "code": c, "mid": mid(c, d)} for c, (name, _) in BASE.items()]}


def days(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)
            if is_table_day(start + timedelta(days=i)) and start + timedelta(days=i) <= newest_day()]


class State:
    mode = "ok"
    calls = 0
    lag = 0


class Handler(BaseHTTPRequestHandler):
    server_version = "fake-nbp/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write(f"[fake-nbp {State.mode}] {self.address_string()} {fmt % args}\n")

    def _send(self, status: int, body, ctype="application/json; charset=utf-8"):
        raw = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("X-Data", "SIMULATED")
        self.end_headers()
        self.wfile.write(raw)

    def _text(self, status: int, text: str):
        self._send(status, text.encode("utf-8"), "text/plain; charset=utf-8")

    def do_GET(self):  # noqa: N802
        path = self.path.split("?", 1)[0].rstrip("/")
        m = re.fullmatch(r"/_mode/(\w+)", path)
        if m:
            if m.group(1) not in MODES:
                return self._text(400, f"modes: {', '.join(MODES)}")
            State.mode = m.group(1)
            return self._send(200, {"mode": State.mode})
        m = re.fullmatch(r"/_lag/(\d)", path)
        if m:
            State.lag = int(m.group(1))
            return self._send(200, {"lag": State.lag, "newest": newest_day().isoformat()})
        if path == "/_status":
            return self._send(200, {"mode": State.mode, "calls": State.calls, "lag": State.lag})

        State.calls += 1
        if State.mode == "down":
            return self._text(503, "503 Service Unavailable")
        if State.mode == "slow":
            time.sleep(8)
        if State.mode == "bad":
            return self._send(200, b"<html><body>Przerwa techniczna</body></html>", "text/html")
        if State.mode == "nodata":
            return self._text(404, "404 NotFound - Not Found - Brak danych")
        try:
            status, body = self._answer(path)
        except ValueError:
            status, body = 400, "400 BadRequest - Błędny zakres dat / Invalid date range"
        if isinstance(body, str):
            return self._text(status, body)
        return self._send(status, body)

    def _answer(self, path: str):
        p = path.removeprefix("/api/exchangerates")
        if p == "/tables/A":
            return 200, [table(newest_day())]
        m = re.fullmatch(r"/tables/A/(\d{4}-\d\d-\d\d)(?:/(\d{4}-\d\d-\d\d))?", p)
        if m:
            start = date.fromisoformat(m.group(1))
            end = date.fromisoformat(m.group(2)) if m.group(2) else start
            return self._range(start, end, lambda ds: [table(d) for d in ds])
        m = re.fullmatch(r"/rates/A/([A-Za-z]{3})(?:/(\d{4}-\d\d-\d\d)/(\d{4}-\d\d-\d\d))?", p)
        if m:
            code = m.group(1).upper()
            if code not in BASE:
                return 404, "404 NotFound - Not Found - Brak danych"
            if m.group(2):
                start, end = date.fromisoformat(m.group(2)), date.fromisoformat(m.group(3))
            else:
                start = end = newest_day()
            return self._range(start, end, lambda ds: {
                "table": "A", "currency": BASE[code][0], "code": code,
                "rates": [{"no": table_no(d), "effectiveDate": d.isoformat(), "mid": mid(code, d)} for d in ds]})
        return 404, "404 NotFound"

    @staticmethod
    def _range(start: date, end: date, make):
        if end < start:
            raise ValueError
        if (end - start).days + 1 > 93:
            return 400, "400 BadRequest - Przekroczony limit 93 dni / Limit of 93 days has been exceeded"
        ds = days(start, end)
        if not ds:
            return 404, "404 NotFound - Not Found - Brak danych"
        return 200, make(ds)


def serve(port: int, host: str = "127.0.0.1", mode: str = "ok") -> ThreadingHTTPServer:
    """Start in a background thread (used by tests). Returns the server; call shutdown()."""
    State.mode, State.calls, State.lag = mode, 0, 0
    srv = ThreadingHTTPServer((host, port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8090)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--mode", choices=MODES, default="ok")
    args = ap.parse_args()
    State.mode = args.mode
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Fake NBP (SIMULATED data) on http://{args.host}:{args.port}/api  mode={State.mode}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
