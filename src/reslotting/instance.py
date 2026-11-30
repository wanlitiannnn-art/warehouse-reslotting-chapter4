"""Prepare FIFO orders and aisle distances from the chapter's JSON files."""

from __future__ import annotations

from collections import Counter, defaultdict, deque
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
import json
from math import ceil
from pathlib import Path
from typing import Any

Point = tuple[float, float]
DEPOT = -1
REPLENISHMENT = -2
REAL_DEPOT = (-25.71, 28.0)


@dataclass(frozen=True)
class Location:
    """Store the coordinates and aisle access points of a location."""

    code: str
    zone: str
    point: Point
    turns: tuple[Point, Point]
    access: float

    @classmethod
    def from_json(cls, row: dict[str, Any]) -> Location:
        """Read coordinates and convert the access distance to metres."""
        first, second = (
            (float(row[f"turningPoint{i}X"]),
             float(row[f"turningPoint{i}Y"]))
            for i in (1, 2)
        )
        return cls(
            row["loc"],
            row["algoType"],
            (float(row["xCoord"]), float(row["yCoord"])),
            (first, second),
            float(row.get("extraDistance", 0)) / 10,
        )


@dataclass(frozen=True)
class Stock:
    """Identify a stock batch and its FIFO sorting keys."""

    sku: str
    lot: str
    lpn: str
    quantity: int


@dataclass(frozen=True)
class Demand:
    """Group requests by order or replenishment shift."""

    time: str
    replenish: bool
    quantities: dict[str, int]


@dataclass(frozen=True)
class Order:
    """Store the identities of the stock units assigned to an order."""

    replenish: bool
    stock_units: tuple[int, ...]


def _read_json(path: Path) -> list[dict[str, Any]]:
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def _manhattan(a: Point, b: Point) -> float:
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def _distance(a: Location, b: Location) -> float:
    same_aisle = all(
        abs(p[0] - q[0]) < 1e-6 and abs(p[1] - q[1]) < 1e-6
        for p, q in zip(a.turns, b.turns)
    )
    if same_aisle:
        walk = _manhattan(a.point, b.point)
    else:
        walk = min(
            _manhattan(a.point, p)
            + _manhattan(p, q)
            + _manhattan(q, b.point)
            for p in a.turns
            for q in b.turns
        )
    return walk + a.access + b.access


def _demands(path: Path, simulated: bool) -> list[Demand]:
    rows = _read_json(path)
    if simulated:
        demands = []
        for row in rows:
            quantities: Counter[str] = Counter()
            for sku, quantity in row["skus"]:
                quantities[sku] += int(quantity)
            demands.append(
                Demand(row["pickTime"], row["replenish"], dict(quantities))
            )
        return demands

    groups = defaultdict(list)
    for row in rows:
        if row["type"] == "orderpick":
            key = (False, row["pickBy"], row["orderKey"])
        elif row["type"] == "replenish":
            date, time = row["pickTime"].split(" ", maxsplit=1)
            shift = sum(time >= hour for hour in ("07:30", "12:00", "18:00"))
            key = (True, row["pickBy"], date, shift)
        else:
            continue
        groups[key].append(row)

    demands = []
    for key, details in groups.items():
        quantities: Counter[str] = Counter()
        for row in details:
            quantities[row["sku"]] += int(row["qty"])
        time = min(row["pickTime"] for row in details)
        demands.append(Demand(time, key[0], dict(quantities)))
    return sorted(
        demands,
        key=lambda o: (o.time, o.replenish, -len(o.quantities)),
    )


def _assign_fifo(
    demands: list[Demand],
    inventory: dict[str, list[Stock]],
    indices: dict[str, int],
) -> list[Order]:
    demand_by_sku: Counter[str] = Counter()
    stock_by_sku: dict[str, list[tuple[str, Stock]]] = defaultdict(list)
    for order in demands:
        demand_by_sku.update(order.quantities)
    for code, batches in inventory.items():
        for batch in batches:
            stock_by_sku[batch.sku].append((code, batch))

    queues: dict[str, deque[tuple[str, int]]] = {}
    for sku, batches in stock_by_sku.items():
        batches.sort(key=lambda item: (item[1].lot, item[1].lpn))
        supply = sum(batch.quantity for _, batch in batches)
        # Scale a stock snapshot up to the planning period's aggregate demand.
        scale = max(1.0, demand_by_sku[sku] / supply) if supply > 0 else 1.0
        queues[sku] = deque(
            (code, ceil(batch.quantity * scale)) for code, batch in batches
        )

    orders = []
    for demand in sorted(demands, key=lambda order: order.time):
        visits = set()
        for sku, quantity in demand.quantities.items():
            queue = queues.get(sku)
            while quantity > 0 and queue:
                code, available = queue[0]
                if code in indices:
                    visits.add(indices[code])
                if available > quantity:
                    queue[0] = (code, available - quantity)
                    break
                quantity -= available
                queue.popleft()
        if visits:
            orders.append(Order(demand.replenish, tuple(sorted(visits))))
    return orders


