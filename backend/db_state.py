"""Print what the database holds now: users, orders and balances (Lab 06/07/08 evidence).

    python db_state.py            (from backend/, uses DATABASE_PATH from .env)
"""
import sqlite3

from app.config import get_settings

QUERIES = [
    "SELECT id, email, role, disabled, token_version FROM users ORDER BY id",
    "SELECT request_id, user_id, side, currency, amount_minor, seen_rate_e4, rate_used_e4, pln_minor, status, reason, created_at "
    "FROM orders ORDER BY created_at",
    "SELECT u.email, b.currency, b.amount_minor FROM balances b JOIN users u ON u.id = b.user_id "
    "ORDER BY u.email, b.currency",
    "SELECT a.id, u.email AS admin, a.action, a.target, a.detail, a.created_at FROM admin_actions a "
    "JOIN users u ON u.id = a.admin_id ORDER BY a.id",
    "SELECT currency, effective_date, mid_e4, source, fetched_at FROM rates WHERE currency = 'EUR' "
    "ORDER BY effective_date",
    # Lab 08: every call to the external source and how it ended
    "SELECT id, target, outcome, rows_saved, duration_ms, detail, created_at FROM rate_fetches ORDER BY id",
]

if __name__ == "__main__":
    conn = sqlite3.connect(get_settings().database_path)
    for q in QUERIES:
        print(f"$ sqlite> {q}")
        cur = conn.execute(q)
        print(" | ".join(d[0] for d in cur.description))
        for row in cur:
            print(" | ".join(str(v) for v in row))
        print()
