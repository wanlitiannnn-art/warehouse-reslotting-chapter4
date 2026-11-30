"""Generate assignment candidates with ALNS destroy and repair operators."""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter
from collections.abc import Sequence
from random import Random
from time import monotonic
from typing import TYPE_CHECKING

from reslotting.instance import DEPOT, REPLENISHMENT

if TYPE_CHECKING:
    from reslotting.search import AssignmentSearch, Solution


def destroy(
    search: AssignmentSearch, solution: Solution, operator: int,
) -> set[int]:
    """Select a batch by frequency or co-occurrence in orders."""
    size = min(len(search.stock_ids), search.rng.randint(10, 40))
    moved = sorted(solution.moves.keys() & search.stock)
    selected = set(sample_up_to(moved, size // 4, search.rng))
    seed = search.rng.choice(search.priority)
    if operator == 1:
        related: Counter[int] = Counter()
        for idx in search.instance.orders_by_stock[seed]:
            related.update(search.instance.orders[idx].stock_units)
        selected.update(
            stock for stock, _ in related.most_common(size // 2)
        )
    for stock in search.rng.choices(
        search.priority,
        cum_weights=search.frequency_weights,
        k=size // 2,
    ):
        if len(selected) < size:
            selected.add(stock)
    remaining = [s for s in search.stock_ids if s not in selected]
    selected.update(sample_up_to(remaining, size - len(selected), search.rng))
    return selected


def insertion_cost(
    search: AssignmentSearch, stock: int, target: int, paths: list[list[int]],
    *, relocation_weight: int = 2,
) -> float:
    """Measure the change in order travel and estimated relocation cost."""
    distance = search.instance.distance
    cost = 0.0
    for path in paths:
        end = len(path) - (2 if path[-2] == REPLENISHMENT else 1)
        index = bisect_left(path, target, 1, end)
        before, after = path[index - 1:index + 1]
        cost += (
            distance(before, target) + distance(target, after)
            - distance(before, after)
        )
    if search.joint and stock != target:
        cost += relocation_weight * distance(stock, target)
    return cost


def repair(
    search: AssignmentSearch,
    solution: Solution,
    selected: set[int],
    operator: int,
    deadline: float,
) -> dict[int, int]:
    """Reinsert removed stock by lowest cost or randomly from the top K."""
    assignment = {
        stock: target for stock, target in solution.moves.items()
        if stock in search.stock and stock not in selected
    }
    occupied = {
        assignment.get(stock, stock) for stock in search.stock - selected
    }
    available = set(range(len(search.instance.locations))) - occupied
    order = sorted(selected, key=lambda s: (-search.frequency[s], s))
    for stock in order:
        if monotonic() >= deadline:
            return solution.moves
        if stock in search.frequency:
            legal = available & search.destinations
        else:
            legal = available
        if stock in available:
            legal = legal | {stock}

        # Some trials run out of legal slots after earlier insertions.
        if not legal:
            return solution.moves

        paths = []
        for idx in search.instance.orders_by_stock.get(stock, ()):
            order_data = search.instance.orders[idx]
            placed_stock = (
                item for item in order_data.stock_units
                if item != stock
                and (item not in selected or item in assignment)
            )
            stops = sorted(
                assignment.get(item, item) for item in placed_stock
            )
            if order_data.replenish:
                stops.append(REPLENISHMENT)
            paths.append([DEPOT, *stops, DEPOT])
        candidates = candidate_locations(search, legal, stock)
        old_location = solution.moves.get(stock, stock)
        if old_location in legal:
            candidates.add(old_location)
        ranked = sorted(
            candidates,
            key=lambda loc: (
                insertion_cost(search, stock, loc, paths), loc,
            ),
        )
        target = ranked[0]
        if operator != 0:
            target = search.rng.choice(ranked[:3])
        assignment[stock] = target
        available.remove(target)
    return {src: dst for src, dst in assignment.items() if src != dst}


def candidate_locations(
    search: AssignmentSearch, legal: set[int], stock: int,
) -> set[int]:
    """Keep nearby and sampled locations among feasible candidates."""
    if len(legal) <= 28:
        return legal
    near = []
    for loc in search.near:
        if loc in legal:
            near.append(loc)
            if len(near) == 12:
                break
    options = set(near) | set(sample_up_to(sorted(legal), 12, search.rng))
    if stock in legal:
        options.add(stock)
    return options


def sample_up_to(
    pool: Sequence[int], count: int, rng: Random,
) -> list[int]:
    """Sample without replacement, up to the number of available items."""
    return rng.sample(pool, min(count, len(pool)))
