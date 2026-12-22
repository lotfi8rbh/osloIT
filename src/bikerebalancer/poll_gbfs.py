"""Fetch the live GBFS feeds and store one snapshot per station.

GBFS (General Bikeshare Feed Specification) is the standard JSON format bike-share
systems use to publish live data: one file describes the stations, another says how
many bikes and free docks each one has right now.

Usage: python -m bikerebalancer.poll_gbfs            (once)
       python -m bikerebalancer.poll_gbfs --every 10 (forever, every 10 minutes)
"""

import argparse
import json
import logging
from datetime import UTC, datetime

import requests

from bikerebalancer import config, db

log = logging.getLogger("poller")


def fetch_feed(name: str, session=requests) -> dict:
    response = session.get(
        f"{config.GBFS_BASE_URL}/{name}.json",
        headers={"Client-Identifier": config.CLIENT_IDENTIFIER},
        timeout=20,
    )
    response.raise_for_status()
    return response.json()


def read_sample_feeds() -> tuple[dict, dict]:
    """The committed offline extract (synthetic)."""
    return tuple(
        json.loads((config.SAMPLE_DIR / f"{name}.json").read_text(encoding="utf-8"))
        for name in ("station_information", "station_status")
    )


def parse_station_information(feed: dict) -> list[dict]:
    return [
        {
            "station_id": str(s["station_id"]),
            "name": s["name"],
            "lat": s["lat"],
            "lon": s["lon"],
            "capacity": s.get("capacity"),
        }
        for s in feed["data"]["stations"]
    ]


def parse_station_status(feed: dict) -> list[dict]:
    # One timestamp for the whole feed: polling the same payload twice adds nothing.
    snapshot_at = datetime.fromtimestamp(feed["last_updated"], tz=UTC).replace(tzinfo=None)
    return [
        {
            "station_id": str(s["station_id"]),
            "snapshot_at": snapshot_at,
            "bikes_available": s["num_bikes_available"],
            "docks_available": s["num_docks_available"],
            "is_renting": bool(s.get("is_renting", True) and s.get("is_installed", True)),
        }
        for s in feed["data"]["stations"]
    ]


def store(engine, information: dict, status: dict) -> int:
    """Save both feeds. Returns the number of new snapshot rows."""
    stations = parse_station_information(information)
    known = {s["station_id"] for s in stations}
    snapshots = [s for s in parse_station_status(status) if s["station_id"] in known]
    if not snapshots:
        return 0
    slot = db.slot_row(snapshots[0]["snapshot_at"])
    for row in snapshots:
        row["date_time_id"] = slot["date_time_id"]
    with engine.begin() as conn:
        db.upsert_stations(conn, stations)
        db.insert_ignore(conn, db.dim_date_time, [slot])
        return db.insert_ignore(conn, db.fact_station_status_snapshot, snapshots)


def poll_once(engine) -> int:
    information = fetch_feed("station_information")
    status = fetch_feed("station_status")
    return store(engine, information, status)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--every", type=int, help="repeat every N minutes")
    args = parser.parse_args()
    engine = db.get_engine()

    def job() -> None:
        try:
            if config.DATA_MODE == "sample":
                new = store(engine, *read_sample_feeds())
            else:
                new = poll_once(engine)
            log.info("stored %d new snapshot rows", new)
        except Exception:
            log.exception("poll failed, will try again")

    job()
    if args.every:
        from apscheduler.schedulers.blocking import BlockingScheduler

        scheduler = BlockingScheduler()
        scheduler.add_job(job, "interval", minutes=args.every)
        scheduler.start()


if __name__ == "__main__":
    main()
