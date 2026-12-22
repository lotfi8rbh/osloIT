"""Train the forecast, compare it with baselines, and predict.

The model is scikit-learn's HistGradientBoostingRegressor: many small decision trees,
each one correcting the errors of the previous ones. It accepts missing values.
"""

from dataclasses import dataclass

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from bikerebalancer import features as ft

MAX_TRAIN_ROWS = 1_000_000
MAX_TEST_ROWS = 500_000
MAX_TEST_DAYS = 60
# Live, the lag features are often unknown (history is published late, the app may just
# have woken up). Hiding them in part of the training rows teaches the model to cope.
HIDE_LAGS_SHARE = 0.2
LAG_COLUMNS = [i for i, name in enumerate(ft.FEATURES) if name.startswith(("recent", "lag"))]


@dataclass
class Forecaster:
    estimator: HistGradientBoostingRegressor
    profile: np.ndarray  # (weekday, hour, station)
    station_ids: list[str]
    metrics: dict

    def predict(self, slot: pd.Timestamp, lags: dict[str, dict[str, float]]) -> dict[str, float]:
        """Net flow for the 2 hours after `slot` (naive UTC), per known station.

        `lags` maps a feature name (recent_1h, lag_1w, ...) to {station_id: value}.
        """
        hour, weekday = ft.local_time(pd.DatetimeIndex([slot]))
        n = len(self.station_ids)
        columns = {
            name: np.array([lags.get(name, {}).get(s, np.nan) for s in self.station_ids])
            for name in ("recent_1h", "recent_2h", "lag_1d", "lag_1w", "lag_2w")
        }
        x = ft.assemble(
            np.repeat(hour, n),
            np.repeat(weekday, n),
            profile=self.profile[weekday[0], int(hour[0])],
            **columns,
        )
        return dict(zip(self.station_ids, self.estimator.predict(x).tolist(), strict=True))

    def save(self, path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, path, compress=3)

    @staticmethod
    def load(path) -> "Forecaster":
        return joblib.load(path)  # only ever load model files we built ourselves


@dataclass
class TestSet:
    """What the optimiser backtest needs: the predictions on unseen slots."""

    slots: pd.DatetimeIndex
    predictions: np.ndarray  # (slots, stations)


def _sample(valid: np.ndarray, limit: int, rng) -> tuple[np.ndarray, np.ndarray]:
    t, s = np.nonzero(valid)
    if len(t) > limit:
        keep = rng.choice(len(t), limit, replace=False)
        t, s = t[keep], s[keep]
    return t, s


def train(flow: pd.DataFrame, seed: int = 0, max_iter: int = 200) -> tuple[Forecaster, TestSet]:
    """Time-based split: train on the past, test on the most recent days."""
    rng = np.random.default_rng(seed)
    w = ft.windows(flow)
    hour, weekday = ft.local_time(flow.index)

    observed_days = flow.dropna().index.floor("D").unique()
    test_days = min(MAX_TEST_DAYS, max(1, len(observed_days) // 5))
    split = flow.index.searchsorted(observed_days[-test_days])

    # A training target covers 2 hours, so stop 2 hours early to not peek into the test.
    train_end = split - ft.HORIZON
    profile = ft.station_profile(w["target"][:train_end], hour[:train_end], weekday[:train_end])

    def matrix(t, s):
        return ft.assemble(
            hour[t],
            weekday[t],
            w["recent_1h"][t, s],
            w["recent_2h"][t, s],
            w["lag_1d"][t, s],
            w["lag_1w"][t, s],
            w["lag_2w"][t, s],
            profile[weekday[t], hour[t].astype(int), s],
        )

    valid = ~np.isnan(w["target"])
    train_mask = valid.copy()
    train_mask[train_end:] = False
    # Test only where the baseline exists, so all methods are scored on the same rows.
    test_mask = valid & ~np.isnan(w["lag_1w"])
    test_mask[:split] = False

    t, s = _sample(train_mask, MAX_TRAIN_ROWS, rng)
    estimator = HistGradientBoostingRegressor(
        max_iter=max_iter, learning_rate=0.05, min_samples_leaf=100, random_state=seed
    )
    x = matrix(t, s)
    hidden = np.nonzero(rng.random(len(t)) < HIDE_LAGS_SHARE)[0]
    x[np.ix_(hidden, LAG_COLUMNS)] = np.nan
    estimator.fit(x, w["target"][t, s])

    t, s = _sample(test_mask, MAX_TEST_ROWS, rng)
    truth = w["target"][t, s]
    x = matrix(t, s)
    cold = x.copy()
    cold[:, LAG_COLUMNS] = np.nan
    errors = {
        "model": estimator.predict(x) - truth,
        "model_cold_start": estimator.predict(cold) - truth,
        "last_week": w["lag_1w"][t, s] - truth,
        "zero": -truth,
    }
    metrics = {f"mae_{k}": float(np.mean(np.abs(e))) for k, e in errors.items()}
    metrics |= {f"rmse_{k}": float(np.sqrt(np.mean(e**2))) for k, e in errors.items()}
    metrics |= {
        "test_rows": int(len(t)),
        "test_from": str(flow.index[split].date()),
        "test_to": str(flow.index[-1].date()),
        "train_from": str(flow.index[0].date()),
    }

    # Predictions for every station at some unseen slots, for the optimiser backtest.
    usable = np.nonzero(valid[split:].all(axis=1))[0] + split
    chosen = np.sort(rng.choice(usable, min(50, len(usable)), replace=False))
    n = flow.shape[1]
    grid_t = np.repeat(chosen, n)
    grid_s = np.tile(np.arange(n), len(chosen))
    predictions = estimator.predict(matrix(grid_t, grid_s)).reshape(len(chosen), n)

    forecaster = Forecaster(estimator, profile, list(flow.columns), metrics)
    return forecaster, TestSet(flow.index[chosen], predictions)
