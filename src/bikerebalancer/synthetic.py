"""SYNTHETIC data: invented stations and trips, for tests and offline demos only.

The trips follow a commuting pattern (into the centre in the morning, out in the
afternoon) so that there is something for a model to learn. None of it is real.

Usage: python -m bikerebalancer.synthetic   (rewrites data/sample/)
"""

import json

import numpy as np
import pandas as pd

from bikerebalancer import config

CENTRE = (59.9139, 10.7522)


def stations(count: int = 40, seed: int = 1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    lat = CENTRE[0] + rng.normal(0, 0.012, count)
    lon = CENTRE[1] + rng.normal(0, 0.025, count)
    return pd.DataFrame(
        {
            "station_id": [str(1000 + i) for i in range(count)],
            "name": [f"Synthetic station {i + 1:02d}" for i in range(count)],
            "lat": lat.round(6),
            "lon": lon.round(6),
            "capacity": rng.integers(12, 31, count),
        }
    )


def trips(station_table: pd.DataFrame, days: int = 120, seed: int = 2) -> pd.DataFrame:
    """Columns: started_at, ended_at, start_station_id, end_station_id (UTC)."""
    rng = np.random.default_rng(seed)
    ids = station_table["station_id"].to_numpy()
    distance = np.hypot(
        station_table["lat"] - CENTRE[0], (station_table["lon"] - CENTRE[1]) / 2
    ).to_numpy()
    central = np.exp(-distance / 0.008)
    work = central / central.sum()
    home = (1 - central) / (1 - central).sum()
    mixed = np.full(len(ids), 1 / len(ids))

    first_day = pd.Timestamp("2026-03-02")
    frames = []
    for day in range(days):
        date = first_day + pd.Timedelta(days=day)
        weekday = date.weekday() < 5
        patterns = [
            (8.0, 1.0, 260 if weekday else 40, home, work),
            (16.5, 1.2, 260 if weekday else 40, work, home),
            (13.0, 3.5, 200, mixed, mixed),
        ]
        for peak, spread, volume, origin, destination in patterns:
            n = rng.poisson(volume)
            hour = np.clip(rng.normal(peak, spread, n), 5, 23)
            start = date + pd.to_timedelta(hour, unit="h")
            frames.append(
                pd.DataFrame(
                    {
                        "started_at": start,
                        "ended_at": start + pd.to_timedelta(rng.integers(4, 30, n), unit="m"),
                        "start_station_id": rng.choice(ids, n, p=origin),
                        "end_station_id": rng.choice(ids, n, p=destination),
                    }
                )
            )
    result = pd.concat(frames).sort_values("started_at").reset_index(drop=True)
    for column in ("started_at", "ended_at"):
        result[column] = result[column].dt.floor("s")
    return result


def feeds(station_table: pd.DataFrame, seed: int = 3) -> tuple[dict, dict]:
    """Two GBFS-shaped payloads with invented availability."""
    rng = np.random.default_rng(seed)
    information, status = [], []
    for row in station_table.itertuples():
        capacity = int(row.capacity)
        bikes = int(round(rng.beta(0.6, 0.6) * capacity))  # many nearly empty or full
        information.append(
            {
                "station_id": row.station_id,
                "name": row.name,
                "lat": float(row.lat),
                "lon": float(row.lon),
                "capacity": capacity,
            }
        )
        status.append(
            {
                "station_id": row.station_id,
                "is_installed": 1,
                "is_renting": 1,
                "num_bikes_available": bikes,
                "num_docks_available": capacity - bikes,
            }
        )
    header = {"synthetic": True, "last_updated": 1782192600, "ttl": 10}
    return (
        header | {"data": {"stations": information}},
        header | {"data": {"stations": status}},
    )


def main() -> None:
    config.SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
    table = stations()
    information, status = feeds(table)
    for name, payload in (("station_information", information), ("station_status", status)):
        path = config.SAMPLE_DIR / f"{name}.json"
        path.write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8")
    print(f"wrote synthetic feeds for {len(table)} stations to {config.SAMPLE_DIR}")


if __name__ == "__main__":
    main()
