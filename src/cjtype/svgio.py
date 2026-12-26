"""SVG interchange for form outlines.

Import converts viewBox, nested groups and transforms into font units, fits the
artwork into the target placement box (uniform scale, centred), resolves the
fill rule and overlaps with skia-pathops, and yields closed, filled contours in
UFO direction. Stroked artwork is refused with an actionable error rather than
silently imported as hairlines.

Export writes one filled path in a viewBox equal to the placement box, so an
export → import round trip with the same box is the identity.
"""
from __future__ import annotations

import math
import re
from xml.etree import ElementTree as ET

import pathops
from fontTools.misc.transform import Transform
from fontTools.pens.recordingPen import RecordingPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.svgLib.path import parse_path

SVG_NS = "{http://www.w3.org/2000/svg}"
SHAPES = {"path", "rect", "circle", "ellipse", "polygon", "polyline", "line"}
CONTAINERS = {"svg", "g", "a", "switch"}
IGNORED = {"title", "desc", "metadata", "defs", "style", "namedview", "sodipodi:namedview"}
UNSUPPORTED = {
    "text": "text must be converted to outlines (Inkscape: Path ▸ Object to Path)",
    "image": "bitmap images cannot become outlines; trace or redraw them",
    "use": "<use> references are not expanded; unlink clones first (Inkscape: Edit ▸ Clone ▸ Unlink Clone)",
    "clipPath": "clipping is not applied; apply the clip to the paths first (Path ▸ Intersection)",
    "mask": "masks are not applied; flatten them into paths first",
    "pattern": "pattern fills are not supported",
    "filter": "filters are not supported",
}
NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


class SVGImportError(ValueError):
    pass


# ---------------------------------------------------------------- parsing helpers

def _tag(el) -> str:
    return el.tag.split("}", 1)[-1] if isinstance(el.tag, str) else ""


def _label(el) -> str:
    ident = el.get("id")
    return f"<{_tag(el)}{' id=' + repr(ident) if ident else ''}>"


def _style(el) -> dict[str, str]:
    out = {k: el.get(k) for k in ("fill", "stroke", "stroke-width", "fill-rule", "display",
                                  "visibility", "opacity", "fill-opacity") if el.get(k) is not None}
    for part in (el.get("style") or "").split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def parse_transform(text: str | None) -> Transform:
    t = Transform()
    if not text:
        return t
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", text):
        v = [float(x) for x in re.findall(NUMBER, args)]
        if name == "matrix" and len(v) == 6:
            m = Transform(*v)
        elif name == "translate":
            m = Transform().translate(v[0], v[1] if len(v) > 1 else 0)
        elif name == "scale":
            m = Transform().scale(v[0], v[1] if len(v) > 1 else v[0])
        elif name == "rotate":
            a = math.radians(v[0])
            if len(v) == 3:
                m = Transform().translate(v[1], v[2]).rotate(a).translate(-v[1], -v[2])
            else:
                m = Transform().rotate(a)
        elif name == "skewX":
            m = Transform().skew(math.radians(v[0]), 0)
        elif name == "skewY":
            m = Transform().skew(0, math.radians(v[0]))
        else:
            raise SVGImportError(f"Unsupported transform {name}({args})")
        t = t.transform(m)
    return t


def _length(value: str | None, default: float = 0.0) -> float:
    if value is None:
        return default
    m = re.match(NUMBER, value.strip())
    if not m:
        raise SVGImportError(f"Cannot read length {value!r}")
    if value.strip().endswith("%"):
        raise SVGImportError(f"Percentage lengths are not supported ({value!r})")
    return float(m.group(0))


class _ClosingPen:
    """Close every subpath: SVG fills open subpaths as if they were closed."""

    def __init__(self, pen):
        self.pen = pen
        self.open = False

    def moveTo(self, pt):
        self.pen.moveTo(pt)
        self.open = True

    def lineTo(self, pt):
        self.pen.lineTo(pt)

    def curveTo(self, *pts):
        self.pen.curveTo(*pts)

    def qCurveTo(self, *pts):
        self.pen.qCurveTo(*pts)

    def closePath(self):
        self.pen.closePath()
        self.open = False

    endPath = closePath


def _draw_shape(el, pen):
    tag = _tag(el)
    if tag == "path":
        parse_path(el.get("d", ""), pen)
        return
    if tag == "rect":
        x, y = _length(el.get("x")), _length(el.get("y"))
        w, h = _length(el.get("width")), _length(el.get("height"))
        if el.get("rx") or el.get("ry"):
            raise SVGImportError(f"{_label(el)}: rounded rectangles are not supported; convert to a path")
        if w <= 0 or h <= 0:
            return
        pen.moveTo((x, y))
        pen.lineTo((x + w, y))
        pen.lineTo((x + w, y + h))
        pen.lineTo((x, y + h))
        pen.closePath()
        return
    if tag in ("circle", "ellipse"):
        cx, cy = _length(el.get("cx")), _length(el.get("cy"))
        if tag == "circle":
            rx = ry = _length(el.get("r"))
        else:
            rx, ry = _length(el.get("rx")), _length(el.get("ry"))
        k = 0.5522847498
        pen.moveTo((cx + rx, cy))
        pen.curveTo((cx + rx, cy + k * ry), (cx + k * rx, cy + ry), (cx, cy + ry))
        pen.curveTo((cx - k * rx, cy + ry), (cx - rx, cy + k * ry), (cx - rx, cy))
        pen.curveTo((cx - rx, cy - k * ry), (cx - k * rx, cy - ry), (cx, cy - ry))
        pen.curveTo((cx + k * rx, cy - ry), (cx + rx, cy - k * ry), (cx + rx, cy))
        pen.closePath()
        return
    if tag in ("polygon", "polyline"):
        v = [float(n) for n in re.findall(NUMBER, el.get("points", ""))]
        pts = list(zip(v[0::2], v[1::2]))
        if len(pts) < 3:
            return
        pen.moveTo(pts[0])
        for p in pts[1:]:
            pen.lineTo(p)
        pen.closePath()
        return
    if tag == "line":
        raise SVGImportError(f"{_label(el)}: a <line> has no area; draw it as a filled shape")


