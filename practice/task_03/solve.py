"""Compare four move limits with the chapter's ALNS-VND and RLS solver."""

from __future__ import annotations

from datetime import datetime, timedelta
from math import ceil
from pathlib import Path
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from reslotting.instance import Instance

LOCATION_COUNT = 40
MOVE_PERCENTAGES = (5, 10, 20, 30)
SEARCH_SECONDS = 5.0
SEARCH_ITERATIONS = 300


def build_instance() -> Instance:
    """Build a fixed 40-location instance with 104 outbound orders."""
    from reslotting.instance import Demand, Instance, Location, Stock

    turns = ((0.0, 0.0), (float(LOCATION_COUNT), 0.0))
    start_time = datetime(2025, 7, 1, 8)
    locations = []
    inventory: dict[str, list[Stock]] = {}
    demands = []
    for position in range(1, LOCATION_COUNT + 1):
        code = f"A{position:02d}"
        access = 1.0 if position >= 37 else 0.0
        locations.append(Location(code, "A", (float(position), 0.0),
                                  turns, access))
        inventory[code] = []
        if 9 <= position <= 36:
            inventory[code].append(Stock(code, "2025-06-01", code, 10))
            order_count = 2 if position <= 24 else 6
            for _ in range(order_count):
                time = start_time + timedelta(minutes=len(demands))
                demands.append(
                    Demand(time.isoformat(sep=" "), False, {code: 1})
                )
    return Instance(locations, inventory, demands, simulated=True)


def main() -> None:
    """Print the move limit experiment as a Markdown table."""
    from reslotting.search import SEED, evaluate, solve

    instance = build_instance()
    print(f"{len(instance.locations)} 个库位、{len(instance.orders)} 张订单，"
          f"随机种子 {SEED}，第一阶段最多 {SEARCH_SECONDS:g} 秒或 "
          f"{SEARCH_ITERATIONS} 次迭代。")
    baseline = evaluate(instance, {}, ()).order_distance
    print(f"原布局拣选距离 {baseline:.2f}。")
    print("| 最大搬移比例 | 搬移次数上限 | 实际搬移次数 | 拣选距离 | 搬移距离 | "
          "综合距离 | 第一阶段迭代数 |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: |")
    for percent in MOVE_PERCENTAGES:
        move_limit = ceil(len(instance.locations) * percent / 100)
        result = solve(instance, "AlnsVnd", seconds=SEARCH_SECONDS,
                       move_limit=move_limit, max_iterations=SEARCH_ITERATIONS)
        final = result.final
        moving = final.task_distance + final.link_distance
        total = final.objective(joint=True)
        print(f"| {percent}% | {move_limit} | {len(final.moves)} | "
              f"{final.order_distance:.2f} | {moving:.2f} | {total:.2f} | "
              f"{result.iterations} |")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
    main()
