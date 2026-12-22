import random

import pytest

from bikerebalancer import rebalance as rb

DEPOT = (59.910, 10.750)


def stop(name, east, change):
    """A station `east` steps of about 560 m from the depot."""
    return rb.Stop(name, name, 59.910, 10.750 + east * 0.01, change)


def test_haversine_one_degree_of_latitude():
    assert rb.haversine_m((59, 10), (60, 10)) == pytest.approx(111_195, abs=100)


def test_five_stations_on_a_line_has_a_known_best_route():
    # All east of the depot: the best round trip goes out once and comes back once.
    stops = [
        stop(f"s{i}", i, change) for i, change in zip(range(1, 6), [2, -2, 2, -2, 2], strict=True)
    ]
    plan = rb.plan_optimised(DEPOT, stops, seconds=1)
    assert len(plan.stops) == 5
    assert plan.distance_km == pytest.approx(
        2 * rb.haversine_m(DEPOT, (59.91, 10.80)) / 1000, abs=0.01
    )


def test_optimiser_beats_greedy_when_nearest_first_backtracks():
    stops = [stop("near-east", 1, 2), stop("west", -1.1, 2), stop("far-east", 3.2, 2)]
    # Greedy goes east, then west, then all the way east again.
    greedy = rb.plan_greedy(DEPOT, stops)
    best = rb.plan_optimised(DEPOT, stops, seconds=1)
    assert len(best.stops) == len(greedy.stops) == 3
    assert best.distance_km < greedy.distance_km


def test_van_must_collect_before_it_can_deliver():
    stops = [stop("needs-bikes", 1, -5), stop("has-bikes", 2, 5)]
    plan = rb.plan_optimised(DEPOT, stops, start_load=0, seconds=1)
    assert [s.station_id for s in plan.stops] == ["has-bikes", "needs-bikes"]
    assert plan.loads == [5, 0]


@pytest.mark.parametrize("planner", [rb.plan_greedy, rb.plan_optimised])
def test_capacity_and_route_length_are_never_exceeded(planner):
    rng = random.Random(4)
    stops = [
        rb.Stop(str(i), str(i), 59.91 + rng.uniform(-0.03, 0.03), 10.75 + rng.uniform(-0.05, 0.05),
                rng.choice([-8, -5, -3, 3, 5, 8]))
        for i in range(30)
    ]  # fmt: skip
    plan = planner(DEPOT, stops, capacity=20, start_load=10)
    assert plan.stops
    assert all(0 <= load <= 20 for load in plan.loads)
    assert plan.distance_km <= 15
    assert len({s.station_id for s in plan.stops}) == len(plan.stops)


def test_station_out_of_range_is_skipped():
    plan = rb.plan_optimised(DEPOT, [stop("close", 1, 2), stop("far", 40, 2)], seconds=1)
    assert [s.station_id for s in plan.stops] == ["close"]


def test_nothing_to_do_gives_an_empty_plan():
    plan = rb.plan_optimised(DEPOT, [stop("fine", 1, 0)])
    assert plan.stops == [] and plan.distance_km == 0 and plan.per_km == 0
