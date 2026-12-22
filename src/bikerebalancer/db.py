"""Star schema: two fact tables surrounded by two dimension tables.

SQLAlchemy Core lets the same code run on SQLite (tests, cheap cloud) and PostgreSQL.
All timestamps are stored as UTC without timezone information.
"""

from collections.abc import Iterable
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
    func,
    select,
)
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.engine import Connection, Engine

from bikerebalancer import config

OSLO = ZoneInfo("Europe/Oslo")
CHUNK = 5000

metadata = MetaData()

dim_station = Table(
    "dim_station",
    metadata,
    Column("station_id", String, primary_key=True),
    Column("name", String),
    Column("lat", Float),
    Column("lon", Float),
    Column("capacity", Integer),
)

dim_date_time = Table(
    "dim_date_time",
    metadata,
    # The key is readable: 202612221745 is the 15-minute slot starting 17:45 UTC.
    Column("date_time_id", BigInteger, primary_key=True, autoincrement=False),
    Column("slot_start_utc", DateTime, nullable=False),
    Column("local_date", Date, nullable=False),
    Column("hour", Integer, nullable=False),
    Column("minute", Integer, nullable=False),
    Column("weekday", Integer, nullable=False),
    Column("is_weekend", Boolean, nullable=False),
)

fact_trip = Table(
    "fact_trip",
    metadata,
    Column("trip_id", String, primary_key=True),
    Column("start_station_id", ForeignKey("dim_station.station_id"), nullable=False),
    Column("end_station_id", ForeignKey("dim_station.station_id"), nullable=False),
    Column("started_at", DateTime, nullable=False),
    Column("ended_at", DateTime, nullable=False),
    Column("start_date_time_id", ForeignKey("dim_date_time.date_time_id"), nullable=False),
    Column("end_date_time_id", ForeignKey("dim_date_time.date_time_id"), nullable=False),
    Column("duration_s", Integer),
)

fact_station_status_snapshot = Table(
    "fact_station_status_snapshot",
    metadata,
    Column("station_id", ForeignKey("dim_station.station_id"), primary_key=True),
    Column("snapshot_at", DateTime, primary_key=True),
    Column("date_time_id", ForeignKey("dim_date_time.date_time_id"), nullable=False),
    Column("bikes_available", Integer, nullable=False),
    Column("docks_available", Integer, nullable=False),
    Column("is_renting", Boolean, nullable=False),
)


def get_engine(url: str | None = None) -> Engine:
    """Create the engine and make sure the tables exist."""
    engine = create_engine(url or config.DATABASE_URL)
    metadata.create_all(engine)
    return engine


def slot_row(moment: datetime) -> dict:
    """Build the dim_date_time row for the 15-minute slot containing `moment` (naive UTC)."""
    start = moment.replace(minute=moment.minute - moment.minute % 15, second=0, microsecond=0)
    local = start.replace(tzinfo=ZoneInfo("UTC")).astimezone(OSLO)
    return {
        "date_time_id": int(start.strftime("%Y%m%d%H%M")),
        "slot_start_utc": start,
        "local_date": local.date(),
        "hour": local.hour,
        "minute": local.minute,
        "weekday": local.weekday(),
        "is_weekend": local.weekday() >= 5,
    }


def _insert(conn: Connection, table: Table):
    """`on conflict` syntax lives in the database-specific insert constructs."""
    dialect = postgresql if conn.dialect.name == "postgresql" else sqlite
    return dialect.insert(table)


def insert_ignore(conn: Connection, table: Table, rows: Iterable[dict]) -> int:
    """Insert rows, silently skipping existing primary keys. Returns how many were new.

    This makes every load idempotent: running it twice gives the same database.
    """
    rows = list(rows)
    if not rows:
        return 0
    count = select(func.count()).select_from(table)
    before = conn.execute(count).scalar_one()
    statement = _insert(conn, table).on_conflict_do_nothing()
    for i in range(0, len(rows), CHUNK):
        conn.execute(statement, rows[i : i + CHUNK])
    return conn.execute(count).scalar_one() - before


def upsert_stations(conn: Connection, rows: list[dict]) -> None:
    """Insert stations, or update them without erasing known values with NULL."""
    if not rows:
        return
    statement = _insert(conn, dim_station)
    updates = {
        name: func.coalesce(statement.excluded[name], dim_station.c[name])
        for name in ("name", "lat", "lon", "capacity")
    }
    statement = statement.on_conflict_do_update(index_elements=["station_id"], set_=updates)
    conn.execute(statement, rows)
