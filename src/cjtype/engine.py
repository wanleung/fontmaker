"""The single composition engine: resolve a glyph into transformed contours.

Used for SVG preview, proofing and font compilation alike.
"""
from __future__ import annotations

from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.recordingPen import DecomposingRecordingPen, RecordingPen
from fontTools.pens.svgPathPen import SVGPathPen


class CycleError(ValueError):
    pass


def component_graph(font) -> dict[str, list[str]]:
    return {g.name: [c.baseGlyph for c in g.components] for g in font}


def find_cycle(font) -> list[str] | None:
    """Return a glyph-name cycle through components, or None."""
    graph = component_graph(font)
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(name):
        state[name] = 1
        stack.append(name)
        for child in graph.get(name, []):
            if state.get(child) == 1:
                return stack[stack.index(child):] + [child]
            if child not in state and child in graph:
                found = visit(child)
                if found:
                    return found
        stack.pop()
        state[name] = 2
        return None

    for name in graph:
        if name not in state:
            found = visit(name)
            if found:
                return found
    return None


def resolve(font, glyph_name: str) -> RecordingPen:
    """Flatten a glyph (recursively through components) into one recording."""
    cycle = find_cycle(font)
    if cycle:
        raise CycleError("Component cycle: " + " → ".join(cycle))
    pen = DecomposingRecordingPen(font)
    font[glyph_name].draw(pen)
    return pen


def bounds(recording: RecordingPen):
    pen = BoundsPen(None)
    recording.replay(pen)
    return pen.bounds


def contour_count(recording: RecordingPen) -> int:
    return sum(1 for op, _ in recording.value if op == "closePath")


def svg_path(recording: RecordingPen) -> str:
    pen = SVGPathPen(None)
    recording.replay(pen)
    return pen.getCommands()


def preview_svg(font, glyph_name: str, advance: float, ascender: float, descender: float) -> str:
    """Filled SVG of one glyph in font units, flipped so y points down."""
    d = svg_path(resolve(font, glyph_name))
    height = ascender - descender
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {advance:g} {height:g}">'
        f'<path d="{d}" transform="matrix(1 0 0 -1 0 {ascender:g})" fill="currentColor"/></svg>'
    )


def dependents(font, names) -> set[str]:
    """names plus every glyph that uses any of them, directly or nested."""
    users: dict[str, set[str]] = {}
    for g in font:
        for c in g.components:
            users.setdefault(c.baseGlyph, set()).add(g.name)
    out, todo = set(), list(names)
    while todo:
        name = todo.pop()
        if name in out:
            continue
        out.add(name)
        todo.extend(users.get(name, ()))
    return out


class PreviewCache:
    """Resolved outlines per glyph, invalidated for edited glyphs and their users."""

    def __init__(self, font):
        self.font = font
        self._cache: dict[str, RecordingPen] = {}

    def get(self, name: str) -> RecordingPen:
        if name not in self._cache:
            self._cache[name] = resolve(self.font, name)
        return self._cache[name]

    def invalidate(self, names) -> set[str]:
        stale = dependents(self.font, names) | set(names)
        for name in stale:
            self._cache.pop(name, None)
        return stale

    def clear(self):
        self._cache.clear()

    def __contains__(self, name):
        return name in self._cache
