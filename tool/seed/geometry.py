"""Pure-Python planar geometry helpers for the catalog seed (WGS 84 lon/lat degrees).

Used by the build script and the offline validator; no third-party geometry library.
Areas and lengths are approximated with an equirectangular projection, which is accurate
to well under 1 % at the scale of one city.
"""

import math
from collections.abc import Sequence

type Position = tuple[float, float]  # (lon, lat)
type Ring = list[Position]
type Polygon = list[Ring]  # exterior ring first, then holes
type MultiPolygon = list[Polygon]

_METERS_PER_DEGREE_LAT = 110_574.0
_METERS_PER_DEGREE_LON_AT_EQUATOR = 111_320.0


def meters_per_degree(lat: float) -> tuple[float, float]:
    """Return (meters per degree of longitude, meters per degree of latitude) at ``lat``."""
    return _METERS_PER_DEGREE_LON_AT_EQUATOR * math.cos(math.radians(lat)), _METERS_PER_DEGREE_LAT


def ring_signed_area(ring: Sequence[Position]) -> float:
    """Shoelace area in square degrees; positive for counter-clockwise rings."""
    total = 0.0
    for (x1, y1), (x2, y2) in zip(ring, ring[1:], strict=False):
        total += x1 * y2 - x2 * y1
    return total / 2.0


def multipolygon_area_m2(multipolygon: MultiPolygon, lat: float) -> float:
    """Area in square meters (holes subtracted)."""
    mx, my = meters_per_degree(lat)
    area = 0.0
    for polygon in multipolygon:
        for index, ring in enumerate(polygon):
            ring_area = abs(ring_signed_area(ring))
            area += ring_area if index == 0 else -ring_area
    return area * mx * my


def bounds(multipolygon: MultiPolygon) -> tuple[float, float, float, float]:
    """Return (min_lon, min_lat, max_lon, max_lat)."""
    xs = [x for polygon in multipolygon for ring in polygon for x, _ in ring]
    ys = [y for polygon in multipolygon for ring in polygon for _, y in ring]
    return min(xs), min(ys), max(xs), max(ys)


def _edges(multipolygon: MultiPolygon) -> list[tuple[float, float, float, float]]:
    return [
        (x1, y1, x2, y2)
        for polygon in multipolygon
        for ring in polygon
        for (x1, y1), (x2, y2) in zip(ring, ring[1:], strict=False)
    ]


def contains(multipolygon: MultiPolygon, point: Position) -> bool:
    """Even-odd point-in-polygon test; holes and several parts are handled by the rule."""
    px, py = point
    inside = False
    for x1, y1, x2, y2 in _edges(multipolygon):
        if (y1 > py) != (y2 > py):
            x_cross = x1 + (py - y1) * (x2 - x1) / (y2 - y1)
            if px < x_cross:
                inside = not inside
    return inside


class Scanline:
    """Horizontal scanlines over one shape: for each row, the x intervals inside the shape."""

    def __init__(self, multipolygon: MultiPolygon, min_lat: float, step: float, rows: int) -> None:
        self.rows: list[list[tuple[float, float]]] = [[] for _ in range(rows)]
        crossings: list[list[float]] = [[] for _ in range(rows)]
        for x1, y1, x2, y2 in _edges(multipolygon):
            if y1 == y2:
                continue
            low, high = min(y1, y2), max(y1, y2)
            first = max(0, math.ceil((low - min_lat) / step - 0.5))
            last = min(rows - 1, math.floor((high - min_lat) / step - 0.5))
            for row in range(first, last + 1):
                y = min_lat + (row + 0.5) * step
                if low <= y < high:
                    crossings[row].append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
        for row, xs in enumerate(crossings):
            xs.sort()
            self.rows[row] = [(xs[i], xs[i + 1]) for i in range(0, len(xs) - 1, 2)]


