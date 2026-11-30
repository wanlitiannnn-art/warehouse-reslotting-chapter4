"""Run the chapter's monthly cases and small solver examples."""

from __future__ import annotations

import argparse
from collections.abc import Iterator, Sequence
import csv
from math import ceil, isfinite
import os
from pathlib import Path
import re
from tempfile import mkdtemp
from typing import Optional

from reslotting.exact import solve_exact
from reslotting.instance import Instance
from reslotting.routing import MAX_ROUTE_DISTANCE, MAX_UNIT_MOVES
from reslotting.search import SEED, SearchResult, Solution, solve

ROOT = Path(__file__).resolve().parents[2]
BOOK_DATA = ROOT / "data/book"
SIMULATE = ROOT / "data/simulate"
MONTHS = tuple(f"2025{month:02}" for month in range(1, 7))
SMOKE_PATH = "8/0.2/0.5/50/1.0/order_1.json"
SINGLE_PATH = r"\d+/0\.\d+/0\.\d+/\d+/\d+\.\d+/order_\d+\.json"
CSV_HEADER = (
    "inst", "algo", "OrderDist0", "pickingDist0", "replenishDist0",
    "maxAdjustNum", "iter", "timeCost1", "pickingDist", "replenishDist",
    "orderDist", "taskDist", "linkDist1", "adjustDist1", "rate1(%)",
    "timeCost2", "linkDist2", "adjustDist2", "rate2(%)", "timeCost",
    "adjustNum", "totalDist", "rate(%)",
)


def load_simulated(path: str, root: Path = SIMULATE) -> Instance:
    """Load a relative simulation path and its stock and location files."""
    if not re.fullmatch(SINGLE_PATH, path):
        raise ValueError(f"Expected a simulation path like {SMOKE_PATH}.")
    relative = Path(path)
    locations = root / relative.parts[0] / "location.json"
    stocks = root.joinpath(*relative.parts[:2], "stock.json")
    return Instance.load(locations, stocks, root / relative, simulated=True)


def project_path(path: Path) -> str:
    """Record paths within the project relative to its root."""
    path = path.resolve()
    if path.is_relative_to(ROOT):
        return path.relative_to(ROOT).as_posix()
    return str(path)


def _order_totals(
    instance: Instance, solution: Solution,
) -> tuple[float, float]:
    totals = [0.0, 0.0]
    for order, distance in zip(instance.orders, solution.distances):
        totals[order.replenish] += distance
    return totals[0], totals[1]


def _summary(
    name: str,
    variant: str,
    instance: Instance,
    result: SearchResult,
    limit: int,
) -> list[str]:
    initial, first, final = result.initial, result.first, result.final
    before = _order_totals(instance, initial)
    after = _order_totals(instance, final)
    adjust1 = first.task_distance + first.link_distance
    adjust2 = final.task_distance + final.link_distance
    total = final.order_distance + adjust2
    baseline = initial.order_distance
    rate1 = rate2 = rate = 0.0
    if baseline:
        rate1 = 100 * (1 - (first.order_distance + adjust1) / baseline)
        rate = 100 * (1 - total / baseline)
    if first.link_distance:
        rate2 = 100 * (1 - final.link_distance / first.link_distance)
    values = [
        name, variant, baseline, *before, limit, result.iterations,
        result.first_seconds, *after, final.order_distance,
        final.task_distance, first.link_distance, adjust1, rate1,
        result.second_seconds, final.link_distance, adjust2, rate2,
        result.first_seconds + result.second_seconds, len(final.moves),
        total, rate,
    ]
    return [f"{v:.2f}" if isinstance(v, float) else str(v) for v in values]


