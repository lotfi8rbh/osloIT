import numpy as np
import pandas as pd
import pytest

from bikerebalancer import features as ft
from bikerebalancer import model, synthetic


def one_trip(start, end):
    return pd.DataFrame(
        {
            "started_at": [pd.Timestamp(start)],
            "ended_at": [pd.Timestamp(end)],
            "start_station_id": ["a"],
            "end_station_id": ["b"],
        }
    )


def test_net_flow_counts_departures_and_arrivals():
    flow = ft.net_flow(one_trip("2026-05-04 08:01", "2026-05-04 08:20"), ["a", "b"])
    assert len(flow) == 96
    assert flow.loc["2026-05-04 08:00", "a"] == -1
    assert flow.loc["2026-05-04 08:15", "b"] == 1
    assert flow.to_numpy().sum() == 0


def test_days_without_any_trip_are_unknown_not_zero():
    trips = pd.concat(
        [
            one_trip("2026-05-04 08:00", "2026-05-04 08:10"),
            one_trip("2026-05-06 08:00", "2026-05-06 08:10"),
        ]
    )
    flow = ft.net_flow(trips, ["a", "b"])
    assert flow.loc["2026-05-05"].isna().all().all()


def test_features_never_look_into_the_future():
    index = pd.date_range("2026-05-04", periods=40, freq=ft.SLOT)
    flow = pd.DataFrame({"a": np.arange(40, dtype=float)}, index=index)
    w = ft.windows(flow)
    t = 20
    assert w["target"][t, 0] == sum(range(20, 28))
    assert w["recent_1h"][t, 0] == sum(range(16, 20))
    assert w["recent_2h"][t, 0] == sum(range(12, 20))


@pytest.fixture(scope="module")
def trained():
    table = synthetic.stations(20)
    flow = ft.net_flow(synthetic.trips(table, days=60), list(table["station_id"]))
    return model.train(flow, max_iter=60)


def test_model_beats_same_time_last_week(trained):
    metrics = trained[0].metrics
    assert metrics["mae_model"] < metrics["mae_last_week"]


def test_test_period_comes_after_training(trained):
    metrics = trained[0].metrics
    assert metrics["train_from"] < metrics["test_from"] < metrics["test_to"]


def test_saved_model_predicts_the_same_and_accepts_missing_lags(trained, tmp_path):
    forecaster = trained[0]
    forecaster.save(tmp_path / "m.joblib")
    loaded = model.Forecaster.load(tmp_path / "m.joblib")
    slot = pd.Timestamp("2026-05-04 06:00")
    assert loaded.predict(slot, {}) == forecaster.predict(slot, {})
    assert len(loaded.predict(slot, {})) == 20
