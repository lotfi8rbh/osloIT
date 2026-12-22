import pytest

from bikerebalancer.risk import assess


@pytest.mark.parametrize(
    "bikes,docks,flow,status,change",
    [
        (1, 19, 0.0, "empty_risk", -3),
        (2, 18, 0.0, "warning", 0),  # exactly at the threshold is not "empty"
        (10, 10, -9.5, "empty_risk", -4),
        (19, 1, 0.0, "full_risk", 3),
        (10, 10, 9.0, "full_risk", 3),
        (10, 10, 0.0, "ok", 0),
        (3, 17, -50.0, "empty_risk", -4),  # prediction cannot go below zero bikes
    ],
)
def test_assess(bikes, docks, flow, status, change):
    result = assess(bikes, docks, flow)
    assert (result.status, result.van_change) == (status, change)


def test_cannot_drop_into_a_station_with_no_free_dock_now():
    result = assess(5, 0, -5.0)
    assert result.van_change == 0


def test_tiny_station_is_not_both_empty_and_full():
    assert assess(1, 1, 0.0).status == "empty_risk"
