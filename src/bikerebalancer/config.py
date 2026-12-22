"""All settings in one place. Each one can be overridden by an environment variable."""

import os
from pathlib import Path

ROOT = Path(os.getenv("APP_ROOT", Path(__file__).resolve().parents[2]))
SAMPLE_DIR = ROOT / "data" / "sample"
MODEL_PATH = Path(os.getenv("MODEL_PATH", ROOT / "models" / "model.joblib"))

# SQLite needs no server; docker-compose overrides this with PostgreSQL.
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{ROOT / 'data' / 'bikes.db'}")

# "live" calls the Oslo Bysykkel feeds, "sample" only reads data/sample/ (offline).
DATA_MODE = os.getenv("DATA_MODE", "live")

GBFS_BASE_URL = "https://gbfs.urbansharing.com/oslobysykkel.no"
TRIPS_BASE_URL = "https://data.urbansharing.com/oslobysykkel.no/trips/v1"
# The open-data API asks every client to identify itself.
CLIENT_IDENTIFIER = os.getenv("CLIENT_IDENTIFIER", "lotfirabah-oslobikerebalancer")
POLL_MINUTES = 10
# Also poll from inside the API while it is running (used in the cloud, no extra service).
POLL_IN_API = os.getenv("POLL_IN_API", "false").lower() == "true"

VAN_CAPACITY = 20
VAN_START_LOAD = 10  # half full, so the van can deliver as well as collect
MAX_ROUTE_KM = 15.0
RISK_THRESHOLD = 2  # "empty" = fewer than 2 bikes, "full" = fewer than 2 free docks
TARGET_LEVEL = 4  # after a visit we want at least this many bikes (or free docks)

EXPLAIN_ENABLED = os.getenv("EXPLAIN_ENABLED", "false").lower() == "true"
EXPLAIN_MODEL = os.getenv("EXPLAIN_MODEL", "claude-opus-5-6")
