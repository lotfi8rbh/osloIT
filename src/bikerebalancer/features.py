"""Features for the forecast.

Net flow = arrivals - departures at a station. The model predicts the net flow over the
next 2 hours, starting from any 15-minute slot. Training and the live API both build
their inputs with `assemble`, so the two cannot drift apart.
"""

from datetime import UTC

import numpy as np
import pandas as pd

from bikerebalancer.db import OSLO

SLOT = pd.Timedelta(minutes=15)
HORIZON = 8  # slots in 2 hours
DAY = 96
WEEK = 7 * DAY

FEATURES = [
    "hour",
    "weekday",
    "is_weekend",
    "recent_1h",
    "recent_2h",
    "lag_1d",
    "lag_1w",
    "lag_2w",
    "profile",
]


def net_flow(trips: pd.DataFrame, station_ids: list[str]) -> pd.DataFrame:
    """One row per 15-minute slot, one column per station, value = arrivals - departures.

    Days with no trip anywhere (system closed or file missing) become NaN, so they are
    not mistaken for quiet days.
    """
    arrivals = trips.groupby([trips["ended_at"].dt.floor(SLOT), "end_station_id"]).size()
    departures = trips.groupby([trips["started_at"].dt.floor(SLOT), "start_station_id"]).size()
    flow = arrivals.unstack(fill_value=0).sub(departures.unstack(fill_value=0), fill_value=0)

    first = trips["started_at"].min().floor("D")
    last = trips["started_at"].max().floor("D") + pd.Timedelta(days=1) - SLOT
    flow = flow.reindex(
        index=pd.date_range(first, last, freq=SLOT), columns=station_ids, fill_value=0
    ).fillna(0)

    days_with_trips = trips["started_at"].dt.floor("D").unique()
    flow.loc[~flow.index.floor("D").isin(days_with_trips)] = np.nan
    return flow.astype("float32")


def windows(flow: pd.DataFrame) -> dict[str, np.ndarray]:
    """Arrays of shape (slots, stations). Every feature only looks before slot t."""
    target = flow[::-1].rolling(HORIZON).sum()[::-1]  # slots t .. t+7
    return {
        "target": target.to_numpy(),
        "recent_1h": flow.rolling(4).sum().shift(1).to_numpy(),  # t-4 .. t-1
        "recent_2h": flow.rolling(HORIZON).sum().shift(1).to_numpy(),
        "lag_1d": target.shift(DAY).to_numpy(),  # same window yesterday
        "lag_1w": target.shift(WEEK).to_numpy(),  # same window last week (the baseline)
        "lag_2w": target.shift(2 * WEEK).to_numpy(),
    }


def local_time(slots: pd.DatetimeIndex) -> tuple[np.ndarray, np.ndarray]:
    """(hour as a decimal, weekday) in Oslo time: people commute by local clock."""
    local = slots.tz_localize(UTC).tz_convert(OSLO)
    hour = local.hour.to_numpy() + local.minute.to_numpy() / 60
    return hour, local.day_of_week.to_numpy()


def station_profile(target: np.ndarray, hour: np.ndarray, weekday: np.ndarray) -> np.ndarray:
    """Average target per (weekday, hour, station). Must be given training slots only."""
    profile = np.zeros((7, 24, target.shape[1]), dtype="float32")
    keys = weekday * 24 + hour.astype(int)
    means = pd.DataFrame(target).groupby(keys).mean()
    for key, row in zip(means.index, means.to_numpy(), strict=True):
        profile[key // 24, key % 24] = np.nan_to_num(row)
    return profile


def assemble(hour, weekday, recent_1h, recent_2h, lag_1d, lag_1w, lag_2w, profile) -> np.ndarray:
    """Stack the inputs in the order of FEATURES. NaN means "unknown" and is allowed."""
    return np.column_stack(
        [hour, weekday, weekday >= 5, recent_1h, recent_2h, lag_1d, lag_1w, lag_2w, profile]
    ).astype("float32")