class Instance:
    """Represent stock units by the indices of their initial locations."""

    def __init__(
        self,
        locations: list[Location],
        inventory: dict[str, list[Stock]],
        demands: list[Demand],
        *,
        simulated: bool,
    ) -> None:
        """Index stock identities, orders, and terminal coordinates."""
        self.locations = [loc for loc in locations if loc.zone == "A"]
        if not self.locations:
            raise ValueError("The layout contains no A-zone locations.")
        indices = {loc.code: i for i, loc in enumerate(self.locations)}
        self.occupied = {
            idx for code, idx in indices.items() if inventory[code]
        }
        self.orders = _assign_fifo(demands, inventory, indices)
        if not self.orders:
            raise ValueError("No A-zone order visits after FIFO allocation.")

        self.orders_by_stock: dict[int, list[int]] = defaultdict(list)
        for idx, order in enumerate(self.orders):
            for stock in order.stock_units:
                self.orders_by_stock[stock].append(idx)
        self.active = set(self.orders_by_stock)
        self.idle = self.occupied - self.active
        self.empty = set(indices.values()) - self.occupied

        max_access = max(loc.access for loc in locations)
        self.top = {
            idx for idx, loc in enumerate(self.locations)
            if abs(loc.access - max_access) < 1e-6
        }
        forward = [loc.point for loc in locations if loc.zone == "B"]
        depot = (0.0, 0.0) if simulated else REAL_DEPOT
        center = depot
        if forward:
            x, y = zip(*forward)
            center = ((min(x) + max(x)) / 2, (min(y) + max(y)) / 2)
        self.nodes = self.locations + [
            Location("replenishCenter", "B", center, (center, center), 0),
            Location("depot", "", depot, (depot, depot), 0),
        ]
        self._cached_distance = lru_cache(maxsize=262_144)(self._measure)

    @classmethod
    def load(
        cls,
        layout_path: Path,
        stock_path: Path,
        order_path: Path,
        *,
        simulated: bool,
        history: Sequence[tuple[tuple[str, ...], bool]] = (),
    ) -> Instance:
        """Replay earlier plans before allocating this period’s orders."""
        locations = sorted(
            (Location.from_json(row) for row in _read_json(layout_path)),
            key=lambda loc: loc.code,
        )
        inventory: dict[str, list[Stock]] = {
            loc.code: [] for loc in locations
        }
        for row in _read_json(stock_path):
            if row["loc"] in inventory:
                inventory[row["loc"]].append(
                    Stock(row["sku"], str(row.get("lot02", "")),
                          str(row.get("lpn", "")), int(row["qty"]))
                )
        for path, ring in history:
            replay_inventory(inventory, path, ring)
        return cls(
            locations, inventory, _demands(order_path, simulated),
            simulated=simulated,
        )

    def _measure(self, a: int, b: int) -> float:
        return _distance(self.nodes[a], self.nodes[b])

    def distance(self, a: int, b: int) -> float:
        """Return symmetric distance including both access costs."""
        return self._cached_distance(min(a, b), max(a, b))

    def path_distance(self, path: Sequence[int]) -> float:
        """Sum aisle distances between consecutive path points."""
        return sum(self.distance(a, b) for a, b in zip(path, path[1:]))

    def order_path(self, order: Order, moves: dict[int, int]) -> list[int]:
        """Visit the assigned locations in fixed location-code order."""
        stops = sorted(moves.get(stock, stock) for stock in order.stock_units)
        if order.replenish:
            stops.append(REPLENISHMENT)
        return [DEPOT, *stops, DEPOT]


def replay_inventory(
    inventory: dict[str, list[Stock]], path: tuple[str, ...], ring: bool
) -> None:
    """Replay a plan and retain any stock now at the chain end."""
    tail = inventory[path[-1]]
    for source, target in reversed(list(zip(path, path[1:]))):
        if ring:
            inventory[target] = inventory[source]
        else:
            inventory[target].extend(inventory[source])
        inventory[source] = []
    if ring:
        inventory[path[0]] = tail
