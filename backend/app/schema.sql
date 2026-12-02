-- Database schema for the currency exchange web service (SQLite).
-- Money is stored as whole numbers to avoid rounding errors:
--   *_minor  = amount in 1/100 of the currency (grosz, cents)
--   *_e4     = exchange rate multiplied by 10 000 (NBP gives 4 decimals)

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    email         TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    created_at    TEXT    NOT NULL,
    -- Lab 07: authorisation. The role is never taken from the request body.
    role          TEXT    NOT NULL DEFAULT 'USER' CHECK (role IN ('USER', 'ADMIN')),
    disabled      INTEGER NOT NULL DEFAULT 0 CHECK (disabled IN (0, 1)),
    -- Part of every token. +1 on logout or disable, so older tokens stop working.
    token_version INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS balances (
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    currency     TEXT    NOT NULL CHECK (length(currency) = 3),
    amount_minor INTEGER NOT NULL CHECK (amount_minor >= 0),
    PRIMARY KEY (user_id, currency)
);

CREATE TABLE IF NOT EXISTS rates (
    currency       TEXT    NOT NULL CHECK (length(currency) = 3),
    effective_date TEXT    NOT NULL,          -- YYYY-MM-DD, NBP publication day
    mid_e4         INTEGER NOT NULL CHECK (mid_e4 > 0),
    fetched_at     TEXT    NOT NULL,
    -- Lab 08: where the row came from. NBP = official API, NBP_SUBSTITUTE =
    -- tools/fake_nbp.py (simulated), SAMPLE = data/nbp-table-a-sample.json
    -- (simulated), ADMIN = corrected with PUT /admin/rates. NBP data replaces
    -- SAMPLE and NBP_SUBSTITUTE rows of the same day, never ADMIN rows.
    source         TEXT    NOT NULL DEFAULT 'SAMPLE'
                   CHECK (source IN ('NBP', 'NBP_SUBSTITUTE', 'SAMPLE', 'ADMIN')),
    PRIMARY KEY (currency, effective_date)
);

-- Lab 08: every call the service made to the external source, and how it ended.
-- Also used to call NBP at most once per NBP_REFRESH_SECONDS for the same data.
CREATE TABLE IF NOT EXISTS rate_fetches (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    target      TEXT    NOT NULL,             -- 'table A' or 'EUR 2026-11-03..2026-12-02'
    url         TEXT    NOT NULL,
    outcome     TEXT    NOT NULL CHECK (outcome IN ('OK', 'NO_DATA', 'UNAVAILABLE', 'BAD_DATA')),
    detail      TEXT,                         -- error message, or the newest table date
    rows_saved  INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL,
    created_at  TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_rate_fetches_target ON rate_fetches(target, created_at);

CREATE TABLE IF NOT EXISTS orders (
    request_id    TEXT    PRIMARY KEY,         -- UUID made on the phone
    user_id       INTEGER NOT NULL REFERENCES users(id),
    side          TEXT    NOT NULL CHECK (side IN ('BUY', 'SELL')),
    currency      TEXT    NOT NULL CHECK (length(currency) = 3),
    amount_minor  INTEGER NOT NULL CHECK (amount_minor > 0),
    seen_rate_e4  INTEGER NOT NULL CHECK (seen_rate_e4 > 0),
    rate_used_e4  INTEGER,                     -- NULL when rejected
    pln_minor     INTEGER,                     -- PLN paid or received, NULL when rejected
    status        TEXT    NOT NULL CHECK (status IN ('CONFIRMED', 'REJECTED')),
    reason        TEXT,                        -- RATE_CHANGED / INSUFFICIENT_FUNDS
    response_json TEXT    NOT NULL,            -- answer sent the first time, replayed on repeat
    created_at    TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_orders_user ON orders(user_id);

-- Lab 07: who changed what through the admin endpoints.
CREATE TABLE IF NOT EXISTS admin_actions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id   INTEGER NOT NULL REFERENCES users(id),
    action     TEXT    NOT NULL,              -- DISABLE_USER / ENABLE_USER / SET_RATE
    target     TEXT    NOT NULL,              -- user id or currency code
    detail     TEXT,
    created_at TEXT    NOT NULL
);
