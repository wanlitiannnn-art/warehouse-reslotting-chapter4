"""Produce the book's figures and comparison data from completed runs."""

from __future__ import annotations

from collections import Counter
import csv
from dataclasses import dataclass
from itertools import accumulate
import json
from pathlib import Path
import re
from tempfile import mkdtemp

import matplotlib

matplotlib.use("Agg")
from matplotlib import font_manager, pyplot as plt
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.ticker import PercentFormatter

from reslotting.experiments import MONTHS, ROOT, project_path
from reslotting.instance import DEPOT, REPLENISHMENT, Instance, Location, Point
from reslotting.search import evaluate
from visualizer import shortest_path


@dataclass(frozen=True)
class MonthlyResult:
    """Associate one summary row with its source run and route files."""

    source: Path
    original: float
    picking: float
    moving: float
    total: float

    def order_paths(self, month: str, phase: str) -> Path:
        """Locate the exported order routes for the given month and phase."""
        return self.source.parent / "orderPaths" / f"{month}_{phase}.txt"


@dataclass(frozen=True)
class OrderRoute:
    """A recorded sequence of stops and its distance."""

    kind: str
    stops: tuple[str, ...]
    distance: float


def _read_results(
    runs: Path, data: Path, seconds: float,
) -> tuple[dict[str, MonthlyResult], dict[str, MonthlyResult]]:
    independent: dict[str, MonthlyResult] = {}
    continuous: dict[str, MonthlyResult] = {}
    settings_files = sorted(
        runs.glob("*/settings.txt"),
        key=lambda path: (path.stat().st_mtime_ns, path),
        reverse=True,
    )
    for settings_file in settings_files:
        settings = dict(
            line.split("=", 1)
            for line in settings_file.read_text(encoding="utf-8").splitlines()
            if "=" in line
        )
        mode = settings.get("mode")
        recorded_data = settings.get("data_root")
        if (
            mode not in {"case-study", "multi-cycle"}
            or not recorded_data
            or (ROOT / recorded_data).resolve() != data
            or float(settings.get("ALNS_seconds", "0")) != seconds
            or float(settings.get("move_ratio", "0")) != 0.3
        ):
            continue
        source = settings_file.with_name("result.csv")
        if not source.is_file():
            continue
        with source.open(encoding="utf-8", newline="") as stream:
            rows = {
                row["inst"]: MonthlyResult(
                    source, float(row["OrderDist0"]), float(row["orderDist"]),
                    float(row["adjustDist2"]), float(row["totalDist"]),
                )
                for row in csv.DictReader(stream)
                if row["inst"] in MONTHS and row["algo"] == "AlnsVnd"
            }
        if mode == "case-study":
            for month, result in rows.items():
                if all(result.order_paths(month, phase).is_file()
                       for phase in ("initial", "final")):
                    independent.setdefault(month, result)
        elif not continuous and set(rows) == set(MONTHS):
            continuous = rows
    if set(independent) != set(MONTHS) or set(continuous) != set(MONTHS):
        missing = ", ".join(m for m in MONTHS if m not in independent)
        raise ValueError(
            "需要同一套数据的完整六期结果。"
            f"独立重排缺少 {missing or '无'}；"
            f"连续重排完整批次 {'已找到' if continuous else '未找到'}。"
        )
    first = MONTHS[0]
    if independent[first].original != continuous[first].original:
        raise ValueError("两种策略的首期原始距离不一致。")
    return independent, continuous


def _read_orders(path: Path) -> list[OrderRoute]:
    orders = []
    for line in path.read_text(encoding="utf-8").splitlines():
        kind, start, *stops, end, distance = line.strip("[]").split(", ")
        if (start, end) != ("start", "end"):
            raise ValueError(f"Invalid order endpoints in {path}")
        if kind not in {"pick", "replenish"}:
            raise ValueError(f"Invalid order route in {path}")
        orders.append(OrderRoute(kind, tuple(stops), float(distance)))
    return orders


