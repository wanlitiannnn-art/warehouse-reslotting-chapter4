"""Evaluate relocation routes with two possible starting points."""

DEPOT = 0
POSITIONS = {"A": 2, "B": 8, "C": 4, "D": 5}
MAX_ROUTE_DISTANCE = 24


def route_distance(route: tuple[int, ...]) -> int:
    """Return the total distance between consecutive positions."""
    return sum(abs(a - b) for a, b in zip(route, route[1:]))


def main() -> None:
    """Compare complete routes that execute ring p before ring q."""
    a, b, c, d = (POSITIONS[code] for code in ("A", "B", "C", "D"))
    ring_q = (c, d, c)
    print(f"搬移环 p 内部距离 {route_distance((a, b, a))}")
    print(f"搬移环 q 内部距离 {route_distance(ring_q)}")
    print("| 环 p 的起点 | 内部搬移距离之和 | 连接距离 | 完整路线距离 | 满足上限 |")
    print("| --- | ---: | ---: | ---: | --- |")
    for start, other in (("A", b), ("B", a)):
        position = POSITIONS[start]
        ring_p = (position, other, position)
        internal = route_distance(ring_p) + route_distance(ring_q)
        total = route_distance((DEPOT, *ring_p, *ring_q, DEPOT))
        feasible = "是" if total <= MAX_ROUTE_DISTANCE else "否"
        print(f"| {start} | {internal} | {total - internal} | {total} | "
              f"{feasible} |")


if __name__ == "__main__":
    main()
