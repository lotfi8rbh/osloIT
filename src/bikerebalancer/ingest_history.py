"""Download monthly trip files and load them into fact_trip.

Usage: python -m bikerebalancer.ingest_history --months 12
"""

import argparse
import hashlib
import io
from datetime import date

import pandas as pd
import requests

from bikerebalancer import config, db

COLUMNS = [
    "started_at",
    "ended_at",
    "duration",
    "start_station_id",
    "start_station_name",
    "start_station_latitude",
    "start_station_longitude",
    "end_station_id",
    "end_station_name",
    "end_station_latitude",
    "end_station_longitude",
]


def previous_months(today: date, how_many: int) -> list[tuple[int, int]]:
    """(year, month) pairs before the current month, newest first."""
    year, month = today.year, today.month
    months = []
    for _ in range(how_many):
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)
        months.append((year, month))
    return months


def download_month(year: int, month: int) -> str | None:
    """Return the CSV text for one month, or None if that month is not published."""
    response = requests.get(
        f"{config.TRIPS_BASE_URL}/{year}/{month:02d}.csv",
        headers={"Client-Identifier": config.CLIENT_IDENTIFIER},
        timeout=60,
    )
    if response.status_code == 404:
        return None
    response.raise_for_status()
    return response.text


def normalise(csv_text: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Turn a raw CSV into (trips, stations) tables matching our schema."""
    raw = pd.read_csv(
        io.StringIO(csv_text),
        usecols=COLUMNS,
        dtype={"start_station_id": str, "end_station_id": str},
    ).dropna(subset=["started_at", "ended_at", "start_station_id", "end_station_id"])

    for column in ("started_at", "ended_at"):
        parsed = pd.to_datetime(raw[column], utc=True, format="ISO8601")
        raw[column] = parsed.dt.tz_localize(None)

    # The files have no trip id, so we build one from the fields that identify a trip.
    keys = (
        raw["started_at"].astype(str)
        + "|"
        + raw["ended_at"].astype(str)
        + "|"
        + raw["start_station_id"]
        + "|"
        + raw["end_station_id"]
    )
    raw["trip_id"] = [hashlib.sha1(key.encode()).hexdigest()[:20] for key in keys]
    raw = raw.drop_duplicates(subset="trip_id")

    trips = raw[
        ["trip_id", "start_station_id", "end_station_id", "started_at", "ended_at", "duration"]
    ].rename(columns={"duration": "duration_s"})

    sides = []
    for side in ("start", "end"):
        sides.append(
            raw[
                [
                    f"{side}_station_id",
                    f"{side}_station_name",
                    f"{side}_station_latitude",
                    f"{side}_station_longitude",
                ]
            ].set_axis(["station_id", "name", "lat", "lon"], axis=1)
        )
    stations = pd.concat(sides).drop_duplicates(subset="station_id", keep="last")
    return trips, stations


def load(engine, trips: pd.DataFrame, stations: pd.DataFrame) -> int:
    """Write dimensions first (foreign keys), then the trips. Returns new trip count."""
    slots: dict[int, dict] = {}
    rows = []
    for trip in trips.to_dict("records"):
        started, ended = trip["started_at"].to_pydatetime(), trip["ended_at"].to_pydatetime()
        start_slot, end_slot = db.slot_row(started), db.slot_row(ended)
        slots[start_slot["date_time_id"]] = start_slot
        slots[end_slot["date_time_id"]] = end_slot
        rows.append(
            trip
            | {
                "started_at": started,
                "ended_at": ended,
                "start_date_time_id": start_slot["date_time_id"],
                "end_date_time_id": end_slot["date_time_id"],
            }
        )

    station_rows = [s | {"capacity": None} for s in stations.to_dict("records")]
    with engine.begin() as conn:
        db.upsert_stations(conn, station_rows)
        db.insert_ignore(conn, db.dim_date_time, slots.values())
        return db.insert_ignore(conn, db.fact_trip, rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--months", type=int, default=12)
    args = parser.parse_args()

    engine = db.get_engine()
    loaded = 0
    # Look back further than needed: some winter months may not be published.
    for year, month in previous_months(date.today(), args.months + 12):
        if loaded == args.months:
            break
        text = download_month(year, month)
        if text is None:
            print(f"{year}-{month:02d}: not published, skipped")
            continue
        new = load(engine, *normalise(text))
        loaded += 1
        print(f"{year}-{month:02d}: {new} new trips")
    if loaded == 0:
        raise SystemExit("No monthly file could be downloaded.")


if __name__ == "__main__":
    main()
