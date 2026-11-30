"""Solve the chapter's two-stage objective exactly on small teaching cases."""

from __future__ import annotations

from functools import lru_cache
from itertools import permutations, product
from time import monotonic
from typing import Optional

from reslotting.instance import Instance
from reslotting.routing import (
    EPSILON, MAX_ROUTE_DISTANCE, MAX_UNIT_MOVES, Routes, Unit, decode,
    route_distance, validate,
)
from reslotting.search import SearchResult, evaluate

MAX_LOCATIONS = 8


def _shortest_routes(
    instance: Instance, units: list[Unit],
) -> Optional[Routes]:
    # For each nonempty subset, find the shortest feasible single route.
    single = {}
    options = [
        tuple(unit.rotate(i) for i in range(len(unit.path)))
        if unit.ring else (unit,)
        for unit in units
    ]
    for size in range(1, len(units) + 1):
        for order in permutations(range(len(units)), size):
            mask = sum(1 << idx for idx in order)

            for route in product(*(options[idx] for idx in order)):
                length = route_distance(instance, route)
                if length <= MAX_ROUTE_DISTANCE + EPSILON and (
                    mask not in single or length < single[mask][0]
                ):
                    single[mask] = (length, route)

    @lru_cache(maxsize=None)
    def partition(mask: int) -> Optional[tuple[float, Routes]]:
        if mask == 0:
            return 0.0, ()
        best = None
        first = mask & -mask
        for subset, (length, route) in single.items():
            if not subset & first or subset & mask != subset:
                continue
            remainder = partition(mask ^ subset)
            if remainder is not None:
                total = length + remainder[0]
                if best is None or total < best[0]:
                    best = (total, (route, *remainder[1]))
        return best

    result = partition((1 << len(units)) - 1)
    return None if result is None else result[1]


def solve_exact(instance: Instance, move_limit: int) -> SearchResult:
    """Enumerate assignments and choose the best route partition for each."""
    count = len(instance.locations)
    if count > MAX_LOCATIONS:
        raise ValueError(
            f"Exact enumeration supports up to {MAX_LOCATIONS} A locations."
        )
    if move_limit < 0:
        raise ValueError("Move limit must be nonnegative.")

    started = monotonic()
    initial = best = evaluate(instance, {}, ())
    sources = sorted(instance.occupied)
    iterations = 0
    for targets in permutations(range(count), len(sources)):
        moves = {a: b for a, b in zip(sources, targets) if a != b}
        if len(moves) > move_limit or any(
            source in instance.active and target in instance.top
            for source, target in moves.items()
        ):
            continue
        units = decode(moves)
        if any(unit.move_count > MAX_UNIT_MOVES for unit in units):
            continue
        iterations += 1
        candidate = evaluate(instance, moves, (), initial)
        lower_bound = candidate.order_distance + sum(
            instance.path_distance(unit.walk) for unit in units
        )
        if lower_bound >= best.objective(True) - EPSILON:
            continue
        routes = _shortest_routes(instance, units)
        if routes is None:
            continue
        candidate = evaluate(instance, moves, routes, candidate)
        if candidate.objective(True) < best.objective(True) - EPSILON:
            best = candidate
    validate(instance, best.routes, best.moves, move_limit)
    return SearchResult(
        initial, best, best, iterations, monotonic() - started, 0.0
    )
