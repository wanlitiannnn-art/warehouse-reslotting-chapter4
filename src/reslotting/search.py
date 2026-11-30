"""Coordinate stock assignment, route optimization, and evaluation."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from itertools import accumulate
from math import exp
from random import Random
from time import monotonic
from typing import Optional

from reslotting import destroy_repair, vnd
from reslotting.instance import DEPOT, Instance, Order
from reslotting.route_search import improve_routes
from reslotting.routing import (
    EPSILON, MAX_UNIT_MOVES, Routes, Unit, connection_distance, decode,
    flatten, pack_routes, validate,
)

SEED = 42


@dataclass(frozen=True)
class Solution:
    """Hold an assignment, the affected order distances, and its routes."""

    moves: dict[int, int]
    routes: Routes
    distances: tuple[float, ...]
    order_distance: float
    task_distance: float
    link_distance: float

    def objective(self, joint: bool) -> float:
        """Return the current search objective."""
        if joint:
            relocation = self.task_distance + self.link_distance
            return self.order_distance + relocation
        return self.order_distance


@dataclass(frozen=True)
class SearchResult:
    """Record both stages for chapter experiment reporting."""

    initial: Solution
    first: Solution
    final: Solution
    iterations: int
    first_seconds: float
    second_seconds: float


def evaluate(
    instance: Instance,
    moves: dict[int, int],
    routes: Routes,
    previous: Optional[Solution] = None,
) -> Solution:
    """Recalculate only orders whose stock destinations changed."""
    if previous is None:
        distances = [0.0] * len(instance.orders)
        changed = range(len(instance.orders))
        total = 0.0
    else:
        distances = list(previous.distances)
        stocks = {
            stock for stock in moves.keys() | previous.moves.keys()
            if moves.get(stock, stock) != previous.moves.get(stock, stock)
        }
        changed = sorted({
            order for stock in stocks
            for order in instance.orders_by_stock.get(stock, ())
        })
        total = previous.order_distance
    for idx in changed:
        path = instance.order_path(instance.orders[idx], moves)
        distance = instance.path_distance(path)
        total += distance - distances[idx]
        distances[idx] = distance

    return Solution(
        moves, routes, tuple(distances), total,
        sum(
            instance.path_distance(unit.walk)
            for route in routes for unit in route
        ),
        sum(connection_distance(instance, route) for route in routes),
    )


class AssignmentSearch:
    """Generate and evaluate inventory assignments in the first stage."""

    def __init__(
        self, instance: Instance, rng: Random, *, use_idle: bool, joint: bool,
    ) -> None:
        """Prepare stock priorities and depot-near locations."""
        self.instance = instance
        self.rng = rng
        self.joint = joint
        self.buffers = instance.idle if use_idle else set()
        self.stock = instance.occupied - self.buffers
        self.stock_ids = sorted(self.stock - (instance.top - instance.active))
        self.frequency = Counter({
            stock: len(orders)
            for stock, orders in instance.orders_by_stock.items()
        })
        self.priority = sorted(
            instance.active, key=lambda stock: (-self.frequency[stock], stock)
        )
        self.frequency_weights = list(
            accumulate(self.frequency[stock] for stock in self.priority)
        )
        self.hot = self.priority[:max(1, len(self.priority) // 5)]
        self.empty = instance.empty | self.buffers
        self.destinations = set(range(len(instance.locations))) - instance.top
        self.near = sorted(
            self.destinations,
            key=lambda loc: (instance.distance(DEPOT, loc), loc),
        )
        self.true_empty_near = sorted(
            instance.empty,
            key=lambda loc: (instance.distance(DEPOT, loc), loc),
        )

    def _restore_buffers(self, moves: dict[int, int]) -> list[Unit]:
        units = decode(moves)
        pending = []
        final = []
        for unit in units:
            if not unit.ring and unit.end in self.buffers:
                pending.append(unit)
            else:
                final.append(unit)

        if not pending:
            return final
        used = set(moves.values())
        free = [loc for loc in self.true_empty_near if loc not in used]
        distance = self.instance.distance
        while pending:
            unit = pending.pop()
            # Try a true empty end, a merged chain, or a closing move.
            options = [
                (distance(unit.end, loc) + distance(loc, DEPOT),
                 Unit((*unit.path, loc)), loc, None)
                for loc in free[:24]
            ]
            options.extend(
                (distance(unit.end, other.start)
                 - distance(DEPOT, other.start),
                 Unit(unit.path + other.path), None, idx)
                for idx, other in enumerate(final)
                if not other.ring
                and len(unit.path) + len(other.path) - 1 <= MAX_UNIT_MOVES
            )
            options.append((
                distance(unit.end, unit.start) + distance(unit.start, DEPOT),
                Unit(unit.path, True), None, None,
            ))
            _, fixed, empty, merged = min(options, key=lambda item: item[0])
            if empty is not None:
                free.remove(empty)
            if merged is not None:
                final.pop(merged)
            final.append(fixed)
        return final

    def candidate(
        self, raw: dict[int, int], previous: Solution, limit: int,
        deadline: float,
    ) -> Optional[Solution]:
        """Recover movement limits and score the resulting feasible plan."""
        if monotonic() >= deadline:
            return None
        instance = self.instance
        changes = {src: dst for src, dst in raw.items() if src in self.stock}
        units = self._restore_buffers(changes)
        units = self._rollback(units, limit)
        moves = {
            source: target for unit in units
            for source, target in unit.moves.items()
        }
        if moves == previous.moves:
            return previous
        routes = pack_routes(
            instance, units, previous.routes, deadline=deadline
        )
        if routes is None:
            return None
        return evaluate(instance, moves, routes, previous)

    def _split_units(self, units: list[Unit]) -> list[Unit]:
        instance = self.instance
        used = {loc for unit in units for loc in unit.path}
        free = instance.empty - instance.top - used
        result = []
        for unit in units:
            if unit.move_count <= MAX_UNIT_MOVES:
                result.append(unit)
                continue
            path = unit.path
            # Keep the original empty tail of a chain. Redirect earlier
            # pieces (and pieces of an oversized ring) to unused empty slots.
            if not unit.ring:
                tail = path[-(MAX_UNIT_MOVES + 1):]
                result.append(Unit(tail))
                path = path[:-(MAX_UNIT_MOVES + 1)]
            while path and free:
                block = path[:MAX_UNIT_MOVES]
                destination = min(
                    free,
                    key=lambda loc: (instance.distance(block[-1], loc), loc),
                )
                result.append(Unit((*block, destination)))
                path = path[MAX_UNIT_MOVES:]
                free.remove(destination)
        return result

    def _rollback(self, units: list[Unit], limit: int) -> list[Unit]:
        if any(unit.move_count > MAX_UNIT_MOVES for unit in units):
            units = self._split_units(units)
        count = sum(unit.move_count for unit in units)
        if count <= limit:
            return units

        instance = self.instance
        moves = {
            source: target for unit in units
            for source, target in unit.moves.items()
        }
        while count > limit:
            # Shortlist least-used stock, then compare its actual order-cost
            # impact and the estimated saving in relocation travel.
            def frequency(index: int) -> int:
                unit = units[index]
                if unit.ring:
                    return sum(self.frequency[loc] for loc in unit.path)
                return self.frequency[unit.start]

            shortlist = sorted(range(len(units)), key=frequency)[:6]
            best_index = -1
            best_cost = float("inf")
            for index in shortlist:
                unit = units[index]
                removed = list(unit.moves) if unit.ring else [unit.start]
                affected = {
                    order for stock in removed
                    for order in instance.orders_by_stock.get(stock, ())
                }
                delta = -sum(
                    instance.path_distance(
                        instance.order_path(instance.orders[i], moves)
                    )
                    for i in affected
                )
                reduced = {stock: moves.pop(stock) for stock in removed}
                delta += sum(
                    instance.path_distance(
                        instance.order_path(instance.orders[i], moves)
                    )
                    for i in affected
                )
                moves.update(reduced)
                delta -= instance.distance(unit.path[0], unit.path[1])
                if unit.ring:
                    delta -= instance.path_distance(unit.walk[1:])
                cost = delta / len(removed)
                if cost < best_cost:
                    best_index, best_cost = index, cost

            unit = units[best_index]
            if unit.ring or len(unit.path) == 2:
                units.pop(best_index)
                count -= unit.move_count
                for stock in unit.moves:
                    moves.pop(stock)
            else:
                units[best_index] = Unit(unit.path[1:])
                count -= 1
                moves.pop(unit.start)
        return units

    def greedy(
        self, initial: Solution, limit: int, deadline: float,
    ) -> tuple[Solution, int]:
        """Apply the turnover baseline to vacant working locations."""
        available = self.empty & self.destinations
        moves: dict[int, int] = {}
        best = current = initial
        iterations = 0
        for stock in self.priority:
            if not available or len(moves) >= limit or monotonic() >= deadline:
                break
            paths = []
            for idx in self.instance.orders_by_stock[stock]:
                order = self.instance.orders[idx]
                remaining = Order(
                    order.replenish,
                    tuple(s for s in order.stock_units if s != stock),
                )
                paths.append(self.instance.order_path(remaining, moves))
            target = min(
                destroy_repair.candidate_locations(self, available, stock),
                key=lambda loc: (
                    destroy_repair.insertion_cost(
                        self, stock, loc, paths, relocation_weight=1
                    ),
                    loc,
                ),
            )
            moves[stock] = target
            available.remove(target)
            iterations += 1
            if iterations % 32 == 0:
                candidate = self.candidate(moves, current, limit, deadline)
                if candidate is not None:
                    current = candidate
                    if current.objective(True) < best.objective(True):
                        best = current

        if iterations % 32:
            candidate = self.candidate(moves, current, limit, deadline)
            if (
                candidate is not None
                and candidate.objective(True) < best.objective(True)
            ):
                best = candidate
        return best, iterations


def solve(
    instance: Instance,
    variant: str,
    *,
    seconds: float,
    move_limit: int,
    max_iterations: int = 1_000_000,
) -> SearchResult:
    """Compute a feasible plan using a chapter experiment variant."""
    if variant not in {
        "AlnsVnd", "Alns", "Greedy", "NoRestart", "NoVnd", "NoDeadAsEmpty",
    }:
        raise ValueError(f"Unknown search variant: {variant}")
    if seconds <= 0 or move_limit < 0 or max_iterations <= 0:
        raise ValueError("Invalid search budget.")
    started = monotonic()
    deadline = started + seconds
    rng = Random(SEED)
    initial = evaluate(instance, {}, ())
    search = AssignmentSearch(
        instance, rng,
        use_idle=variant != "NoDeadAsEmpty", joint=variant != "Alns",
    )
    if move_limit == 0:
        best, iterations = initial, 0
    elif variant == "Greedy":
        best, iterations = search.greedy(initial, move_limit, deadline)
    else:
        best, iterations = _alns(
            search, initial, variant, move_limit, max_iterations, deadline
        )
    first_seconds = monotonic() - started
    started = monotonic()
    routes = best.routes
    if variant != "Greedy":
        routes = improve_routes(instance, routes, rng)
    final = evaluate(instance, flatten(routes), routes, best)
    validate(instance, routes, final.moves, move_limit)
    return SearchResult(
        initial, best, final, iterations, first_seconds, monotonic() - started
    )


def _alns(
    search: AssignmentSearch,
    initial: Solution,
    variant: str,
    move_limit: int,
    max_iterations: int,
    deadline: float,
) -> tuple[Solution, int]:
    rng = search.rng
    restart = variant != "NoRestart"
    use_vnd = variant not in {"Alns", "NoVnd"}
    limit = min(100, move_limit) if restart else move_limit
    joint = search.joint
    best = current = initial
    destroy_weights = [1.0, 1.0]
    repair_weights = [1.0, 1.0]
    temperature = 100.0
    stagnant = 0
    iteration = 0
    while monotonic() < deadline and iteration < max_iterations:
        iteration += 1
        destroy = rng.choices((0, 1), weights=destroy_weights)[0]
        repair = rng.choices((0, 1), weights=repair_weights)[0]
        selected = destroy_repair.destroy(search, current, destroy)
        raw = destroy_repair.repair(
            search, current, selected, repair, deadline
        )
        candidate = search.candidate(raw, current, limit, deadline)
        score = 0.0
        stagnant += 1
        if candidate is not None and candidate.moves != current.moves:
            value = candidate.objective(joint)
            delta = value - current.objective(joint)
            if value + EPSILON < best.objective(joint):
                best, stagnant, score = candidate, 0, 0.6
            if delta < -EPSILON:
                current, score = candidate, max(score, 0.4)
            elif rng.random() < exp(-max(delta, 0) / temperature):
                current, score = candidate, max(score, 0.2)

        # Keep every operator selectable even after many rejected trials.
        destroy_weights[destroy] = max(
            0.05, (destroy_weights[destroy] + score) / 2
        )
        repair_weights[repair] = max(
            0.05, (repair_weights[repair] + score) / 2
        )
        temperature = max(0.01, temperature * 0.995)

        if use_vnd and (iteration == 1 or iteration % 150 == 0):
            best = vnd.improve_assignment(
                search, best, limit, min(deadline, monotonic() + 1.0)
            )
            if best.objective(joint) < current.objective(joint):
                current = best
        if restart and stagnant >= 20:
            limit = min(move_limit, limit + 100)
            current, stagnant, temperature = best, 0, 100.0
            destroy_weights = [1.0, 1.0]
            repair_weights = [1.0, 1.0]
    return best, iteration
