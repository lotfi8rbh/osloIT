"""REST API and the map page. Run: uvicorn bikerebalancer.api:app"""

import logging
import os
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from bikerebalancer import config, db, explain, poll_gbfs, service

STATIC = Path(__file__).parent / "static"
CACHE_SECONDS = 60
EXPLAIN_CACHE_SECONDS = 600


class Health(BaseModel):
    status: str
    model_loaded: bool


class Station(BaseModel):
    station_id: str
    name: str
    lat: float
    lon: float
    bikes: int
    docks: int
    predicted_net_flow: float
    predicted_bikes: float
    status: str
    van_change: int


class Stations(BaseModel):
    source: str
    snapshot_at: str
    stations: list[Station]


class Step(BaseModel):
    station_id: str
    name: str
    lat: float
    lon: float
    action: str
    bikes: int
    load_after: int


class Route(BaseModel):
    stops: list[Step]
    distance_km: float
    stations_fixed: int
    stations_per_km: float


class Point(BaseModel):
    lat: float
    lon: float


class Plan(BaseModel):
    source: str
    snapshot_at: str
    depot: Point
    start_load: int
    capacity: int
    at_risk: int
    optimised: Route
    greedy: Route


class Metrics(BaseModel):
    offline_evaluation: dict | None
    current_plan: dict


class Explanation(BaseModel):
    summary: str


class Cache:
    """Remember one value for a while, so a busy page does not re-run the solver."""

    def __init__(self, seconds: int):
        self.seconds, self.value, self.until = seconds, None, 0.0
        self.lock = threading.Lock()

    def get(self, make):
        with self.lock:
            if time.monotonic() >= self.until:
                self.value = make()
                self.until = time.monotonic() + self.seconds
            return self.value


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.engine = db.get_engine()
    app.state.forecaster = service.load_forecaster()
    app.state.plan_cache = Cache(CACHE_SECONDS)
    app.state.explain_cache = Cache(EXPLAIN_CACHE_SECONDS)
    scheduler = None
    if config.POLL_IN_API and config.DATA_MODE == "live":
        scheduler = BackgroundScheduler()
        scheduler.add_job(
            _poll_quietly,
            "interval",
            minutes=config.POLL_MINUTES,
            args=[app.state.engine],
        )
        scheduler.start()
    yield
    if scheduler:
        scheduler.shutdown(wait=False)


def _poll_quietly(engine) -> None:
    try:
        poll_gbfs.poll_once(engine)
    except Exception:
        logging.getLogger("poller").exception("poll failed, will try again")


app = FastAPI(title="Oslo Bike Rebalancer", version="0.1.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


def _plan(request: Request) -> dict:
    state = request.app.state
    return state.plan_cache.get(lambda: service.current_plan(state.engine, state.forecaster))


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/health", response_model=Health)
def health(request: Request):
    return {"status": "ok", "model_loaded": request.app.state.forecaster is not None}


@app.get("/stations", response_model=Stations)
def stations(request: Request):
    """All stations with their predicted risk in 2 hours."""
    return _plan(request)


@app.get("/plan", response_model=Plan)
def plan(request: Request):
    """The optimised van route, with the greedy route for comparison."""
    return _plan(request)


@app.get("/metrics", response_model=Metrics)
def metrics(request: Request):
    forecaster = request.app.state.forecaster
    current = _plan(request)
    keys = ("distance_km", "stations_fixed", "stations_per_km")
    return {
        "offline_evaluation": forecaster.metrics if forecaster else None,
        "current_plan": {
            "source": current["source"],
            "at_risk": current["at_risk"],
            **{name: {k: current[name][k] for k in keys} for name in ("optimised", "greedy")},
        },
    }


@app.get("/plan/explain", response_model=Explanation)
def plan_explain(request: Request):
    """Plain-language summary by an LLM. Disabled unless EXPLAIN_ENABLED=true."""
    if not (config.EXPLAIN_ENABLED and os.getenv("ANTHROPIC_API_KEY")):
        raise HTTPException(503, "Explanations are switched off on this server.")
    current = _plan(request)
    try:
        # One paid call per 10 minutes at most, however many visitors ask.
        return {"summary": request.app.state.explain_cache.get(lambda: explain.explain(current))}
    except explain.ExplainError as error:
        raise HTTPException(502, f"The summary service failed: {error}") from error