def _write_routes(
    path: Path, instance: Instance, solution: Solution,
) -> None:
    path.parent.mkdir(exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        for route in solution.routes:
            units = []
            for unit in route:
                codes = ", ".join(
                    instance.locations[idx].code for idx in unit.walk
                )
                units.append(f"[{codes}]")
            stream.write(f"[start, {', '.join(units)}, end]\n")


def _write_orders(
    path: Path, instance: Instance, solution: Solution,
) -> None:
    path.parent.mkdir(exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        for order, distance in zip(instance.orders, solution.distances):
            stops = instance.order_path(order, solution.moves)[1:-1]
            codes = ", ".join(instance.nodes[loc].code for loc in stops)
            kind = "replenish" if order.replenish else "pick"
            stream.write(f"[{kind}, start, {codes}, end, {distance:.2f}]\n")


def _solve_and_write(
    instance: Instance,
    name: str,
    variant: str,
    output: Path,
    args: argparse.Namespace,
) -> tuple[SearchResult, list[str]]:
    print(f"{name} / {variant}", flush=True)
    limit = ceil(len(instance.locations) * args.move_ratio)
    if variant == "Exact":
        result = solve_exact(instance, limit)
    else:
        result = solve(
            instance, variant, seconds=args.seconds, move_limit=limit,
            max_iterations=args.iterations,
        )
    path = output / "sols" / f"{name}-{variant}.txt"
    _write_routes(path, instance, result.final)
    return result, _summary(name, variant, instance, result, limit)


def _month_rows(
    months: Sequence[str], output: Path, args: argparse.Namespace,
) -> Iterator[list[str]]:
    history: list[tuple[tuple[str, ...], bool]] = []
    for month in months:
        instance = Instance.load(
            args.data_root / "loc/location.json",
            args.data_root / "stock" / f"{month}.json",
            args.data_root / "pickDetail" / f"{month}.json",
            simulated=False, history=history,
        )
        result, row = _solve_and_write(
            instance, month, "AlnsVnd", output, args
        )
        order_paths = output / "orderPaths"
        _write_orders(
            order_paths / f"{month}_initial.txt", instance, result.initial
        )
        _write_orders(
            order_paths / f"{month}_final.txt", instance, result.final
        )
        if args.mode == "multi-cycle":
            for route in result.final.routes:
                for unit in route:
                    path = tuple(
                        instance.locations[idx].code for idx in unit.path
                    )
                    history.append((path, unit.ring))
        yield row


def _simulation_rows(
    paths: Sequence[str], output: Path, args: argparse.Namespace,
) -> Iterator[list[str]]:
    variant = "Exact" if args.mode == "exact" else "AlnsVnd"
    for path in paths:
        instance = load_simulated(path, args.simulate_root)
        name = path.removesuffix(".json").replace("/", "_")
        _, row = _solve_and_write(instance, name, variant, output, args)
        yield row


def main(argv: Optional[Sequence[str]] = None) -> None:
    """Parse and run a solver experiment from the command line."""
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Other commands: book-figures, practice.",
    )
    parser.add_argument(
        "mode", nargs="?", choices=(
            "smoke", "case-study", "multi-cycle", "exact",
        ),
    )
    parser.add_argument(
        "selection", nargs="?", help="month or small instance path"
    )
    parser.add_argument(
        "--seconds", type=float, default=os.getenv("CHAPTER4_SECONDS")
    )
    parser.add_argument(
        "--move-ratio", type=float,
        default=os.getenv("CHAPTER4_MOVE_RATIO", "0.3"),
    )
    parser.add_argument("--output", type=Path, default=os.getenv(
        "CHAPTER4_OUTPUT", str(ROOT / "result/run"),
    ))
    parser.add_argument("--iterations", type=int, default=1_000_000)
    parser.add_argument(
        "--data-root", type=Path, default=BOOK_DATA,
        help="monthly input directory containing loc, stock, and pickDetail",
    )
    parser.add_argument("--simulate-root", type=Path, default=SIMULATE)
    args = parser.parse_args(argv)
    if args.mode is None:
        parser.print_help()
        return
    if args.seconds is None:
        args.seconds = 2 if args.mode == "smoke" else 600
    if not isfinite(args.seconds) or args.seconds <= 0 or args.iterations <= 0:
        parser.error("Expected positive --seconds and --iterations.")
    if not 0 < args.move_ratio <= 1:
        parser.error("Expected 0 < --move-ratio <= 1.")

    is_monthly = args.mode in {"case-study", "multi-cycle"}
    try:
        if is_monthly:
            if args.selection and args.selection not in MONTHS:
                raise ValueError("Expected a month between 202501 and 202506.")
            selections = MONTHS
            if args.selection and args.mode == "case-study":
                selections = (args.selection,)
            elif args.selection:
                selections = MONTHS[:MONTHS.index(args.selection) + 1]
        elif args.mode == "smoke":
            if args.selection is not None:
                raise ValueError("smoke takes no selection.")
            selections = (SMOKE_PATH,)
        else:
            path = args.selection if args.selection is not None else SMOKE_PATH
            if not re.fullmatch(SINGLE_PATH, path):
                raise ValueError(
                    f"Expected a simulation path like {SMOKE_PATH}."
                )
            selections = (path,)
        if not is_monthly:
            for path in selections:
                if not (args.simulate_root / path).is_file():
                    raise FileNotFoundError(
                        f"Missing {args.simulate_root / path}. "
                        "Check the small instance path and --simulate-root."
                    )
    except (ValueError, OSError) as error:
        parser.error(str(error))

    args.output.mkdir(parents=True, exist_ok=True)
    output = Path(mkdtemp(prefix=f"{args.mode}-", dir=args.output)).resolve()
    print(f"输出目录 {output}", flush=True)
    settings = {
        "mode": args.mode,
        "selection": args.selection or "null",
        "implementation": "Python",
        "max_unit_moves": MAX_UNIT_MOVES,
        "max_route_distance": MAX_ROUTE_DISTANCE,
        "move_ratio": args.move_ratio,
        "seed": SEED,
    }
    if is_monthly:
        settings["data_root"] = project_path(args.data_root)
    if args.mode != "exact":
        settings.update(
            ALNS_seconds=args.seconds, ALNS_max_iterations=args.iterations,
            RLS_seconds=60, RLS_max_iterations=200,
        )
    (output / "settings.txt").write_text(
        "".join(f"{name}={value}\n" for name, value in settings.items()),
        encoding="utf-8",
    )
    rows = (
        _month_rows(selections, output, args) if is_monthly
        else _simulation_rows(selections, output, args)
    )
    summary_path = output / "result.csv"
    with summary_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(CSV_HEADER)
        try:
            for row in rows:
                writer.writerow(row)
                stream.flush()
        except (ValueError, OSError) as error:
            parser.exit(1, f"求解失败：{error}\n")
    print(f"已完成 {output / 'result.csv'}")