def _save(fig: Figure, target: Path) -> None:
    fig.savefig(target, dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def _warehouse_background(
    ax: Axes,
    forward: list[Point],
    depot: Point,
    center: Point,
) -> None:
    ax.scatter(*zip(*forward), s=4, color="#a2bda0", label="动态拣选区")
    ax.scatter(*depot, s=47, color="#1e6754", marker="s", zorder=5,
               label="Depot")
    ax.scatter(*center, s=47, color="#317eb1", marker="^", zorder=5,
               label="补货中心")
    ax.set_aspect("equal")
    ax.set_axis_off()


def _heatmaps(
    target: Path,
    titles: tuple[str, ...],
    orders: tuple[list[OrderRoute], ...],
    reserve: dict[str, Point],
    forward: list[Point],
    depot: Point,
    center: Point,
) -> None:
    positions = sorted(set(reserve.values()))
    frequencies = []
    for phase in orders:
        visits = Counter(
            reserve[stop] for order in phase for stop in order.stops
            if stop in reserve
        )
        frequencies.append([visits[point] for point in positions])
    scale = max(1, max(max(values) for values in frequencies))
    fig, axes = plt.subplots(
        1, len(orders), figsize=(6.6 * len(orders), 5.8),
        sharex=True, sharey=True, squeeze=False, constrained_layout=True,
    )
    for ax, title, values in zip(axes[0], titles, frequencies):
        _warehouse_background(ax, forward, depot, center)
        scatter = ax.scatter(*zip(*positions), c=values, s=13, cmap="Reds",
                             vmin=0, vmax=scale, zorder=3,
                             edgecolors="#cab9b9", linewidths=0.2)
        ax.set_title(title)
    axes[0, 0].invert_yaxis()
    axes[0, 0].legend(loc="lower left", fontsize=9)
    fig.colorbar(scatter, ax=list(axes[0]), shrink=0.76,
                 label="访问次数（同一拣选点的各层合计）")
    _save(fig, target)


def _january_cost(target: Path, january: MonthlyResult) -> None:
    pick = 100 * january.picking / january.original
    move = 100 * january.moving / january.original
    saved = 100 * (1 - january.total / january.original)
    fig, ax = plt.subplots(figsize=(8, 2.8), constrained_layout=True)
    ax.barh([0, 1], [100, pick], height=0.5, color="#34789b")
    ax.barh(1, move, left=pick, height=0.5, color="#d18b44")
    ax.text(50, 0, "拣选 100.0", ha="center", va="center", color="white")
    ax.text(pick / 2, 1, f"拣选 {pick:.1f}", ha="center", va="center",
            color="white")
    ax.text(pick + move / 2, 1, f"{move:.1f}", ha="center", va="center")
    ax.text(pick + move + 2, 1, f"净节省 {saved:.1f}", va="center")
    ax.set_yticks([0, 1])
    ax.set_yticklabels(["原布局", "重排后"])
    ax.set_xlim(0, max(110, pick + move + 21))
    ax.set_xlabel("相对距离（原布局拣选距离为 100）")
    ax.set_title("1 月拣选收益与搬移投入")
    ax.invert_yaxis()
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend([ax.patches[0], ax.patches[2]], ["拣选距离", "搬移距离"],
              loc="lower center", bbox_to_anchor=(0.5, -0.52), ncol=2)
    _save(fig, target)


def _illustrative_order(
    before: list[OrderRoute], after: list[OrderRoute],
) -> tuple[int, OrderRoute, OrderRoute]:
    if len(before) != len(after) or any(
        a.kind != b.kind for a, b in zip(before, after)
    ):
        raise ValueError("Before and after order exports do not align.")
    candidates = sorted(
        (1 - b.distance / a.distance, index)
        for index, (a, b) in enumerate(zip(before, after))
        if a.kind == "pick" and 6 <= len(a.stops) <= 10
        and a.distance > b.distance
    )
    if not candidates:
        raise ValueError("No qualifying outbound order for Figure 4-18.")
    _, index = candidates[len(candidates) // 2]
    return index + 1, before[index], after[index]


def _route_comparison(
    target: Path,
    before: OrderRoute,
    after: OrderRoute,
    instance: Instance,
    reserve: dict[str, Point],
    forward: list[Point],
) -> None:
    nodes = {node.code: node for node in instance.nodes}
    fig, axes = plt.subplots(1, 2, figsize=(12, 5.5), sharex=True,
                             sharey=True, constrained_layout=True)
    footprints = sorted(set(reserve.values()))
    for ax, title, order in zip(axes, ("重排前", "重排后"), (before, after)):
        _warehouse_background(ax, forward, instance.nodes[DEPOT].point,
                              instance.nodes[REPLENISHMENT].point)
        ax.scatter(*zip(*footprints), color="#c9c7be", s=6,
                   label="轻型货架区拣选点")
        waypoints = ("depot", *order.stops, "depot")
        for index, (start, end) in enumerate(zip(waypoints, waypoints[1:])):
            points = shortest_path(nodes[start], nodes[end])
            ax.plot(
                *zip(*points), color="#b63136", linestyle="--", linewidth=2,
                label="订单步行路线" if index == 0 else None, zorder=4,
            )
        ax.scatter(*zip(*(reserve[stop] for stop in order.stops)),
                   color="#194b88", s=30, label="订单访问库位", zorder=6)
        ax.set_title(f"{title}　距离 {order.distance:.2f}")
    axes[0].invert_yaxis()
    axes[0].legend(loc="lower left", fontsize=8)
    _save(fig, target)


def _cumulative_plot(
    target: Path,
    independent: dict[str, MonthlyResult],
    continuous: dict[str, MonthlyResult],
) -> dict[str, list[float]]:
    baseline = list(accumulate(independent[m].original for m in MONTHS))
    rates = {}
    strategies = (("各期独立重排", independent), ("连续多期重排", continuous))
    for label, rows in strategies:
        totals = accumulate(rows[month].total for month in MONTHS)
        rates[label] = [
            100 * (1 - value / start) for value, start in zip(totals, baseline)
        ]
    fig, ax = plt.subplots(figsize=(7.2, 4.2), constrained_layout=True)
    months = range(1, len(MONTHS) + 1)
    colors = ("#346d9a", "#ae4b35")
    markers = ("o", "s")
    for (label, values), color, marker in zip(rates.items(), colors, markers):
        ax.plot(months, values, marker=marker, color=color, label=label,
                markevery=slice(1, None) if marker == "s" else None)
        ax.annotate(f"{values[-1]:.2f}%", (len(MONTHS), values[-1]),
                    xytext=(7, 0), textcoords="offset points", va="center")
    ax.plot(1, rates["连续多期重排"][0], marker="s", markersize=9,
            markerfacecolor="none", markeredgecolor=colors[1], linestyle="none")
    ax.set_xticks(list(months))
    ax.set_xticklabels([f"{month} 月" for month in months])
    ax.set_xlim(0.8, 6.65)
    ax.set_ylabel("累计综合距离降幅")
    ax.yaxis.set_major_formatter(PercentFormatter(100, decimals=0))
    ax.grid(axis="y", alpha=0.32)
    ax.legend(loc="upper left")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    _save(fig, target)
    return rates


def _write_monthly_table(
    target: Path, independent: dict[str, MonthlyResult],
) -> None:
    with target.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("规划周期", "拣选距离降幅", "综合距离降幅"))
        for month in MONTHS:
            result = independent[month]
            writer.writerow((
                f"{month[:4]} 年 {int(month[4:])} 月",
                f"{1 - result.picking / result.original:.1%}",
                f"{1 - result.total / result.original:.1%}",
            ))


def _replay_first_period(
    data: Path, plan: Path, independent: dict[str, MonthlyResult],
) -> dict[str, float]:
    """Measure picking savings in the second, fourth and sixth periods."""
    history = []
    for unit in re.findall(r"\[([^\[\]]+)\]", plan.read_text(encoding="utf-8")):
        path = tuple(unit.split(", "))
        ring = path[0] == path[-1]
        history.append((path[:-1] if ring else path, ring))

    rates = {}
    for month in MONTHS[1::2]:
        instance = Instance.load(
            data / "loc/location.json", data / "stock" / f"{month}.json",
            data / "pickDetail" / f"{month}.json", simulated=False,
            history=history,
        )
        distance = evaluate(instance, {}, ()).order_distance
        rates[month] = 100 * (1 - distance / independent[month].original)
    return rates


def generate_book_figures(
    data: Path, runs: Path, target: Path, seconds: float,
) -> Path:
    """Generate Figures 4-10 and 4-16 through 4-19 and Table 4-12."""
    independent, continuous = _read_results(runs, data, seconds)
    first = MONTHS[0]
    separate_first = independent[first].source
    shared_first = continuous[first]
    independent[first] = shared_first
    plan = shared_first.source.parent / "sols" / f"{first}-AlnsVnd.txt"
    fixed_plan_rates = _replay_first_period(data, plan, independent)
    installed = {entry.name for entry in font_manager.fontManager.ttflist}
    fonts = ("PingFang SC", "Songti SC", "Noto Sans CJK SC", "Microsoft YaHei",
             "Arial Unicode MS", "DejaVu Sans")
    plt.rcParams["font.sans-serif"] = [
        font for font in fonts if font in installed
    ]
    plt.rcParams["axes.unicode_minus"] = False
    month = "202504"
    layout = data / "loc/location.json"
    locations = [Location.from_json(row)
                 for row in json.loads(layout.read_text(encoding="utf-8"))]
    reserve = {loc.code: loc.point for loc in locations if loc.zone == "A"}
    forward = sorted({loc.point for loc in locations if loc.zone == "B"})
    instance = Instance.load(
        layout, data / "stock" / f"{month}.json",
        data / "pickDetail" / f"{month}.json", simulated=False,
    )
    before = _read_orders(independent[month].order_paths(month, "initial"))
    after = _read_orders(independent[month].order_paths(month, "final"))
    june = _read_orders(independent["202506"].order_paths("202506", "initial"))
    order_number, example_before, example_after = _illustrative_order(
        before, after
    )
    target.mkdir(parents=True, exist_ok=True)
    output = Path(mkdtemp(prefix="figures-", dir=target)).resolve()
    depot = instance.nodes[DEPOT].point
    center = instance.nodes[REPLENISHMENT].point
    _heatmaps(output / "fig-4-10.png", ("6 月重排前",), (june,),
              reserve, forward, depot, center)
    _january_cost(output / "fig-4-16.png", shared_first)
    _heatmaps(output / "fig-4-17.png", ("4 月重排前", "4 月重排后"),
              (before, after), reserve, forward, depot, center)
    _route_comparison(output / "fig-4-18.png", example_before, example_after,
                      instance, reserve, forward)
    cumulative = _cumulative_plot(
        output / "fig-4-19.png", independent, continuous
    )
    _write_monthly_table(output / "table-4-12.csv", independent)
    metadata = {
        "data_root": project_path(data),
        "first_stage_seconds": seconds,
        "independent_csv": {
            m: project_path(independent[m].source) for m in MONTHS
        },
        "continuous_csv": project_path(shared_first.source),
        "shared_first_period": {
            "month": first,
            "plan": project_path(plan),
            "separate_independent_csv": project_path(separate_first),
        },
        "route_example": {
            "month": month,
            "order_line": order_number,
            "type": example_before.kind,
            "before": example_before.distance,
            "after": example_after.distance,
        },
        "common_baseline": sum(independent[m].original for m in MONTHS),
        "cumulative_reduction_percent": cumulative,
        "first_period_plan_replay_picking_reduction_percent": fixed_plan_rates,
    }
    (output / "sources.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return output
