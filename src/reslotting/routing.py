"""Decode stock assignments and connect feasible relocation units."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from math import inf, isfinite
from time import monotonic
from typing import Optional

from reslotting.instance import DEPOT, Instance

MAX_UNIT_MOVES = 20
MAX_ROUTE_DISTANCE = 10_000
EPSILON = 1e-6


@dataclass(frozen=True)
class Unit:
    """Represent a chain ending in an empty location or a closed cycle."""

    path: tuple[int, ...]
    ring: bool = False

    @property
    def walk(self) -> tuple[int, ...]:
        """Return the path with the closing edge of a cycle included."""
        return (*self.path, self.path[0]) if self.ring else self.path

    @property
    def move_count(self) -> int:
        """Count each loaded move, including the closing edge of a cycle."""
        return len(self.path) if self.ring else len(self.path) - 1

    @property
    def moves(self) -> dict[int, int]:
        """Return the source-to-destination inventory assignments."""
        walk = self.walk
        return dict(zip(walk, walk[1:]))

    @property
    def start(self) -> int:
        """Return the first location visited by the worker."""
        return self.path[0]

    @property
    def end(self) -> int:
        """Return the final location visited by the worker."""
        return self.start if self.ring else self.path[-1]

    def rotate(self, offset: int) -> Unit:
        """Change the visit origin of a cycle without changing its moves."""
        if not self.ring:
            return self
        return Unit(self.path[offset:] + self.path[:offset], True)


Route = tuple[Unit, ...]
Routes = tuple[Route, ...]


def decode(moves: dict[int, int]) -> list[Unit]:
    """Decode an injective assignment into disjoint chains and rings."""
    remaining = moves.copy()
    heads = sorted(moves.keys() - set(moves.values()))
    units = []
    for head in (*heads, *sorted(moves)):
        if head not in remaining:
            continue
        path = [head]
        while path[-1] in remaining:
            path.append(remaining.pop(path[-1]))
        ring = path[-1] == head
        units.append(Unit(tuple(path[:-1] if ring else path), ring))
    return units


def connection_distance(instance: Instance, route: Route) -> float:
    """Return travel between units and the depot."""
    sources = (DEPOT, *(unit.end for unit in route))
    targets = (*(unit.start for unit in route), DEPOT)
    return sum(instance.distance(a, b) for a, b in zip(sources, targets))


def route_distance(instance: Instance, route: Route) -> float:
    """Return the distance including both loaded and empty travel."""
    return connection_distance(instance, route) + sum(
        instance.path_distance(unit.walk) for unit in route
    )


def pack_routes(
    instance: Instance,
    units: Iterable[Unit],
    previous: Routes = (),
    *,
    deadline: float = inf,
) -> Optional[Routes]:
    """Insert each new unit at minimum cost within the route limit."""
    pending = dict.fromkeys(units)
    routes: list[Route] = []
    lengths = []
    for old_route in previous:
        route = tuple(unit for unit in old_route if unit in pending)
        if route:
            length = route_distance(instance, route)
            if length <= MAX_ROUTE_DISTANCE + EPSILON:
                routes.append(route)
                lengths.append(length)
                for unit in route:
                    pending.pop(unit)

    for unit in pending:
        if monotonic() >= deadline:
            return None
        unit_length = instance.path_distance(unit.walk)
        solo = (
            instance.distance(DEPOT, unit.start) + unit_length
            + instance.distance(unit.end, DEPOT)
        )
        best_delta = solo if solo <= MAX_ROUTE_DISTANCE + EPSILON else inf
        best = None
        for index, route in enumerate(routes):
            before = DEPOT
            for position in range(len(route) + 1):
                after = DEPOT
                if position < len(route):
                    after = route[position].start
                delta = (
                    unit_length + instance.distance(before, unit.start)
                    + instance.distance(unit.end, after)
                    - instance.distance(before, after)
                )
                if (delta < best_delta
                        and lengths[index] + delta <= MAX_ROUTE_DISTANCE):
                    best_delta, best = delta, (index, position)
                if position < len(route):
                    before = route[position].end
        if best is None:
            if best_delta == inf:
                return None
            routes.append((unit,))
            lengths.append(solo)
        else:
            index, position = best
            route = routes[index]
            routes[index] = route[:position] + (unit,) + route[position:]
            lengths[index] += best_delta
    return tuple(routes)


def flatten(routes: Routes) -> dict[int, int]:
    """Return the inventory assignment implied by relocation routes."""
    return {
        source: target
        for route in routes
        for unit in route
        for source, target in unit.moves.items()
    }


def validate(
    instance: Instance,
    routes: Routes,
    moves: dict[int, int],
    move_limit: int,
) -> None:
    """Check stock conservation and every route, unit, and placement limit."""
    used = set()
    legal = set(range(len(instance.locations)))
    count = 0
    for route in routes:
        length = route_distance(instance, route)
        if not isfinite(length) or length > MAX_ROUTE_DISTANCE + EPSILON:
            raise ValueError("Relocation route exceeds distance limit.")
        for unit in route:
            locations = set(unit.path)
            if (len(locations) != len(unit.path) or len(locations) < 2
                    or locations & used
                    or not locations <= legal):
                raise ValueError("Invalid or overlapping relocation units.")
            used.update(locations)
            occupied = unit.path if unit.ring else unit.path[:-1]
            if not set(occupied) <= instance.occupied:
                raise ValueError("Relocation starts at an empty location.")
            if not unit.ring and unit.end not in instance.empty:
                raise ValueError("A chain must end at a truly empty location.")
            if len(occupied) > MAX_UNIT_MOVES:
                raise ValueError("Relocation unit exceeds move limit.")
            count += len(occupied)
            for source, target in unit.moves.items():
                if source in instance.active and target in instance.top:
                    raise ValueError("Top level cannot receive active stock.")
    if count > move_limit or flatten(routes) != moves:
        raise ValueError("Routes violate the assignment or move budget.")
