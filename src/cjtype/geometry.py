"""Rectangles, box-to-slot transforms and layout splitting. No GUI or font I/O here."""
from __future__ import annotations

from fontTools.misc.transform import Transform

Rect = tuple[float, float, float, float]  # xMin, yMin, xMax, yMax (font units, y up)


def rect_width(r: Rect) -> float:
    return r[2] - r[0]


def rect_height(r: Rect) -> float:
    return r[3] - r[1]


def fit_transform(box: Rect, slot: Rect) -> Transform:
    """Affine transform mapping a form's placement box onto a layout slot."""
    bw, bh = rect_width(box), rect_height(box)
    if bw <= 0 or bh <= 0:
        raise ValueError(f"Placement box {box} has no area")
    sx = rect_width(slot) / bw
    sy = rect_height(slot) / bh
    return Transform(sx, 0, 0, sy, slot[0] - box[0] * sx, slot[1] - box[1] * sy)


def split(op: str, rect: Rect, share: float, overlap: float) -> tuple[Rect, Rect]:
    """Split a rect for ⿰ (left|right) or ⿱ (top/bottom).

    share is the fraction given to the first child; overlap is a fraction of the
    whole extent shared by both children (half taken from each side of the cut).
    """
    if not 0 < share < 1:
        raise ValueError(f"Split share must be between 0 and 1, got {share}")
    x0, y0, x1, y1 = rect
    if op == "⿰":
        cut = x0 + share * (x1 - x0)
        half = overlap * (x1 - x0) / 2
        return (x0, y0, cut + half, y1), (cut - half, y0, x1, y1)
    if op == "⿱":
        cut = y1 - share * (y1 - y0)
        half = overlap * (y1 - y0) / 2
        return (x0, cut - half, x1, y1), (x0, y0, x1, cut + half)
    raise ValueError(f"Unsupported layout {op!r}; stage 1 supports ⿰ and ⿱")


def transform_to_list(t: Transform) -> list[float]:
    return [round(v, 6) for v in tuple(t)]
