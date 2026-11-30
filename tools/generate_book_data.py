"""Generate six synthetic periods on the preserved warehouse geometry."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import accumulate, count
import json
from math import ceil
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from typing import Any, Iterator, Optional

ROOT = Path(__file__).resolve().parents[1]
LAYOUT = ROOT / "data/book/loc/location.json"
REBUILT_DATA = ROOT / "data/book-rebuilt"
SEED = 42
PERIODS = (
    ("202501", 2200, 0.22),
    ("202502", 2500, 0.26),
    ("202503", 3400, 0.33),
    ("202504", 2800, 0.31),
    ("202505", 3000, 0.30),
    ("202506", 3200, 0.28),
)
CATALOG_SIZE = 6000
ACTIVE_SKUS = 3900
REPLENISH_SHARE = 0.11
LAYOUT_FIELDS = (
    "algoType", "xCoord", "yCoord", "extraDistance",
    "turningPoint1X", "turningPoint1Y", "turningPoint2X", "turningPoint2Y",
)


@dataclass
class Batch:
    """Track one synthetic stock batch between planning periods."""

    location: str
    sku: int
    lot: str
    serial: int
    quantity: int

    def to_row(self) -> dict[str, Any]:
        """Format the batch for the monthly input reader."""
        return {
            "loc": self.location,
            "sku": _sku_code(self.sku),
            "lot02": self.lot,
            "receiptDate": f"{self.lot} 00:00:00",
            "lpn": f"BOOK-B{self.serial:06d}",
            "qty": self.quantity,
            "whseid": "BOOK",
        }


@dataclass(frozen=True)
class Booking:
    """Store a synthetic order before FIFO allocation."""

    number: int
    time: datetime
    replenish: bool
    quantities: dict[int, int]


def _sku_code(sku: int) -> str:
    return f"BOOK-SKU-{sku:05d}"


def _write_rows(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as stream:
        stream.write("[\n")
        for index, row in enumerate(rows):
            if index:
                stream.write(",\n")
            stream.write("  " + json.dumps(row, ensure_ascii=False))
        stream.write("\n]\n")


def _book_layout(path: Path) -> list[dict[str, Any]]:
    original = json.loads(path.read_text(encoding="utf-8"))
    counts: Counter[str] = Counter()
    locations = []
    # Preserve the within-zone sort order used by the picking policy.
    for row in sorted(original, key=lambda item: item["loc"]):
        zone = row["algoType"]
        counts[zone] += 1
        geometry = {name: row[name] for name in LAYOUT_FIELDS}
        locations.append({"loc": f"{zone}{counts[zone]:05d}", **geometry})
    return sorted(locations, key=lambda row: row["loc"])


def _bookings(
    rng: Random,
    start: datetime,
    order_count: int,
    active: list[int],
) -> list[Booking]:
    weights = list(accumulate(8 if i < 350 else 2 for i in range(len(active))))
    families: dict[int, list[int]] = defaultdict(list)
    for sku in active:
        families[(sku - 1) // 40].append(sku)
    replenishments = set(
        rng.sample(range(order_count), round(order_count * REPLENISH_SHARE))
    )
    bookings = []
    for number in range(order_count):
        replenish = number in replenishments
        size = max(1, min(16, round(rng.gammavariate(2, 2.35))))
        anchor, = rng.choices(active, cum_weights=weights)
        skus = {anchor}
        peers = [sku for sku in families[(anchor - 1) // 40] if sku != anchor]
        if rng.random() < 0.65:
            skus.update(rng.sample(peers, min(size - 1, len(peers), 2)))
        while len(skus) < size:
            skus.update(rng.choices(active, cum_weights=weights))
        quantities = {
            sku: rng.randint(5, 12) if replenish else rng.randint(1, 4)
            for sku in sorted(skus)
        }
        # Spread arrivals across days and three shifts. Each arrival is unique.
        days, minutes = divmod(number * 28 * 840 // order_count, 840)
        time = start + timedelta(days=days, hours=8, minutes=minutes)
        bookings.append(Booking(number, time, replenish, quantities))
    return bookings


def _opening_stock(
    rng: Random,
    start: datetime,
    slots: dict[str, int],
    bookings: list[Booking],
    remaining: list[Batch],
    serials: Iterator[int],
) -> list[Batch]:
    demand: Counter[int] = Counter()
    for booking in bookings:
        demand.update(booking.quantities)
    slot_count = Counter(slots.values())
    keep = [batch for batch in remaining if batch.location in slots]
    available: Counter[str] = Counter()
    for batch in keep:
        available[batch.location] += batch.quantity
    for location, sku in slots.items():
        required = ceil(demand[sku] * 1.10 / slot_count[sku])
        target = max(rng.randint(10, 24), required)
        if available[location] >= target:
            continue
        age = rng.randint(1, 120) if start.month == 1 else 0
        lot = (start - timedelta(days=age)).date().isoformat()
        inbound = target - available[location]
        keep.append(Batch(location, sku, lot, next(serials), inbound))
    return keep


def _pick_details(
    rng: Random,
    bookings: list[Booking],
    stock: list[Batch],
    forward: list[str],
    month: str,
) -> list[dict[str, Any]]:
    queues: dict[int, deque[Batch]] = defaultdict(deque)
    for batch in sorted(stock, key=lambda b: (b.lot, b.serial)):
        queues[batch.sku].append(batch)

    details = []
    shift_orders: Counter[tuple[int, int]] = Counter()
    for booking in bookings:
        if booking.replenish:
            # The input reader groups replenishment by picker, date and shift.
            shift = (booking.time.hour >= 12) + (booking.time.hour >= 18)
            group = (booking.time.day, shift)
            shift_orders[group] += 1
            picker = shift_orders[group]
            destination = rng.choice(forward)
        else:
            picker = rng.randint(1, 32)
            destination = "BOOK-DEPOT"
        order_fields = {
            "type": "replenish" if booking.replenish else "orderpick",
            "orderKey": f"BOOK-{month}-{booking.number + 1:04d}",
            "pickBy": f"BOOK-W{picker:02d}",
            "pickTime": booking.time.isoformat(sep=" "),
            "toLoc": destination,
        }
        for sku, quantity in booking.quantities.items():
            while quantity:
                batch = queues[sku][0]
                picked = min(quantity, batch.quantity)
                details.append({
                    **order_fields,
                    "sku": _sku_code(sku),
                    "fromLoc": batch.location,
                    "qty": picked,
                })
                quantity -= picked
                batch.quantity -= picked
                if batch.quantity == 0:
                    queues[sku].popleft()
    return details


def generate(layout: Path, output: Path, seed: int) -> None:
    """Write a fresh dataset using only the supplied layout as input."""
    if output.exists():
        raise FileExistsError(f"Output already exists: {output}")
    rng = Random(seed)
    locations = _book_layout(layout)
    storage = [row["loc"] for row in locations if row["algoType"] == "A"]
    forward = [row["loc"] for row in locations if row["algoType"] == "B"]
    occupied_counts = [
        round(len(storage) * (1 - empty_ratio))
        for _, _, empty_ratio in PERIODS
    ]
    if not forward or min(occupied_counts) < CATALOG_SIZE:
        raise ValueError("Expected the full chapter layout with A and B zones.")
    rng.shuffle(storage)
    catalog = list(range(1, CATALOG_SIZE + 1))
    order_rank = rng.sample(catalog, len(catalog))
    extra_slots = len(storage) - CATALOG_SIZE
    slot_skus = catalog + rng.choices(order_rank[:2800], k=extra_slots)
    serials = count(1)
    remaining: list[Batch] = []
    settings = []

    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temporary:
        staged = Path(temporary) / "data"
        _write_rows(staged / "loc/location.json", locations)
        for period, (month, order_count, _) in enumerate(PERIODS):
            start = datetime.strptime(month, "%Y%m")
            occupied = occupied_counts[period]
            slots = dict(zip(storage[:occupied], slot_skus[:occupied]))
            offset = 130 * period
            active = order_rank[offset:offset + ACTIVE_SKUS]
            bookings = _bookings(rng, start, order_count, active)
            stock = _opening_stock(
                rng, start, slots, bookings, remaining, serials
            )
            _write_rows(
                staged / "stock" / f"{month}.json",
                [batch.to_row() for batch in stock],
            )
            details = _pick_details(rng, bookings, stock, forward, month)
            _write_rows(staged / "pickDetail" / f"{month}.json", details)
            remaining = [batch for batch in stock if batch.quantity]
            settings.append({
                "month": month,
                "orders": order_count,
                "replenishment_orders": sum(o.replenish for o in bookings),
                "empty_storage_locations": len(storage) - occupied,
            })
        (staged / "generation.json").write_text(
            json.dumps({
                "seed": seed,
                "layout": "original geometry, regenerated location codes",
                "inventory_and_orders": "synthetic",
                "storage_locations": len(storage),
                "periods": settings,
            }, indent=2) + "\n",
            encoding="utf-8",
        )
        staged.rename(output)


def main(argv: Optional[list[str]] = None) -> None:
    """Parse the source layout and the independent output directory."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--layout", type=Path, default=LAYOUT)
    parser.add_argument("--output", type=Path, default=REBUILT_DATA)
    parser.add_argument("--seed", type=int, default=SEED)
    args = parser.parse_args(argv)
    try:
        generate(args.layout, args.output.resolve(), args.seed)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print("书籍合成数据目录", args.output.resolve())


if __name__ == "__main__":
    main()
