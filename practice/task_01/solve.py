"""Evaluate the three possible layouts in Practice Task 1."""

PLANS = (
    ("保持原布局", 8, 2, (0,)),
    ("将 P 搬到 B", 4, 2, (0, 8, 4, 0)),
    ("交换 P 和 Q", 2, 8, (0, 2, 8, 2, 0)),
)


def show_comparison(p_visits: int, q_visits: int) -> None:
    """Print picking, relocation, and combined distances for each layout."""
    print(f"P 访问 {p_visits} 次，Q 访问 {q_visits} 次")
    print("| 方案 | 拣选距离 | 搬移距离 | 综合距离 |")
    print("| --- | ---: | ---: | ---: |")
    totals = []
    for name, p_position, q_position, relocation_route in PLANS:
        picking = 2 * (p_visits * p_position + q_visits * q_position)
        legs = zip(relocation_route, relocation_route[1:])
        moving = sum(abs(a - b) for a, b in legs)
        total = picking + moving
        totals.append((total, name))
        print(f"| {name} | {picking} | {moving} | {total} |")
    best_distance = min(total for total, _ in totals)
    best_plans = "、".join(
        name for total, name in totals if total == best_distance
    )
    print(f"综合距离最短的方案为{best_plans}，距离为 {best_distance}。")


def main() -> None:
    """Evaluate the original and revised order frequencies."""
    show_comparison(3, 2)
    print()
    show_comparison(4, 1)


if __name__ == "__main__":
    main()
