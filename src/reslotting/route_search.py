"""Optimize second-stage relocation routes by randomized local search."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from functools import lru_cache
from itertools import product
from random import Random
from time import monotonic

from reslotting.instance import Instance
from reslotting.routing import (
    EPSILON, MAX_ROUTE_DISTANCE, Route, Routes, connection_distance,
)


def _best_routes(
    incumbent: Routes,
    candidates: Iterable[Routes],
    costs: Callable[[Route], tuple[float, float]],
    deadline: float,
) -> Routes:
    best = incumbent
    best_link = sum(costs(route)[0] for route in best)
    for routes in candidates:
        if monotonic() >= deadline:
            break
        measures = [costs(route) for route in routes]
        distance = sum(link for link, _ in measures)
        if distance + EPSILON < best_link and all(
            total <= MAX_ROUTE_DISTANCE + EPSILON for _, total in measures
        ):
            best, best_link = routes, distance
    return best


def improve_routes(
    instance: Instance,
    routes: Routes,
    rng: Random,
    *,
    seconds: float = 60,
    iterations: int = 200,
) -> Routes:
    """Apply six randomized connection neighborhoods to fixed stock moves."""
    deadline = monotonic() + seconds

    @lru_cache(maxsize=2048)
    def costs(route: Route) -> tuple[float, float]:
        link = connection_distance(instance, route)
        task = sum(instance.path_distance(unit.walk) for unit in route)
        return link, link + task

    for _ in range(iterations):
        if not routes or monotonic() >= deadline:
            break
        operator = rng.randrange(6)
        route_id = rng.randrange(len(routes))
        route = routes[route_id]
        index = rng.randrange(len(route))
        unit = route[index]

        if operator == 0:
            if unit.ring:
                prefix, suffix = route[:index], route[index + 1:]
                candidates = (
                    _replace(routes, {
                        route_id: prefix + (unit.rotate(offset),) + suffix,
                    })
                    for offset in range(1, len(unit.path))
                )
                routes = _best_routes(routes, candidates, costs, deadline)
            continue

        if operator < 4:
            target_id = route_id
        elif len(routes) > 1:
            target_id = rng.choice(
                [idx for idx in range(len(routes)) if idx != route_id]
            )
        else:
            continue

        target = routes[target_id]
        if operator == 1:
            first, last = sorted((index, rng.randrange(len(route))))
            reversed_segment = route[first:last + 1][::-1]
            changed = route[:first] + reversed_segment + route[last + 1:]
            candidates = (_replace(routes, {route_id: changed}),)
        elif operator in (2, 4):
            position = rng.randrange(len(target))
            candidates = _swaps(routes, route_id, target_id, index, position)
        else:
            shortened = route[:index] + route[index + 1:]
            if target_id == route_id:
                target = shortened
                candidates = (
                    _replace(routes, {route_id:
                        target[:position] + (unit,) + target[position:]})
                    for position in range(len(target) + 1)
                )
            else:
                candidates = (
                    _replace(routes, {
                        route_id: shortened,
                        target_id: (
                            target[:position] + (unit,) + target[position:]
                        ),
                    })
                    for position in range(len(target) + 1)
                )
        routes = _best_routes(routes, candidates, costs, deadline)
    return routes


def _swaps(
    routes: Routes, first: int, second: int, i: int, j: int,
) -> Iterator[Routes]:
    if first == second and i == j:
        return
    route, target = routes[first], routes[second]
    left, right = route[i], target[j]
    left_offsets = range(len(left.path)) if left.ring else range(1)
    right_offsets = range(len(right.path)) if right.ring else range(1)
    for a, b in product(left_offsets, right_offsets):
        if first == second:
            units = list(route)
            units[i], units[j] = right.rotate(b), left.rotate(a)
            yield _replace(routes, {first: tuple(units)})
        else:
            yield _replace(routes, {
                first: route[:i] + (right.rotate(b),) + route[i + 1:],
                second: target[:j] + (left.rotate(a),) + target[j + 1:],
            })


def _replace(routes: Routes, changes: dict[int, Route]) -> Routes:
    return tuple(
        route for i, original in enumerate(routes)
        if (route := changes.get(i, original))
    )
