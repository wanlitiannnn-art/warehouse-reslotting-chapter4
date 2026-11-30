"""Improve stock assignments by variable neighborhood descent (VND)."""

from __future__ import annotations

from time import monotonic
from typing import TYPE_CHECKING, Optional

from reslotting.destroy_repair import sample_up_to
from reslotting.instance import DEPOT
from reslotting.routing import EPSILON, Unit

if TYPE_CHECKING:
    from reslotting.search import AssignmentSearch, Solution


def improve_assignment(
    search: AssignmentSearch,
    best: Solution,
    limit: int,
    deadline: float,
) -> Solution:
    """Restart the neighborhood sequence whenever a move improves it."""
    neighborhood = 0
    while neighborhood < 5 and monotonic() < deadline:
        improved = False
        for _ in range(8):
            if monotonic() >= deadline:
                break
            proposal = _neighbor(search, best, neighborhood)
            if proposal is None:
                continue
            candidate = search.candidate(proposal, best, limit, deadline)
            if (
                candidate is not None
                and candidate.objective(True) + EPSILON
                < best.objective(True)
            ):
                best, improved = candidate, True
                break
        neighborhood = 0 if improved else neighborhood + 1
    return best


def _neighbor(
    search: AssignmentSearch,
    solution: Solution,
    neighborhood: int,
) -> Optional[dict[int, int]]:
    units = [unit for route in solution.routes for unit in route]
    chains = [unit for unit in units if not unit.ring]
    used = solution.moves.keys() | set(solution.moves.values())
    unused = search.destinations - used
    moves = solution.moves.copy()
    # Try joining chains, changing an endpoint, or replacing a moved stock.
    if neighborhood == 0 and len(chains) > 1:
        first, second = search.rng.sample(chains, 2)
        moves[first.path[-2]] = second.start
    elif neighborhood == 1 and chains and (free := unused & search.empty):
        chain = search.rng.choice(chains)
        moves[chain.path[-2]] = search.rng.choice(sorted(free))
    elif neighborhood == 2 and units and (stock := unused & search.stock):
        unit = search.rng.choice(units)
        source = search.rng.choice(list(unit.moves))
        replacement = max(
            sample_up_to(sorted(stock), 5, search.rng),
            key=search.frequency.__getitem__,
        )
        for origin in unit.moves:
            moves.pop(origin)
        path = tuple(
            replacement if loc == source else loc for loc in unit.path
        )
        moves.update(Unit(path, unit.ring).moves)
    elif neighborhood >= 3:
        # Rank sampled targets by pick frequency or distance to the depot.
        sources = sorted(
            (set(search.hot) & unused) or (search.instance.active & unused)
        )
        targets = unused & search.stock if neighborhood == 3 else unused
        if not sources or len(targets) < 2:
            return None
        source = search.rng.choice(sources)
        peers = sample_up_to(sorted(targets - {source}), 8, search.rng)
        if neighborhood == 3:
            target = min(peers, key=search.frequency.__getitem__)
        else:
            target = min(
                peers, key=lambda loc: search.instance.distance(DEPOT, loc)
            )
        moves[source] = target
        if target in search.stock:
            moves[target] = source
    else:
        return None

    if any(
        source in search.instance.active and dest in search.instance.top
        for source, dest in moves.items()
    ):
        return None
    return moves
