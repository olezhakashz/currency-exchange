"""Lab 08: external data (NBP current and historical rates) and its failures,
plus the Week 08 transaction properties (atomic buy, lost reply).

The external source is tools/fake_nbp.py (the documented test substitute),
started in a thread on a free port, so these tests run without internet.
"""
import json
import socket
import sqlite3
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db
from app.config import Settings
from app.main import create_app
from app.nbp import NbpClient, NbpError
from app.services import WARSAW, WalletRepository
from seed import SAMPLE, load_rates
from tools import fake_nbp

SECRET = "test-secret-key-0123456789abcdef0123456789"
CODES = ("USD", "EUR", "CHF", "GBP", "CZK", "JPY", "UAH", "NOK")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture()
def nbp():
    port = free_port()
    srv = fake_nbp.serve(port)
    yield f"http://127.0.0.1:{port}/api"
    srv.shutdown()
    srv.server_close()


def make(tmp_path: Path, nbp_url: str, seed=True, timeout=2.0, refresh=600):
    settings = Settings(database_path=tmp_path / "t.db", secret_key=SECRET, token_ttl_seconds=3600,
                        start_balance_pln="1000.00", nbp_base_url=nbp_url, nbp_timeout_seconds=timeout,
                        nbp_refresh_seconds=refresh, rate_currencies=CODES)
    app = create_app(settings)
    if seed:
        conn = db.connect(settings.database_path)
        load_rates(conn, json.loads(SAMPLE.read_text())[0])
        conn.close()
    return TestClient(app), settings.database_path


def rows(path, sql, args=()):
    conn = sqlite3.connect(path)
    out = conn.execute(sql, args).fetchall()
    conn.close()
    return out


def register(client):
    r = client.post("/auth/register", json={"email": f"{uuid.uuid4().hex[:8]}@example.com",
                                            "password": "secret-pass-1"})
    return {"Authorization": f"Bearer {r.json()['token']}"}


def today_warsaw() -> date:
    return datetime.now(timezone.utc).astimezone(WARSAW).date()


# ---- the client at the boundary ---------------------------------------------
def fixed(status, body):
    return lambda url, timeout: (status, body if isinstance(body, bytes) else json.dumps(body).encode())


def test_client_parses_table():
    t = NbpClient("x", fetch=fixed(200, [{"table": "A", "effectiveDate": "2026-12-01",
                                         "rates": [{"code": "EUR", "mid": 4.23456}]}])).current_table()
    assert t.effective_date == "2026-12-01" and str(t.rates["EUR"]) == "4.2346"


@pytest.mark.parametrize("status, body, outcome", [
    (404, b"404 NotFound - Not Found - Brak danych", "NO_DATA"),
    (503, b"503 Service Unavailable", "UNAVAILABLE"),
    (429, b"Too many requests", "UNAVAILABLE"),
    (200, b"<html>maintenance</html>", "BAD_DATA"),
    (200, [], "BAD_DATA"),
    (200, [{"effectiveDate": "2026-12-01", "rates": [{"code": "EUR", "mid": -1}]}], "BAD_DATA"),
    (200, [{"effectiveDate": "yesterday", "rates": [{"code": "EUR", "mid": 4.2}]}], "BAD_DATA"),
    (200, [{"effectiveDate": "2026-12-01", "rates": [{"code": "euro", "mid": 4.2}]}], "BAD_DATA"),
])
def test_client_turns_every_failure_into_one_outcome(status, body, outcome):
    with pytest.raises(NbpError) as e:
        NbpClient("x", fetch=fixed(status, body)).current_table()
    assert e.value.outcome == outcome


def test_client_connection_refused_is_unavailable():
    with pytest.raises(NbpError) as e:
        NbpClient(f"http://127.0.0.1:{free_port()}/api", timeout=1).current_table()
    assert e.value.outcome == "UNAVAILABLE"


# ---- current rates through the service ----------------------------------
def test_rates_refreshed_from_nbp_and_saved(tmp_path, nbp):
    client, path = make(tmp_path, nbp)
    body = client.get("/rates").json()
    latest = fake_nbp.latest_table_day()
    assert body["effectiveDate"] == latest.isoformat()
    assert body["stale"] is False
    assert body["source"]["status"] == "OK" and body["source"]["official"] is False
    eur = next(r for r in body["rates"] if r["code"] == "EUR")
    assert eur == {"code": "EUR", "mid": fake_nbp.mid("EUR", latest), "source": "NBP_SUBSTITUTE"}
    assert rows(path, "SELECT outcome, rows_saved FROM rate_fetches") == [("OK", 8)]


