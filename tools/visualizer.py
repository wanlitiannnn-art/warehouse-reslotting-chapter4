"""Connect the walking segments drawn in the order route figure."""

from __future__ import annotations

from itertools import product

from reslotting.instance import Location, Point

PLOT_TOLERANCE = 0.01


def _rectilinear_segment(start: Point, end: Point) -> tuple[Point, ...]:
    if any(abs(a - b) < PLOT_TOLERANCE for a, b in zip(start, end)):
        return start, end
    return start, (end[0], start[1]), end


def _connected_path(waypoints: tuple[Point, ...]) -> tuple[Point, ...]:
    path = [waypoints[0]]
    for start, end in zip(waypoints, waypoints[1:]):
        for point in _rectilinear_segment(start, end)[1:]:
            if any(abs(a - b) > PLOT_TOLERANCE
                   for a, b in zip(path[-1], point)):
                path.append(point)
    return tuple(path)


def _walking_distance(path: tuple[Point, ...]) -> float:
    return sum(abs(start[0] - end[0]) + abs(start[1] - end[1])
               for start, end in zip(path, path[1:]))


def shortest_path(start: Location, end: Location) -> tuple[Point, ...]:
    """Return the shortest plotted path via the available aisle turns."""
    same_aisle = all(
        abs(a - b) < PLOT_TOLERANCE
        for first, second in zip(start.turns, end.turns)
        for a, b in zip(first, second)
    )
    if same_aisle:
        return _rectilinear_segment(start.point, end.point)
    candidates = (
        _connected_path((start.point, first, second, end.point))
        for first, second in product(start.turns, end.turns)
    )
    return min(candidates, key=_walking_distance)