def _intersection_length(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> float:
    total = 0.0
    i = j = 0
    while i < len(a) and j < len(b):
        start = max(a[i][0], b[j][0])
        end = min(a[i][1], b[j][1])
        if end > start:
            total += end - start
        if a[i][1] < b[j][1]:
            i += 1
        else:
            j += 1
    return total


def _union(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
    merged: list[tuple[float, float]] = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _length(intervals: list[tuple[float, float]]) -> float:
    return sum(end - start for start, end in intervals)


def scan_grid(
    shapes: Sequence[MultiPolygon], step: float
) -> tuple[float, float, int, list[Scanline]]:
    """Build scanlines for several shapes on one shared grid; returns (min_lat, mid_lat, rows, …)."""
    min_lat = min(bounds(shape)[1] for shape in shapes)
    max_lat = max(bounds(shape)[3] for shape in shapes)
    rows = max(1, math.ceil((max_lat - min_lat) / step))
    return (
        min_lat,
        (min_lat + max_lat) / 2.0,
        rows,
        [Scanline(shape, min_lat, step, rows) for shape in shapes],
    )


def overlap_area_m2(a: Scanline, b: Scanline, step: float, lat: float) -> float:
    """Area shared by two shapes scanned on the same grid, in square meters."""
    mx, my = meters_per_degree(lat)
    degrees = sum(_intersection_length(ra, rb) for ra, rb in zip(a.rows, b.rows, strict=True))
    return degrees * step * mx * my


def uncovered_area_m2(outer: Scanline, parts: Sequence[Scanline], step: float, lat: float) -> float:
    """Area of ``outer`` not covered by any of ``parts``, in square meters."""
    mx, my = meters_per_degree(lat)
    degrees = 0.0
    for row, outer_row in enumerate(outer.rows):
        covered = _union([interval for part in parts for interval in part.rows[row]])
        degrees += _length(outer_row) - _intersection_length(outer_row, covered)
    return degrees * step * mx * my


def interior_point(multipolygon: MultiPolygon) -> Position:
    """A point inside the shape: the middle of the widest inside interval near the centre row."""
    min_lon, min_lat, max_lon, max_lat = bounds(multipolygon)
    if max_lon <= min_lon or max_lat <= min_lat:
        raise ValueError("shape has zero extent, so it has no interior point")
    rows = 64
    step = (max_lat - min_lat) / rows
    scan = Scanline(multipolygon, min_lat, step, rows)
    best: tuple[float, Position] | None = None
    for row, intervals in enumerate(scan.rows):
        y = min_lat + (row + 0.5) * step
        centrality = 1.0 - abs(row + 0.5 - rows / 2) / (rows / 2)
        for start, end in intervals:
            score = (end - start) * (0.5 + centrality)
            if best is None or score > best[0]:
                best = (score, ((start + end) / 2.0, y))
    if best is None:
        raise ValueError("shape has no interior")
    return best[1]


def _perpendicular_distance(point: Position, start: Position, end: Position) -> float:
    (px, py), (x1, y1), (x2, y2) = point, start, end
    dx, dy = x2 - x1, y2 - y1
    if dx == 0 and dy == 0:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def douglas_peucker(points: Sequence[Position], tolerance: float) -> list[Position]:
    """Douglas-Peucker simplification of an open polyline; endpoints are always kept."""
    if len(points) < 3:
        return list(points)
    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        first, last = stack.pop()
        farthest, distance = -1, tolerance
        for index in range(first + 1, last):
            d = _perpendicular_distance(points[index], points[first], points[last])
            if d > distance:
                farthest, distance = index, d
        if farthest != -1:
            keep[farthest] = True
            stack.append((first, farthest))
            stack.append((farthest, last))
    return [point for point, kept in zip(points, keep, strict=True) if kept]


def perimeter_m(multipolygon: MultiPolygon, lat: float) -> float:
    """Length of every ring of the shape, in meters."""
    mx, my = meters_per_degree(lat)
    return sum(
        math.hypot((x2 - x1) * mx, (y2 - y1) * my) for x1, y1, x2, y2 in _edges(multipolygon)
    )


def _segments_cross(
    a: tuple[float, float, float, float], b: tuple[float, float, float, float]
) -> bool:
    def orientation(px: float, py: float, qx: float, qy: float, rx: float, ry: float) -> float:
        return (qx - px) * (ry - py) - (qy - py) * (rx - px)

    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    d1 = orientation(bx1, by1, bx2, by2, ax1, ay1)
    d2 = orientation(bx1, by1, bx2, by2, ax2, ay2)
    d3 = orientation(ax1, ay1, ax2, ay2, bx1, by1)
    d4 = orientation(ax1, ay1, ax2, ay2, bx2, by2)
    if ((d1 > 0) != (d2 > 0)) and d1 != 0 and d2 != 0:
        if ((d3 > 0) != (d4 > 0)) and d3 != 0 and d4 != 0:
            return True

    def on_segment(px: float, py: float, s: tuple[float, float, float, float]) -> bool:
        return min(s[0], s[2]) <= px <= max(s[0], s[2]) and min(s[1], s[3]) <= py <= max(s[1], s[3])

    return (
        (d1 == 0 and on_segment(ax1, ay1, b))
        or (d2 == 0 and on_segment(ax2, ay2, b))
        or (d3 == 0 and on_segment(bx1, by1, a))
        or (d4 == 0 and on_segment(bx2, by2, a))
    )


def ring_self_intersects(ring: Sequence[Position]) -> bool:
    """True when two non-adjacent edges of a closed ring touch or cross (sweep over x)."""
    edges = [(x1, y1, x2, y2) for (x1, y1), (x2, y2) in zip(ring, ring[1:], strict=False)]
    count = len(edges)
    order = sorted(range(count), key=lambda index: min(edges[index][0], edges[index][2]))
    active: list[int] = []
    for index in order:
        edge = edges[index]
        min_x = min(edge[0], edge[2])
        active = [other for other in active if max(edges[other][0], edges[other][2]) >= min_x]
        for other in active:
            gap = abs(index - other)
            if gap == 1 or gap == count - 1:
                continue
            candidate = edges[other]
            if max(edge[1], edge[3]) < min(candidate[1], candidate[3]):
                continue
            if max(candidate[1], candidate[3]) < min(edge[1], edge[3]):
                continue
            if _segments_cross(edge, candidate):
                return True
        active.append(index)
    return False


def _transpose(multipolygon: MultiPolygon) -> MultiPolygon:
    return [[[(y, x) for x, y in ring] for ring in polygon] for polygon in multipolygon]


type GapPairs = dict[tuple[int, int], float]


def _gap_pairs_one_direction(
    shapes: Sequence[MultiPolygon], step: float, strip_max_width: float
) -> tuple[GapPairs, GapPairs]:
    """Gap length x step per pair of shapes, scanning rows of constant ``y``.

    A gap is a row segment covered by no shape between two covered blocks. It is a strip when
    it lies between two different shapes and is at most ``strip_max_width`` wide; otherwise it
    is enclosed when no chain of overlapping segments in neighbouring rows reaches the outside.
    Neighbouring segments connect with a slack of two rows so thin diagonal channels to the
    outside are not mistaken for enclosed areas. Returns (enclosed, strips).
    """
    _, _, rows, scans = scan_grid(shapes, step)
    # Each segment: (start, end, left owner, right owner); owner -1 means the outside.
    row_segments: list[list[tuple[float, float, int, int]]] = []
    for row in range(rows):
        intervals = sorted(
            (start, end, owner) for owner, scan in enumerate(scans) for start, end in scan.rows[row]
        )
        blocks: list[tuple[float, float, int, int]] = []
        for start, end, owner in intervals:
            if blocks and start <= blocks[-1][1]:
                if end > blocks[-1][1]:
                    blocks[-1] = (blocks[-1][0], end, blocks[-1][2], owner)
            else:
                blocks.append((start, end, owner, owner))
        segments: list[tuple[float, float, int, int]] = []
        previous_end, previous_owner = -math.inf, -1
        for start, end, left_owner, right_owner in blocks:
            segments.append((previous_end, start, previous_owner, left_owner))
            previous_end, previous_owner = end, right_owner
        segments.append((previous_end, math.inf, previous_owner, -1))
        row_segments.append(segments)

    slack = 2 * step
    outside = [[False] * len(segments) for segments in row_segments]
    pending: list[tuple[int, int]] = []
    for row, segments in enumerate(row_segments):
        for index, (start, end, _, _) in enumerate(segments):
            if math.isinf(start) or math.isinf(end) or row in (0, rows - 1):
                outside[row][index] = True
                pending.append((row, index))
    while pending:
        row, index = pending.pop()
        start, end = row_segments[row][index][:2]
        for neighbour in (row - 1, row + 1):
            if not 0 <= neighbour < rows:
                continue
            for other, (other_start, other_end, _, _) in enumerate(row_segments[neighbour]):
                if outside[neighbour][other]:
                    continue
                if max(start, other_start) < min(end, other_end) + slack:
                    outside[neighbour][other] = True
                    pending.append((neighbour, other))

    enclosed: GapPairs = {}
    strips: GapPairs = {}
    for row, segments in enumerate(row_segments):
        for index, (start, end, left, right) in enumerate(segments):
            if math.isinf(start) or math.isinf(end):
                continue
            key = (min(left, right), max(left, right))
            if left != right and end - start <= strip_max_width:
                strips[key] = strips.get(key, 0.0) + (end - start) * step
            elif not outside[row][index]:
                enclosed[key] = enclosed.get(key, 0.0) + (end - start) * step
    return enclosed, strips


def gap_areas_m2(shapes: Sequence[MultiPolygon], step: float, strip_max_width: float) -> GapPairs:
    """Area left between shapes, per pair of shape indexes, in square meters.

    Counts areas enclosed by the shapes but covered by none, plus strips at most
    ``strip_max_width`` degrees wide between two different shapes. Rows and columns are both
    scanned: a strip shows its width only across it, so the direction with more strip area is
    used; scan artifacts only ever add enclosed area, so the direction with less is used.
    """
    lat = (min(bounds(s)[1] for s in shapes) + max(bounds(s)[3] for s in shapes)) / 2.0
    mx, my = meters_per_degree(lat)
    row_enclosed, row_strips = _gap_pairs_one_direction(shapes, step, strip_max_width)
    column_enclosed, column_strips = _gap_pairs_one_direction(
        [_transpose(s) for s in shapes], step, strip_max_width
    )
    enclosed = min(row_enclosed, column_enclosed, key=lambda pairs: sum(pairs.values()))
    strips = max(row_strips, column_strips, key=lambda pairs: sum(pairs.values()))
    combined: GapPairs = {}
    for pairs in (enclosed, strips):
        for pair, area in pairs.items():
            combined[pair] = combined.get(pair, 0.0) + area * mx * my
    return combined