def test_nbp_asked_at_most_once_per_refresh_period(tmp_path, nbp):
    client, path = make(tmp_path, nbp)
    fake_nbp.State.mode = "down"
    for _ in range(3):
        client.get("/rates")
    assert fake_nbp.State.calls == 1
    assert rows(path, "SELECT count(*) FROM rate_fetches") == [(1,)]


@pytest.mark.parametrize("mode, outcome", [("down", "UNAVAILABLE"), ("bad", "BAD_DATA")])
def test_nbp_failure_serves_saved_rates_and_says_so(tmp_path, nbp, mode, outcome):
    fake_nbp.State.mode = mode
    client, path = make(tmp_path, nbp)
    r = client.get("/rates")
    assert r.status_code == 200
    body = r.json()
    assert body["effectiveDate"] == "2026-11-06" and body["stale"] is True
    assert body["source"]["status"] == outcome and body["source"]["checkedAt"]
    assert body["source"]["message"]
    # nothing from a failed or bad answer was saved
    assert rows(path, "SELECT DISTINCT source FROM rates") == [("SAMPLE",)]


def test_nbp_unreachable_and_nothing_saved_is_503(tmp_path):
    client, _ = make(tmp_path, f"http://127.0.0.1:{free_port()}/api", seed=False)
    r = client.get("/rates")
    assert r.status_code == 503 and r.json()["error"]["code"] == "NBP_UNAVAILABLE"


def test_slow_nbp_is_cut_off_by_the_timeout(tmp_path, nbp):
    fake_nbp.State.mode = "slow"
    client, _ = make(tmp_path, nbp, timeout=1)
    started = time.monotonic()
    body = client.get("/rates").json()
    assert time.monotonic() - started < 4
    assert body["source"]["status"] == "UNAVAILABLE"


def test_admin_correction_is_not_overwritten_by_nbp(tmp_path, nbp):
    client, path = make(tmp_path, nbp, seed=False)
    client.get("/rates")
    day = fake_nbp.latest_table_day().isoformat()
    conn = sqlite3.connect(path)
    conn.execute("UPDATE rates SET mid_e4 = 50000, source = 'ADMIN' WHERE currency = 'EUR' AND effective_date = ?",
                 (day,))
    conn.execute("DELETE FROM rate_fetches")
    conn.commit()
    conn.close()
    client.get(f"/rates/EUR/history?days=5")
    assert rows(path, "SELECT mid_e4, source FROM rates WHERE currency='EUR' AND effective_date=?", (day,)) \
        == [(50000, "ADMIN")]


# ---- history ----------------------------------------------------------------
def test_history_from_nbp(tmp_path, nbp):
    client, path = make(tmp_path, nbp)
    body = client.get("/rates/EUR/history?days=30").json()
    end = today_warsaw()
    start = end - timedelta(days=29)
    expected = fake_nbp.days(start, end)
    assert (body["from"], body["to"]) == (start.isoformat(), end.isoformat())
    assert [p["date"] for p in body["points"]] == [d.isoformat() for d in expected]
    assert body["points"][-1]["mid"] == fake_nbp.mid("EUR", expected[-1])
    assert body["source"]["status"] == "OK"
    # saved, so the next read in the refresh period does not ask NBP again
    calls = fake_nbp.State.calls
    assert client.get("/rates/EUR/history?days=30").json()["points"] == body["points"]
    assert fake_nbp.State.calls == calls


def test_history_when_nbp_down_gives_what_is_saved(tmp_path, nbp):
    client, path = make(tmp_path, nbp)
    yesterday = (today_warsaw() - timedelta(days=1)).isoformat()
    conn = sqlite3.connect(path)
    conn.execute("INSERT OR REPLACE INTO rates VALUES ('EUR', ?, 42000, '2026-12-01T10:00:00+00:00', 'NBP')",
                 (yesterday,))
    conn.commit()
    conn.close()
    fake_nbp.State.mode = "down"
    body = client.get("/rates/EUR/history?days=7").json()
    assert [p["date"] for p in body["points"]] == [yesterday]
    assert body["source"]["status"] == "UNAVAILABLE"


