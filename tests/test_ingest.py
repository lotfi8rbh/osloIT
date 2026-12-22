from datetime import date, datetime
from pathlib import Path

from sqlalchemy import func, select

from bikerebalancer import db, ingest_history

FIXTURE = (Path(__file__).parent / "fixtures" / "trips_3.csv").read_text()


def test_normalise_gives_one_row_per_trip_with_unique_ids():
    trips, stations = ingest_history.normalise(FIXTURE)
    assert len(trips) == 3
    assert trips["trip_id"].is_unique
    assert sorted(stations["station_id"]) == ["1", "2", "3"]


def test_duplicated_source_lines_are_removed():
    last_line = FIXTURE.strip().splitlines()[-1]
    trips, _ = ingest_history.normalise(FIXTURE + last_line + "\n")
    assert len(trips) == 3


def test_loading_twice_does_not_duplicate(engine):
    trips, stations = ingest_history.normalise(FIXTURE)
    assert ingest_history.load(engine, trips, stations) == 3
    assert ingest_history.load(engine, trips, stations) == 0
    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(db.fact_trip)).scalar_one() == 3


def test_date_time_dimension_uses_oslo_local_time():
    row = db.slot_row(datetime(2026, 5, 4, 6, 7, 30))  # summer: Oslo is UTC+2
    assert row["date_time_id"] == 202605040600
    assert (row["hour"], row["weekday"], row["is_weekend"]) == (8, 0, False)


def test_previous_months_crosses_the_year():
    assert ingest_history.previous_months(date(2026, 2, 10), 3) == [
        (2026, 1),
        (2025, 12),
        (2025, 11),
    ]
