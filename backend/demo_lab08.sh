#!/usr/bin/env bash
# Lab 08 demo: the external-data boundary (NBP current and historical rates),
# what the service answers when NBP fails, and the M2 checks: authenticated
# read, database-backed write, outcome query after a lost reply.
#
# Uses the documented test substitute tools/fake_nbp.py, because its failure
# modes can be switched on purpose. Setup (three terminals, from backend/):
#   1  python tools/fake_nbp.py --port 8090 --mode down
#   2  .env: NBP_BASE_URL=http://127.0.0.1:8090/api  NBP_REFRESH_SECONDS=5
#      python seed.py --reset --no-sample
#      uvicorn app.main:create_app --factory --port 8000 2>&1 | tee ../docs/lab08-server-log.txt
#   3  bash demo_lab08.sh | tee ../docs/lab08-demo-output.txt
# Needs curl and python. Uses DEMO_PASSWORD from .env. Tokens are not printed.
set -euo pipefail
cd "$(dirname "$0")"

FAKE=${FAKE_NBP:-http://127.0.0.1:8090}
BASE=${BASE_URL:-http://127.0.0.1:8000}
PY=${PYTHON:-python}
command -v "$PY" >/dev/null 2>&1 || PY=python3
env_value() { grep -E "^$1=" .env | cut -d= -f2- || true; }
DEMO_PASS=$(env_value DEMO_PASSWORD); ADMIN_PASS=$(env_value ADMIN_PASSWORD)
DB=$(env_value DATABASE_PATH); DB=${DB:-data/exchange.db}

call() {  # call METHOD PATH [JSON] [TOKEN]
  local method=$1 path=$2 data=${3:-} token=${4:-}
  echo "\$ $method $path ${data:+$data}${token:+  [token of $WHO]}"
  local args=(-s -X "$method" "$BASE$path" -H "Content-Type: application/json" -H "X-Client: demo_lab08.sh" -w $'\n%{http_code}')
  [[ -n $data ]] && args+=(-d "$data")
  [[ -n $token ]] && args+=(-H "Authorization: Bearer $token")
  local out; out=$(curl "${args[@]}")
  echo "HTTP ${out##*$'\n'}"
  # Tokens are not printed; only their length.
  echo "${out%$'\n'*}" | "$PY" -c 'import sys,json; b=json.load(sys.stdin)
if isinstance(b, dict) and "token" in b: b["token"] = "<%d characters, not printed>" % len(b["token"])
print(json.dumps(b, indent=4))'
  echo
}
as() { WHO=$1; }   # label for the output only

sql() {
  echo "\$ sqlite> $1"
  "$PY" - "$DB" "$1" <<'PYEOF'
import sqlite3, sys
conn = sqlite3.connect(sys.argv[1])
cur = conn.execute(sys.argv[2])
print(" | ".join(d[0] for d in cur.description))
for row in cur:
    print(" | ".join(str(v) for v in row))
PYEOF
  echo
}

token_of() {  # token_of EMAIL PASSWORD
  curl -s -X POST "$BASE/auth/login" -H "Content-Type: application/json" -H "X-Client: demo_lab08.sh" \
    -d "{\"email\":\"$1\",\"password\":\"$2\"}" | "$PY" -c 'import sys,json; print(json.load(sys.stdin)["token"])'
}

REFRESH=$(env_value NBP_REFRESH_SECONDS); REFRESH=${REFRESH:-600}
if (( REFRESH > 30 )); then echo "Set NBP_REFRESH_SECONDS=5 in .env for this demo (now $REFRESH)." >&2; exit 1; fi
WHO=anonymous

nbp_mode() {  # switch the substitute, then wait so the service may ask NBP again
  echo "\$ curl $FAKE/_mode/$1      # test substitute now answers: $1"
  curl -s "$FAKE/_mode/$1" >/dev/null
  sleep $((REFRESH + 1))
  echo
}
title() { echo; echo "=== $1 ==="; }
short_rates() {  # GET /rates, printed without the long rates list
  echo "\$ GET /rates"
  local out; out=$(curl -s -H "X-Client: demo_lab08.sh" -w $'\n%{http_code} %{time_total}' "$BASE/rates")
  local tail=${out##*$'\n'}; echo "HTTP ${tail% *}  (answered in ${tail#* } s)"
  echo "${out%$'\n'*}" | "$PY" -c 'import sys,json; b=json.load(sys.stdin)
if "rates" in b: b["rates"] = ["%s %s (%s)" % (r["code"], r["mid"], r["source"]) for r in b["rates"]]
print(json.dumps(b, indent=4))'
  echo
}

echo "Lab 08 demo: external data (NBP) and M2 checks (bash demo_lab08.sh)"
echo "Run on $(date -u '+%Y-%m-%d %H:%M UTC'). External source: test substitute at $FAKE (SIMULATED rates)."

title "0. Startup check: service, database, Git revision, external source"
call GET /health

echo "##########  EXTERNAL DATA: NBP CURRENT AND HISTORICAL RATES  ##########"
title "N1. NBP unreachable and nothing saved yet: 503 NBP_UNAVAILABLE (not invented rates)"
short_rates
title "N2. NBP back (today's table not out yet): the service fetches table A, checks it, saves it"
curl -s "$FAKE/_lag/1" >/dev/null; echo "\$ curl $FAKE/_lag/1      # newest table = previous working day"
nbp_mode ok
short_rates
title "N3. History of EUR, 30 days (NBP /exchangerates/rates/A/EUR/{from}/{to}/)"
call GET "/rates/EUR/history?days=30"
title "N4. Asked again within NBP_REFRESH_SECONDS: served from the database, NBP not called"
curl -s "$FAKE/_status"; echo "   <- substitute call count before"
curl -s -o /dev/null "$BASE/rates/EUR/history?days=30"; curl -s -o /dev/null "$BASE/rates"
curl -s "$FAKE/_status"; echo "   <- after two more reads (unchanged)"

title "F1. NBP publishes today's table, but is down (HTTP 503) when we ask: saved rates, UNAVAILABLE, stale"
curl -s "$FAKE/_lag/0" >/dev/null; echo "\$ curl $FAKE/_lag/0      # today's table is out"
nbp_mode down
short_rates
title "F2. History while NBP down: what is saved (GBP: only the table fetched in N2)"
call GET "/rates/GBP/history?days=30"
title "F3. NBP sends HTML instead of JSON: BAD_DATA, nothing saved"
nbp_mode bad
short_rates
call GET "/rates/USD/history?days=7"
title "F4. NBP too slow (8 s): cut off after NBP_TIMEOUT_SECONDS, the phone still gets an answer"
nbp_mode slow
short_rates
title "F5. Input checked before NBP is asked"
call GET "/rates/EUR/history?days=94"
call GET "/rates/XYZ/history"

echo "##########  M2: AUTHENTICATED READ AND DATABASE-BACKED WRITE (NBP still failing)  ##########"
title "M1. Wallet without a token: refused by the service"
call GET /wallet
title "M2. Log in and read the own wallet (authenticated read)"
TOKEN=$(token_of demo@example.com "$DEMO_PASS"); WHO=demo@example.com
call GET /wallet "" "$TOKEN"
SEEN=$(curl -s "$BASE/rates" | "$PY" -c 'import sys,json; print(next(r["mid"] for r in json.load(sys.stdin)["rates"] if r["code"]=="EUR"))')
RID=$("$PY" -c 'import uuid; print(uuid.uuid4())')
ORDER="{\"requestId\":\"$RID\",\"side\":\"BUY\",\"currency\":\"EUR\",\"amount\":100.00,\"seenRate\":$SEEN}"
title "M3. Buy 100 EUR at the saved rate (write: debit PLN, credit EUR, order row in ONE transaction)"
call POST /orders "$ORDER" "$TOKEN"
title "M4. Reply lost? The phone asks for the outcome with the same requestId"
call GET "/orders/$RID" "" "$TOKEN"
title "M5. Blind repeat with the same requestId: the saved answer, not a second purchase"
echo "\$ POST /orders (same body again)"
curl -s -D - -o /dev/null -X POST "$BASE/orders" -H "Content-Type: application/json" -H "X-Client: demo_lab08.sh" \
  -H "Authorization: Bearer $TOKEN" -d "$ORDER" | grep -iE "^HTTP|idempotent-replayed"
call GET /wallet "" "$TOKEN"

title "R. NBP recovers: next read after the refresh period gets today's table"
nbp_mode ok
short_rates

echo "##########  DATABASE  ##########"
sql "SELECT id, target, outcome, rows_saved, duration_ms, detail FROM rate_fetches ORDER BY id"
sql "SELECT currency, count(*) AS days, min(effective_date), max(effective_date), group_concat(DISTINCT source) FROM rates GROUP BY currency"
sql "SELECT request_id, side, currency, amount_minor, rate_used_e4, pln_minor, status FROM orders"
sql "SELECT u.email, b.currency, b.amount_minor FROM balances b JOIN users u ON u.id = b.user_id WHERE u.email = 'demo@example.com'"

echo "##########  THE REAL NBP FROM THIS COMPUTER  ##########"
echo "\$ $PY -c 'NbpClient(\"https://api.nbp.pl/api\").current_table()'"
"$PY" - <<'PYEOF'
from app.nbp import NbpClient, NbpError
c = NbpClient("https://api.nbp.pl/api", timeout=10)
try:
    t = c.current_table()
    print(f"OK: table of {t.effective_date}, {len(t.rates)} currencies, EUR {t.rates.get('EUR')} ({c.last_duration_ms} ms)")
except NbpError as e:
    print(f"{e.outcome}: {e.message} ({c.last_duration_ms} ms)")
PYEOF
