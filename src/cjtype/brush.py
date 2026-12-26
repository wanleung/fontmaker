"""Turn brush-stroke skeletons into closed, filled Bézier contours.

This is an authoring aid for the starter library: it is run once when a form is
created, and the result is ordinary editable contour data in the UFO. Nothing in
the font depends on the skeleton afterwards.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

Point = tuple[float, float]


@dataclass(frozen=True)
class Stroke:
    """A centreline (2 = line, 3 = quadratic, 4 = cubic control points) and widths.

    widths holds 2 values (start, end) or 3 (start, middle, end), interpolated
    linearly along the stroke parameter.
    """

    points: tuple[Point, ...]
    widths: tuple[float, ...]


def _bezier(pts, t):
    pts = list(pts)
    while len(pts) > 1:
        pts = [((1 - t) * a[0] + t * b[0], (1 - t) * a[1] + t * b[1]) for a, b in zip(pts, pts[1:])]
    return pts[0]


def _tangent(pts, t):
    n = len(pts) - 1
    d = [(n * (b[0] - a[0]), n * (b[1] - a[1])) for a, b in zip(pts, pts[1:])]
    dx, dy = _bezier(d, t) if len(d) > 1 else d[0]
    length = math.hypot(dx, dy)
    if length == 0:
        raise ValueError(f"Degenerate stroke centreline {pts}")
    return dx / length, dy / length


def _width(widths, t):
    if len(widths) == 2:
        return widths[0] + (widths[1] - widths[0]) * t
    if t <= 0.5:
        return widths[0] + (widths[1] - widths[0]) * t * 2
    return widths[1] + (widths[2] - widths[1]) * (t - 0.5) * 2


def _signed_area(ring):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1])) / 2


def _r(p):
    return (round(p[0]), round(p[1]))


def _smooth(pen, pts):
    """Draw a Catmull-Rom spline through pts as cubic curves (lines if only 2 points)."""
    if len(pts) == 2:
        pen.lineTo(_r(pts[1]))
        return
    ext = [pts[0], *pts, pts[-1]]
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        pen.curveTo(_r(c1), _r(c2), _r(p2))


def draw_stroke(pen, stroke: Stroke, samples: int = 9) -> None:
    """Draw one closed counter-clockwise contour (PostScript/UFO direction)."""
    straight = len(stroke.points) == 2 and len(stroke.widths) == 2
    n = 2 if straight else samples
    left, right = [], []
    for i in range(n):
        t = i / (n - 1)
        x, y = _bezier(stroke.points, t)
        tx, ty = _tangent(stroke.points, t)
        half = _width(stroke.widths, t) / 2
        left.append((x - ty * half, y + tx * half))
        right.append((x + ty * half, y - tx * half))
    if _signed_area(left + right[::-1]) < 0:
        left, right = right, left
    pen.moveTo(_r(left[0]))
    _smooth(pen, left)
    pen.lineTo(_r(right[-1]))
    _smooth(pen, right[::-1])
    pen.closePath()


def draw_rect(pen, x0, y0, x1, y1, counter: bool = False) -> None:
    """Rectangle contour; counter=True draws it clockwise to cut a hole."""
    pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    if counter:
        pts.reverse()
    pen.moveTo(pts[0])
    for p in pts[1:]:
        pen.lineTo(p)
    pen.closePath()
