"""Train, evaluate and save the model, then backtest the optimiser against greedy.

Usage: python -m bikerebalancer.train              (trips from the database)
       python -m bikerebalancer.train --synthetic  (invented trips, offline demo)
"""

import argparse
import json

import numpy as np
import pandas as pd
from sqlalchemy import select

from bikerebalancer import config, db, model, rebalance, risk, synthetic
from bikerebalancer import features as ft


def load_from_database() -> tuple[pd.DataFrame, pd.DataFrame]:
    engine = db.get_engine()
    t = db.fact_trip.c
    with engine.connect() as conn:
        trips = pd.read_sql(
            select(t.started_at, t.ended_at, t.start_station_id, t.end_station_id),
            conn,
            parse_dates=["started_at", "ended_at"],
        )
        stations = pd.read_sql(select(db.dim_station), conn)
    if trips.empty:
        raise SystemExit("No trips in the database. Run ingest_history first, or use --synthetic.")
    return trips, stations


def backtest(test: model.TestSet, stations: pd.DataFrame, seed: int = 0, seconds: int = 2) -> dict:
    """Compare both planners on many situations.

    Station positions and predictions come from the data; how many bikes each station
    holds at the start of a scenario is SIMULATED, because trip files do not say.
    """
    rng = np.random.default_rng(seed)
    # Stations without a capacity are absent from the live feed (removed): no van goes there.
    active = stations["capacity"].notna().to_numpy()
    stations = stations[active]
    depot = rebalance.central_depot(list(zip(stations["lat"], stations["lon"], strict=True)))
    totals = {name: {"stations": 0, "km": 0.0} for name in ("greedy", "optimised")}
    for predicted in test.predictions:
        candidates = []
        for row, flow in zip(stations.itertuples(), predicted[active], strict=True):
            capacity = int(row.capacity)
            bikes = int(round(rng.beta(0.6, 0.6) * capacity))
            change = risk.assess(bikes, capacity - bikes, float(flow)).van_change
            candidates.append(
                rebalance.Stop(row.station_id, str(row.name), row.lat, row.lon, change)
            )
        plans = {
            "greedy": rebalance.plan_greedy(depot, candidates),
            "optimised": rebalance.plan_optimised(depot, candidates, seconds=seconds),
        }
        for name, plan in plans.items():
            totals[name]["stations"] += len(plan.stops)
            totals[name]["km"] += plan.distance_km

    n = len(test.predictions)
    return {
        "scenarios": n,
        "inventory": "simulated",
        **{
            name: {
                "stations_per_plan": total["stations"] / n,
                "km_per_plan": total["km"] / n,
                "stations_per_km": total["stations"] / total["km"] if total["km"] else 0.0,
            }
            for name, total in totals.items()
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic", action="store_true")
    parser.add_argument("--seconds", type=int, default=2, help="solver time per scenario")
    args = parser.parse_args()

    if args.synthetic:
        stations = synthetic.stations()
        trips = synthetic.trips(stations)
    else:
        trips, stations = load_from_database()

    stations = stations.dropna(subset=["lat", "lon"]).sort_values("station_id")
    flow = ft.net_flow(trips, list(stations["station_id"]))
    forecaster, test = model.train(flow)
    forecaster.metrics["data"] = "synthetic" if args.synthetic else "Oslo Bysykkel (NLOD)"
    forecaster.metrics["optimiser"] = backtest(test, stations, seconds=args.seconds)
    forecaster.save(config.MODEL_PATH)

    report = json.dumps(forecaster.metrics, indent=2)
    config.MODEL_PATH.with_name("metrics.json").write_text(report + "\n", encoding="utf-8")
    print(report)


if __name__ == "__main__":
    main()
