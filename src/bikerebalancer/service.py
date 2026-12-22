"""Glue between storage, model and optimiser. The API only talks to this module."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pandas as pd
from sqlalchemy import func, select

from bikerebalancer import config, db, model, poll_gbfs, rebalance, risk

log = logging.getLogger("service")


@dataclass
class State:
    source: str  # "live", "stale" or "synthetic sample"
    snapshot_at: datetime
    stations: list[dict]


def utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def load_forecaster() -> model.Forecaster | None:
    if not config.MODEL_PATH.exists():
        log.warning("no model at %s, forecasting zero net flow", config.MODEL_PATH)
        return None
    return model.Forecaster.load(config.MODEL_PATH)


def _latest_snapshot(conn) -> list[dict]:
    fact, dim = db.fact_station_status_snapshot, db.dim_station
    latest = conn.execute(select(func.max(fact.c.snapshot_at))).scalar_one()
    if latest is None:
        return []
    query = (
        select(fact, dim.c.name, dim.c.lat, dim.c.lon)
        .join(dim, dim.c.station_id == fact.c.station_id)
        .where(fact.c.snapshot_at == latest)
    )
    return [dict(row) for row in conn.execute(query).mappings()]


def _sample_state() -> State:
    information, status = poll_gbfs.read_sample_feeds()
    stations = {s["station_id"]: s for s in poll_gbfs.parse_station_information(information)}
    rows = [s | stations[s["station_id"]] for s in poll_gbfs.parse_station_status(status)]
    return State("synthetic sample", rows[0]["snapshot_at"], rows)


def current_state(engine) -> State:
    """Latest availability, polling on demand.

    With scale-to-zero no scheduler runs while the app sleeps, so the API itself
    refreshes the data when the last snapshot is older than the polling interval.
    """
    if config.DATA_MODE == "sample":
        return _sample_state()

    max_age = timedelta(minutes=config.POLL_MINUTES)
    with engine.connect() as conn:
        rows = _latest_snapshot(conn)
    if not rows or utc_now() - rows[0]["snapshot_at"] > max_age:
        try:
            poll_gbfs.poll_once(engine)
            with engine.connect() as conn:
                rows = _latest_snapshot(conn)
        except Exception:
            log.exception("could not reach the GBFS feeds")
    if not rows:
        return _sample_state()
    fresh = utc_now() - rows[0]["snapshot_at"] <= max_age
    return State("live" if fresh else "stale", rows[0]["snapshot_at"], rows)


def _bikes_near(conn, moment: datetime) -> dict[str, int]:
    """Bikes per station at the snapshot closest to `moment` (within 15 minutes)."""
    fact = db.fact_station_status_snapshot.c
    margin = timedelta(minutes=15)
    times = conn.execute(
        select(fact.snapshot_at)
        .where(fact.snapshot_at.between(moment - margin, moment + margin))
        .distinct()
    ).scalars()
    closest = min(times, key=lambda t: abs(t - moment), default=None)
    if closest is None:
        return {}
    query = select(fact.station_id, fact.bikes_available).where(fact.snapshot_at == closest)
    return dict(conn.execute(query).all())


def observed_flow(conn, start: datetime, end: datetime) -> dict[str, float]:
    """Net flow per station between two past moments; {} when we do not know.

    Trip history is preferred. It is published with a delay, so for recent hours we
    fall back to the change in bikes between two snapshots (which also includes bikes
    moved by the operator's own vans).
    """
    trip = db.fact_trip.c
    history_end = conn.execute(select(func.max(trip.ended_at))).scalar_one()
    if history_end is not None and history_end >= end:
        flow: dict[str, float] = {}
        for station, when, sign in (
            (trip.end_station_id, trip.ended_at, 1),
            (trip.start_station_id, trip.started_at, -1),
        ):
            query = select(station, func.count()).where(when >= start, when < end).group_by(station)
            for station_id, count in conn.execute(query):
                flow[station_id] = flow.get(station_id, 0) + sign * count
        stations = conn.execute(select(db.dim_station.c.station_id)).scalars()
        return {s: flow.get(s, 0) for s in stations}

    before, after = _bikes_near(conn, start), _bikes_near(conn, end)
    return {s: after[s] - before[s] for s in before.keys() & after.keys()}


def current_lags(conn, now: datetime) -> dict[str, dict[str, float]]:
    slot = db.slot_row(now)["slot_start_utc"]
    hour, two_hours = timedelta(hours=1), timedelta(hours=2)
    windows = {
        "recent_1h": (slot - hour, slot),
        "recent_2h": (slot - two_hours, slot),
        "lag_1d": (slot - timedelta(days=1), slot - timedelta(days=1) + two_hours),
        "lag_1w": (slot - timedelta(weeks=1), slot - timedelta(weeks=1) + two_hours),
        "lag_2w": (slot - timedelta(weeks=2), slot - timedelta(weeks=2) + two_hours),
    }
    return {name: observed_flow(conn, *window) for name, window in windows.items()}


def station_risks(engine, forecaster) -> tuple[State, list[dict]]:
    state = current_state(engine)
    flows: dict[str, float] = {}
    if forecaster is not None:
        with engine.connect() as conn:
            lags = current_lags(conn, state.snapshot_at)
        slot = pd.Timestamp(db.slot_row(state.snapshot_at)["slot_start_utc"])
        flows = forecaster.predict(slot, lags)

    result = []
    for s in state.stations:
        flow = flows.get(s["station_id"], 0.0)
        a = risk.assess(s["bikes_available"], s["docks_available"], flow)
        if not s["is_renting"]:
            a.status, a.van_change = "ok", 0
        result.append(
            {
                "station_id": s["station_id"],
                "name": s["name"],
                "lat": s["lat"],
                "lon": s["lon"],
                "bikes": s["bikes_available"],
                "docks": s["docks_available"],
                "predicted_net_flow": round(flow, 1),
                "predicted_bikes": round(a.predicted_bikes, 1),
                "status": a.status,
                "van_change": a.van_change,
            }
        )
    return state, result


def plan_to_dict(plan: rebalance.Plan) -> dict:
    return {
        "stops": [
            {
                "station_id": stop.station_id,
                "name": stop.name,
                "lat": stop.lat,
                "lon": stop.lon,
                "action": "pick up" if stop.change > 0 else "drop off",
                "bikes": abs(stop.change),
                "load_after": load,
            }
            for stop, load in zip(plan.stops, plan.loads, strict=True)
        ],
        "distance_km": round(plan.distance_km, 2),
        "stations_fixed": len(plan.stops),
        "stations_per_km": round(plan.per_km, 2),
    }


def current_plan(engine, forecaster) -> dict:
    state, stations = station_risks(engine, forecaster)
    candidates = [
        rebalance.Stop(s["station_id"], s["name"], s["lat"], s["lon"], s["van_change"])
        for s in stations
        if s["van_change"]
    ]
    depot = rebalance.central_depot([(s["lat"], s["lon"]) for s in stations])
    return {
        "source": state.source,
        "snapshot_at": state.snapshot_at.isoformat() + "Z",
        "depot": {"lat": depot[0], "lon": depot[1]},
        "start_load": config.VAN_START_LOAD,
        "capacity": config.VAN_CAPACITY,
        "at_risk": len(candidates),
        "optimised": plan_to_dict(rebalance.plan_optimised(depot, candidates)),
        "greedy": plan_to_dict(rebalance.plan_greedy(depot, candidates)),
        "stations": stations,
    }