def test_history_when_nbp_down_and_nothing_saved_is_503(tmp_path, nbp):
    client, _ = make(tmp_path, nbp)
    fake_nbp.State.mode = "down"
    r = client.get("/rates/GBP/history?days=3")
    assert r.status_code == 503 and r.json()["error"]["code"] == "NBP_UNAVAILABLE"


def test_history_no_data_is_an_empty_list(tmp_path, nbp):
    client, _ = make(tmp_path, nbp)
    fake_nbp.State.mode = "nodata"
    body = client.get("/rates/CHF/history?days=2").json()
    assert body["source"]["status"] == "NO_DATA"
    assert all(p["date"] != today_warsaw().isoformat() or p["source"] != "NBP" for p in body["points"])


@pytest.mark.parametrize("url, code", [
    ("/rates/EUR/history?days=0", "INVALID_RANGE"),
    ("/rates/EUR/history?days=94", "INVALID_RANGE"),
    ("/rates/PLN/history", "UNKNOWN_CURRENCY"),
    ("/rates/XYZ/history", "UNKNOWN_CURRENCY"),
    ("/rates/EURO/history", "UNKNOWN_CURRENCY"),
])
def test_history_input_is_checked_before_nbp_is_asked(tmp_path, nbp, url, code):
    client, _ = make(tmp_path, nbp)
    calls = fake_nbp.State.calls
    r = client.get(url)
    assert r.status_code == 400 and r.json()["error"]["code"] == code
    assert fake_nbp.State.calls == calls


# ---- write path does not depend on the external source -----------------------
def test_buy_works_while_nbp_is_down(tmp_path, nbp):
    fake_nbp.State.mode = "down"
    client, path = make(tmp_path, nbp)
    h = register(client)
    seen = next(r["mid"] for r in client.get("/rates").json()["rates"] if r["code"] == "EUR")
    calls = fake_nbp.State.calls
    r = client.post("/orders", headers=h, json={"requestId": str(uuid.uuid4()), "side": "BUY",
                                                "currency": "EUR", "amount": 10, "seenRate": seen})
    assert r.status_code == 200 and r.json()["status"] == "CONFIRMED"
    assert fake_nbp.State.calls == calls      # the order did not call NBP


# ---- Week 08: transaction properties --------------------------------------------
def test_buy_is_atomic_when_the_credit_step_fails(tmp_path, monkeypatch):
    """Debit done, credit fails: the whole order is undone (no debit without credit)."""
    client, path = make(tmp_path, "")
    h = register(client)
    before = client.get("/wallet", headers=h).json()["balances"]

    def broken_deposit(self, *a):
        raise RuntimeError("injected failure after the debit")
    monkeypatch.setattr(WalletRepository, "deposit", broken_deposit)
    rid = str(uuid.uuid4())
    with pytest.raises(RuntimeError):
        client.post("/orders", headers=h, json={"requestId": rid, "side": "BUY", "currency": "EUR",
                                                "amount": 100, "seenRate": 4.265})
    monkeypatch.undo()
    assert client.get("/wallet", headers=h).json()["balances"] == before
    assert rows(path, "SELECT count(*) FROM orders WHERE request_id = ?", (rid,)) == [(0,)]
    # the outcome query tells the phone the order never happened, so a retry is safe
    assert client.get(f"/orders/{rid}", headers=h).json()["status"] == "NOT_FOUND"


def test_lost_reply_outcome_query_then_retry_runs_once(tmp_path):
    """The service commits, the reply is lost: the phone asks, then retries with the same id."""
    client, path = make(tmp_path, "")
    h = register(client)
    rid = str(uuid.uuid4())
    o = {"requestId": rid, "side": "BUY", "currency": "EUR", "amount": 100, "seenRate": 4.265}
    client.post("/orders", headers=h, json=o)            # reply "lost": not read
    assert client.get(f"/orders/{rid}", headers=h).json()["status"] == "CONFIRMED"
    again = client.post("/orders", headers=h, json=o)
    assert again.headers["Idempotent-Replayed"] == "true"
    assert client.get("/wallet", headers=h).json()["balances"] == {"PLN": 573.5, "EUR": 100.0}
    assert rows(path, "SELECT count(*) FROM orders") == [(1,)]
