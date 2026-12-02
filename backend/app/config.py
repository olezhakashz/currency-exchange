"""Settings read from environment variables (and from backend/.env if it exists).

The real .env file is never committed. backend/.env.example shows which
variables exist; copy it to backend/.env and fill in your own values.
"""
import os
from dataclasses import dataclass
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
OFFICIAL_NBP_URL = "https://api.nbp.pl/api"
DEFAULT_CURRENCIES = "USD,EUR,CHF,GBP,CZK,JPY,UAH,NOK"


def _load_env_file(path: Path) -> None:
    """Very small .env reader: KEY=VALUE lines, # comments. Real env vars win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


@dataclass(frozen=True)
class Settings:
    database_path: Path
    secret_key: str
    token_ttl_seconds: int
    start_balance_pln: str
    # Browser origins allowed to call the API (only needed for the Flutter web
    # build; the Android/iOS app does not use CORS). Empty = CORS off.
    cors_origins: tuple[str, ...] = ()
    # Lab 08: external data source (NBP Web API). Empty = no external source:
    # the service serves only the rates saved in the database (used by tests).
    nbp_base_url: str = ""
    nbp_timeout_seconds: float = 5.0
    # At most one call to NBP per this many seconds for the same data
    # (current table, or one currency's history range), successful or not.
    nbp_refresh_seconds: int = 600
    # Currencies taken from table A. Empty = all of them.
    rate_currencies: tuple[str, ...] = ()


class ConfigError(RuntimeError):
    pass


def get_settings() -> Settings:
    _load_env_file(BACKEND_DIR / ".env")

    secret = os.environ.get("SECRET_KEY", "")
    if len(secret) < 32 or secret.startswith("change-me"):
        raise ConfigError(
            "SECRET_KEY is missing or still the example value. "
            "Copy backend/.env.example to backend/.env and set a random key "
            "(python -c \"import secrets; print(secrets.token_hex(32))\")."
        )

    db_path = Path(os.environ.get("DATABASE_PATH", "data/exchange.db"))
    if not db_path.is_absolute():
        db_path = BACKEND_DIR / db_path

    return Settings(
        database_path=db_path,
        secret_key=secret,
        token_ttl_seconds=int(os.environ.get("TOKEN_TTL_SECONDS", "86400")),
        start_balance_pln=os.environ.get("START_BALANCE_PLN", "1000.00"),
        cors_origins=tuple(o.strip() for o in os.environ.get("CORS_ORIGINS", "").split(",") if o.strip()),
        nbp_base_url=os.environ.get("NBP_BASE_URL", OFFICIAL_NBP_URL).strip().rstrip("/"),
        nbp_timeout_seconds=float(os.environ.get("NBP_TIMEOUT_SECONDS", "5")),
        nbp_refresh_seconds=int(os.environ.get("NBP_REFRESH_SECONDS", "600")),
        rate_currencies=tuple(c.strip().upper() for c in
                              os.environ.get("RATE_CURRENCIES", DEFAULT_CURRENCIES).split(",") if c.strip()),
    )
