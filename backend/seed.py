"""Create the database and fill it with test data.

    python seed.py                 create tables, load sample rates, create the demo user
    python seed.py --reset         delete the database file first (clean start)
    python seed.py --set-rate EUR 4.2710
                                   simulate a new NBP rate for one currency
                                   (used in the demo to show RATE_CHANGED)
    python seed.py --no-sample     do not load the sample rates (Lab 08: the service
                                   then gets the first table from NBP_BASE_URL)
    python seed.py --make-admin someone@example.com
                                   give an existing user the ADMIN role (Lab 07)

Lab 07: if ADMIN_PASSWORD is set in backend/.env, the user admin@example.com
is created with the ADMIN role. There is no API to become an admin.

The sample rates in data/nbp-table-a-sample.json are simulated values in the
same JSON shape as the real NBP table A response.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from app import db
from app.auth import AuthService
from app.config import ConfigError, get_settings
from app.errors import ApiError
from app.money import rate_to_e4

SAMPLE = Path(__file__).with_name("data") / "nbp-table-a-sample.json"
DEMO_EMAIL = "demo@example.com"
ADMIN_EMAIL = "admin@example.com"


def load_rates(conn, table: dict) -> int:
    fetched = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn.execute("BEGIN")
    for r in table["rates"]:
        conn.execute(
            # Lab 08: never overwrites a row that came from NBP or an admin.
            "INSERT OR IGNORE INTO rates (currency, effective_date, mid_e4, fetched_at, source) "
            "VALUES (?, ?, ?, ?, 'SAMPLE')",
            (r["code"], table["effectiveDate"], rate_to_e4(Decimal(str(r["mid"]))), fetched),
        )
    conn.execute("COMMIT")
    return len(table["rates"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--reset", action="store_true", help="delete the database file first")
    parser.add_argument("--set-rate", nargs=2, metavar=("CODE", "MID"), help="change the latest rate of one currency")
    parser.add_argument("--no-sample", action="store_true", help="do not load the simulated sample rates")
    parser.add_argument("--make-admin", metavar="EMAIL", help="give an existing user the ADMIN role")
    args = parser.parse_args()

    try:
        settings = get_settings()
    except ConfigError as e:
        print(f"Config error: {e}", file=sys.stderr)
        return 1

    if args.reset and settings.database_path.exists():
        settings.database_path.unlink()
        print(f"Deleted {settings.database_path}")

    conn = db.connect(settings.database_path)
    db.init_schema(conn)

    if args.set_rate:
        code, mid = args.set_rate[0].upper(), Decimal(args.set_rate[1])
        cur = conn.execute(
            "UPDATE rates SET mid_e4 = ?, fetched_at = ?, source = 'ADMIN' WHERE currency = ? AND effective_date = "
            "(SELECT MAX(effective_date) FROM rates WHERE currency = ?)",
            (rate_to_e4(mid), datetime.now(timezone.utc).isoformat(timespec="seconds"), code, code),
        )
        print(f"{code} latest rate set to {mid}" if cur.rowcount else f"No rate for {code}; run seed first")
        return 0 if cur.rowcount else 1

    if args.make_admin:
        cur = conn.execute("UPDATE users SET role = 'ADMIN' WHERE email = ?", (args.make_admin.strip().lower(),))
        print(f"{args.make_admin} is now ADMIN" if cur.rowcount else f"No user {args.make_admin}")
        return 0 if cur.rowcount else 1

    if not args.no_sample:
        # Lab 08: kept so the service has something to show before NBP is first
        # reached. Rows are marked source = SAMPLE and replaced by NBP data.
        table = json.loads(SAMPLE.read_text(encoding="utf-8"))[0]
        n = load_rates(conn, table)
        print(f"Loaded {n} rates for {table['effectiveDate']} from {SAMPLE.name} (simulated data, source SAMPLE)")

    auth = AuthService(conn, settings.secret_key, settings.token_ttl_seconds, settings.start_balance_pln)
    for email, var, role in ((DEMO_EMAIL, "DEMO_PASSWORD", "USER"), (ADMIN_EMAIL, "ADMIN_PASSWORD", "ADMIN")):
        password = os.environ.get(var, "")
        if len(password) < 8 or password.startswith("change-me"):
            print(f"{var} not set in backend/.env, so {email} was not created.")
            continue
        try:
            uid = auth.register(email, password, role=role)
            print(f"Created {role} {email} (id {uid}) with {settings.start_balance_pln} PLN")
        except ApiError as e:
            if e.code != "EMAIL_TAKEN":
                raise
            print(f"User {email} already exists")

    print(f"Database ready: {settings.database_path}")
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