# ---------------------------------------------------------------- import

def read_svg(text: str, box, ignore_strokes: bool = False) -> RecordingPen:
    """Parse SVG text into contours fitted to box = [xMin, yMin, xMax, yMax] (font units, y up)."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as err:
        raise SVGImportError(f"Not valid SVG/XML: {err}") from None
    if _tag(root) != "svg":
        raise SVGImportError("The document's root element is not <svg>")

    viewbox = root.get("viewBox")
    if viewbox:
        vx, vy, vw, vh = (float(n) for n in re.findall(NUMBER, viewbox))
    else:
        vx, vy = 0.0, 0.0
        vw, vh = _length(root.get("width"), 0), _length(root.get("height"), 0)
        if not vw or not vh:
            raise SVGImportError("The SVG has neither a viewBox nor width and height")
    if vw <= 0 or vh <= 0:
        raise SVGImportError(f"Invalid viewBox {viewbox!r}")

    # SVG user space (y down) → font units in box (y up), uniform fit, centred.
    x0, y0, x1, y1 = box
    scale = min((x1 - x0) / vw, (y1 - y0) / vh)
    ox = x0 + ((x1 - x0) - vw * scale) / 2
    oy = y1 - ((y1 - y0) - vh * scale) / 2
    to_font = Transform(scale, 0, 0, -scale, ox - vx * scale, oy + vy * scale)

    nonzero, evenodd = pathops.Path(), pathops.Path()
    evenodd.fillType = pathops.FillType.EVEN_ODD
    problems: list[str] = []
    count = 0

    def walk(el, ctm: Transform, inherited: dict):
        nonlocal count
        tag = _tag(el)
        style = {**inherited, **_style(el)}
        if style.get("display") == "none" or style.get("visibility") == "hidden":
            return
        if tag in UNSUPPORTED:
            problems.append(f"{_label(el)}: {UNSUPPORTED[tag]}")
            return
        if tag in IGNORED or (tag not in SHAPES and tag not in CONTAINERS):
            if tag not in IGNORED and tag:
                problems.append(f"{_label(el)}: unsupported element")
            return
        ctm = ctm.transform(parse_transform(el.get("transform"))) if tag != "svg" or el is not root else ctm
        if tag in CONTAINERS:
            for child in el:
                walk(child, ctm, style)
            return
        fill = style.get("fill", "black").lower()
        stroke = style.get("stroke", "none").lower()
        stroke_width = _length(style.get("stroke-width"), 1.0) if stroke != "none" else 0
        if stroke != "none" and stroke_width > 0 and not ignore_strokes:
            what = "is stroke-only" if fill == "none" else "has a stroke as well as a fill"
            problems.append(
                f"{_label(el)} {what} (stroke-width {stroke_width:g}). Fonts need filled outlines: "
                "convert strokes to paths first (Inkscape: Path ▸ Stroke to Path; Illustrator: "
                "Object ▸ Path ▸ Outline Stroke)" + ("" if fill == "none" else ", or pass --ignore-strokes "
                                                       "to keep only the fill"))
            return
        if fill == "none":
            return
        target = evenodd if style.get("fill-rule", "nonzero") == "evenodd" else nonzero
        _draw_shape(el, _ClosingPen(TransformPen(target.getPen(), to_font.transform(ctm))))
        count += 1

    walk(root, Transform(), {})
    if problems:
        raise SVGImportError("Cannot import this SVG:\n  " + "\n  ".join(problems))
    if not count:
        raise SVGImportError("The SVG contains no filled shapes")

    nonzero.simplify(clockwise=False)
    evenodd.simplify(clockwise=False)
    combined = pathops.op(nonzero, evenodd, pathops.PathOp.UNION, clockwise=False)
    recording = RecordingPen()
    combined.draw(recording)
    if not any(op == "closePath" for op, _ in recording.value):
        raise SVGImportError("The SVG's filled shapes have no area")
    return _rounded(recording)


def _rounded(recording: RecordingPen) -> RecordingPen:
    out = RecordingPen()
    for op, args in recording.value:
        getattr(out, op)(*[(round(x), round(y)) for x, y in args])
    return out


# ---------------------------------------------------------------- export

def write_svg(recording: RecordingPen, box) -> str:
    """One filled path; viewBox = box size, y flipped to SVG's downward axis."""
    x0, y0, x1, y1 = box
    flip = Transform(1, 0, 0, -1, -x0, y1)
    pen = SVGPathPen(None, ntos=lambda v: f"{round(v, 2):g}")
    recording.replay(TransformPen(pen, flip))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {x1 - x0:g} {y1 - y0:g}">'
            f'<path fill="black" fill-rule="nonzero" d="{pen.getCommands()}"/></svg>\n')
