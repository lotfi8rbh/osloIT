"""Plan one van's route: OR-Tools optimiser and a greedy plan to compare with.

OR-Tools routing: we describe places ("nodes"), a vehicle and rules; the solver searches
for the cheapest route that obeys them. A "dimension" is a quantity that accumulates
along the route (here: metres driven, bikes on board) and can be capped.

Disjunction: normally every node must be visited. A disjunction makes a node optional,
at a penalty for skipping it. With a penalty far larger than any route length, the
solver first serves as many stations as it can, then shortens the distance.
"""

from dataclasses import dataclass
from math import asin, cos, radians, sin, sqrt

from ortools.constraint_solver import pywrapcp, routing_enums_pb2

from bikerebalancer import config

SKIP_PENALTY = 1_000_000  # "metres" of cost for leaving an at-risk station unserved


@dataclass(frozen=True)
class Stop:
    station_id: str
    name: str
    lat: float
    lon: float
    change: int  # > 0 pick up, < 0 drop off


@dataclass
class Plan:
    stops: list[Stop]
    loads: list[int]  # bikes on board after each stop
    distance_km: float

    @property
    def per_km(self) -> float:
        return len(self.stops) / self.distance_km if self.distance_km else 0.0


def haversine_m(a: tuple[float, float], b: tuple[float, float]) -> int:
    """Straight-line distance in metres between two (lat, lon) points."""
    lat1, lon1, lat2, lon2 = map(radians, (*a, *b))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return round(2 * 6_371_000 * asin(sqrt(h)))


def build_plan(depot, stops: list[Stop], start_load: int) -> Plan:
    """Compute loads and the round-trip distance of an ordered list of stops."""
    if not stops:
        return Plan([], [], 0.0)
    loads, load = [], start_load
    for stop in stops:
        load += stop.change
        loads.append(load)
    path = [depot, *[(s.lat, s.lon) for s in stops], depot]
    metres = sum(haversine_m(a, b) for a, b in zip(path, path[1:], strict=False))
    return Plan(list(stops), loads, metres / 1000)


def plan_greedy(
    depot,
    candidates: list[Stop],
    capacity: int = config.VAN_CAPACITY,
    start_load: int = config.VAN_START_LOAD,
    max_km: float = config.MAX_ROUTE_KM,
) -> Plan:
    """Always drive to the nearest station that the van can still serve."""
    here, load, driven = depot, start_load, 0
    remaining = [s for s in candidates if s.change]
    route = []
    while remaining:
        feasible = [
            s
            for s in remaining
            if 0 <= load + s.change <= capacity
            and driven + haversine_m(here, (s.lat, s.lon)) + haversine_m((s.lat, s.lon), depot)
            <= max_km * 1000
        ]
        if not feasible:
            break
        nearest = min(feasible, key=lambda s: haversine_m(here, (s.lat, s.lon)))
        driven += haversine_m(here, (nearest.lat, nearest.lon))
        here, load = (nearest.lat, nearest.lon), load + nearest.change
        route.append(nearest)
        remaining.remove(nearest)
    return build_plan(depot, route, start_load)


def plan_optimised(
    depot,
    candidates: list[Stop],
    capacity: int = config.VAN_CAPACITY,
    start_load: int = config.VAN_START_LOAD,
    max_km: float = config.MAX_ROUTE_KM,
    seconds: int = 2,
) -> Plan:
    candidates = [s for s in candidates if s.change]
    if not candidates:
        return Plan([], [], 0.0)

    points = [depot] + [(s.lat, s.lon) for s in candidates]  # node 0 is the depot
    matrix = [[haversine_m(a, b) for b in points] for a in points]
    demand = [0] + [s.change for s in candidates]

    # The manager translates between our node numbers and the solver's internal indices.
    manager = pywrapcp.RoutingIndexManager(len(points), 1, 0)  # nodes, vehicles, depot
    routing = pywrapcp.RoutingModel(manager)

    distance = routing.RegisterTransitCallback(
        lambda i, j: matrix[manager.IndexToNode(i)][manager.IndexToNode(j)]
    )
    routing.SetArcCostEvaluatorOfAllVehicles(distance)
    routing.AddDimension(distance, 0, int(max_km * 1000), True, "Distance")

    bikes = routing.RegisterUnaryTransitCallback(lambda i: demand[manager.IndexToNode(i)])
    # The load must stay between 0 and `capacity` at every point of the route.
    routing.AddDimensionWithVehicleCapacity(bikes, 0, [capacity], False, "Load")
    routing.GetDimensionOrDie("Load").CumulVar(routing.Start(0)).SetValue(start_load)

    for node in range(1, len(points)):
        routing.AddDisjunction([manager.NodeToIndex(node)], SKIP_PENALTY)

    search = pywrapcp.DefaultRoutingSearchParameters()
    search.first_solution_strategy = (
        routing_enums_pb2.FirstSolutionStrategy.PARALLEL_CHEAPEST_INSERTION
    )
    # Guided local search keeps improving the first route until the time limit.
    search.local_search_metaheuristic = (
        routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    )
    search.time_limit.FromSeconds(seconds)

    # Start the search from the greedy route, so the result is never worse than greedy.
    routing.CloseModelWithParameters(search)
    greedy = plan_greedy(depot, candidates, capacity, start_load, max_km)
    indices = [manager.NodeToIndex(candidates.index(s) + 1) for s in greedy.stops]
    start = routing.ReadAssignmentFromRoutes([indices], True)
    if start is not None:
        solution = routing.SolveFromAssignmentWithParameters(start, search)
    else:
        solution = routing.SolveWithParameters(search)
    if solution is None:
        return greedy

    route = []
    index = solution.Value(routing.NextVar(routing.Start(0)))
    while not routing.IsEnd(index):
        route.append(candidates[manager.IndexToNode(index) - 1])
        index = solution.Value(routing.NextVar(index))
    return build_plan(depot, route, start_load)


def central_depot(points: list[tuple[float, float]]) -> tuple[float, float]:
    """The station closest to the middle of all stations."""
    middle = (
        sum(p[0] for p in points) / len(points),
        sum(p[1] for p in points) / len(points),
    )
    return min(points, key=lambda p: haversine_m(p, middle))
