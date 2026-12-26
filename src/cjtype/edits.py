"""Undoable editing operations with editing scopes. GUI-independent.

Addressing: an *instance path* is the list of instance IDs (UFO component
identifiers) from a root glyph down to the selected occurrence, e.g.
``["uni6DFA.2", "cmp.6214.2"]`` is the lower 戈 inside 戔 inside 淺. Identifiers
are kept when a glyph is copied, so a path stays valid after copy-on-write.

Scopes:
  * ``local``  — the edit affects only the root glyph. Every glyph on the way down
    that is shared, or is a library definition, is copied first and rebound in its
    parent (copy-on-write). Siblings keep their shared references.
  * ``shared`` — the edit changes the shared definition in place; every glyph that
    uses it changes too. Call :func:`impact` first to show who is affected.

Every operation runs inside a :class:`Transaction`, which snapshots each glyph and
manifest record before it is first modified, so it can be undone and redone.
"""
from __future__ import annotations

import copy
from contextlib import contextmanager
from dataclasses import dataclass, field

from fontTools.misc.transform import Transform

from . import engine
from .model import GlyphRecord, format_scalar

LOCAL, SHARED = "local", "shared"
SCOPES = (LOCAL, SHARED)


class EditError(ValueError):
    pass


# ---------------------------------------------------------------- transactions

@dataclass
class Transaction:
    project: object
    label: str
    glyphs_before: dict = field(default_factory=dict)
    glyphs_after: dict = field(default_factory=dict)
    records_before: dict = field(default_factory=dict)
    records_after: dict = field(default_factory=dict)
    maps_before: tuple | None = None
    maps_after: tuple | None = None

    def touch(self, name: str) -> None:
        """Snapshot a glyph (or its absence) before its first modification."""
        if name not in self.glyphs_before:
            font = self.project.font
            self.glyphs_before[name] = copy.deepcopy(font[name]) if name in font else None

    def touch_record(self, gid: str) -> None:
        if gid not in self.records_before:
            rec = self.project.manifest.glyphs.get(gid)
            self.records_before[gid] = copy.deepcopy(rec)

    def touch_maps(self) -> None:
        """Snapshot forms, recipes and lookup (for compose/import operations)."""
        if self.maps_before is None:
            self.maps_before = _maps(self.project.manifest)

    @property
    def names(self) -> set[str]:
        return set(self.glyphs_before)

    @property
    def empty(self) -> bool:
        return not (self.glyphs_before or self.records_before or self.maps_before)

    def capture_after(self) -> None:
        font, glyphs = self.project.font, self.project.manifest.glyphs
        self.glyphs_after = {n: copy.deepcopy(font[n]) if n in font else None for n in self.glyphs_before}
        self.records_after = {g: copy.deepcopy(glyphs.get(g)) for g in self.records_before}
        if self.maps_before is not None:
            self.maps_after = _maps(self.project.manifest)

    def apply(self, which: str) -> None:
        glyphs = self.glyphs_before if which == "before" else self.glyphs_after
        records = self.records_before if which == "before" else self.records_after
        maps = self.maps_before if which == "before" else self.maps_after
        font, manifest = self.project.font, self.project.manifest
        layer = font.layers.defaultLayer
        for name, snapshot in glyphs.items():
            if snapshot is None:
                if name in font:
                    del font[name]
            else:
                layer.insertGlyph(copy.deepcopy(snapshot), name=name, overwrite=True, copy=False)
        for gid, rec in records.items():
            if rec is None:
                manifest.glyphs.pop(gid, None)
            else:
                manifest.glyphs[gid] = copy.deepcopy(rec)
        if maps is not None:
            forms, recipes, lookup = copy.deepcopy(maps)
            manifest.forms, manifest.recipes, manifest.lookup = forms, recipes, lookup


def _maps(manifest):
    return copy.deepcopy((manifest.forms, manifest.recipes, manifest.lookup))


class History:
    """Undo/redo stack of transactions. Listeners get the set of changed glyph names."""

    def __init__(self, project, limit: int = 200):
        self.project = project
        self.limit = limit
        self.undo_stack: list[Transaction] = []
        self.redo_stack: list[Transaction] = []
        self.active: Transaction | None = None
        self.listeners = []
        self.dirty = False

    def begin(self, label: str) -> Transaction:
        if self.active is not None:
            raise EditError(f"Edit {self.active.label!r} is still open")
        self.active = Transaction(self.project, label)
        return self.active

    def commit(self) -> Transaction | None:
        tx, self.active = self.active, None
        if tx is None or tx.empty:
            return None
        tx.capture_after()
        errors = self.project.validate()
        if errors:
            tx.apply("before")
            self._notify(tx.names)
            raise EditError("Edit rejected:\n  " + "\n  ".join(errors))
        self.undo_stack.append(tx)
        del self.undo_stack[:-self.limit]
        self.redo_stack.clear()
        self.dirty = True
        self._notify(tx.names)
        return tx

    def cancel(self) -> None:
        tx, self.active = self.active, None
        if tx is not None and not tx.empty:
            tx.capture_after()
            tx.apply("before")
            self._notify(tx.names)

    @contextmanager
    def edit(self, label: str):
        tx = self.begin(label)
        try:
            yield tx
        except BaseException:
            self.cancel()
            raise
        self.commit()

    def undo(self) -> str | None:
        if not self.undo_stack:
            return None
        tx = self.undo_stack.pop()
        tx.apply("before")
        self.redo_stack.append(tx)
        self.dirty = True
        self._notify(tx.names)
        return tx.label

    def redo(self) -> str | None:
        if not self.redo_stack:
            return None
        tx = self.redo_stack.pop()
        tx.apply("after")
        self.undo_stack.append(tx)
        self.dirty = True
        self._notify(tx.names)
        return tx.label

    def _notify(self, names):
        for listener in list(self.listeners):
            listener(set(names))


# ---------------------------------------------------------------- addressing

def parse_path(text: str | list[str] | None) -> list[str]:
    if not text:
        return []
    if isinstance(text, list):
        return text
    return [p for p in text.split("/") if p]


def chain(project, root: str, path: list[str]):
    """[(owner_name, component), ...] from the root down the path."""
    font = project.font
    if root not in font:
        raise EditError(f"No glyph {root}")
    out, current = [], root
    for iid in path:
        comp = next((c for c in font[current].components if c.identifier == iid), None)
        if comp is None:
            ids = ", ".join(c.identifier or "?" for c in font[current].components) or "none"
            raise EditError(f"{current} has no instance {iid} (has: {ids})")
        out.append((current, comp))
        current = comp.baseGlyph
    return out


def leaf_name(project, root: str, path: list[str]) -> str:
    links = chain(project, root, path)
    return links[-1][1].baseGlyph if links else root


def owner_name(project, root: str, path: list[str]) -> str | None:
    links = chain(project, root, path)
    return links[-1][0] if links else None


def composed(project, root: str, path: list[str]) -> Transform:
    """Transform from the leaf glyph's coordinates into the root glyph's."""
    t = Transform()
    for _, comp in chain(project, root, path):
        t = t.transform(Transform(*comp.transformation))
    return t


def owner_composed(project, root: str, path: list[str]) -> Transform:
    """Transform from the owning glyph's coordinates into the root glyph's."""
    return composed(project, root, path[:-1])


def leaf_paths(project, root: str, prefix=None):
    """Every instance path below root that ends at a glyph with its own contours."""
    prefix = prefix or []
    glyph = project.font[root]
    if glyph.contours and prefix:
        yield list(prefix)
    for comp in glyph.components:
        yield from leaf_paths(project, comp.baseGlyph, prefix + [comp.identifier])


def instance_paths(project, root: str, prefix=None):
    """Every instance path below root (compounds and leaves), depth first."""
    prefix = prefix or []
    for comp in project.font[root].components:
        p = prefix + [comp.identifier]
        yield p
        yield from instance_paths(project, comp.baseGlyph, p)


def ref_count(font, name: str) -> int:
    return sum(1 for g in font for c in g.components if c.baseGlyph == name)


def describe(project, root: str, path: list[str]) -> str:
    """Human-readable tree path, e.g. 淺 › 戔 (cmp.6214) › 戈 (I00.loc1)."""
    rec = project.manifest.glyph_by_name(root)
    glyph = project.font[root]
    parts = [chr(glyph.unicodes[0]) if glyph.unicodes else (rec.char if rec and rec.char else root)]
    for _, comp in chain(project, root, path):
        child = project.manifest.glyph_by_name(comp.baseGlyph)
        parts.append(f"{child.char if child and child.char else '?'} ({comp.baseGlyph})")
    return " › ".join(parts)


# ---------------------------------------------------------------- impact

def characters(font, names) -> list[str]:
    out = []
    for name in sorted(engine.dependents(font, names)):
        glyph = font[name]
        if glyph.unicodes:
            out.append(chr(glyph.unicodes[0]))
    return out


def impact(project, root: str, path: list[str], scope: str, outline: bool) -> list[str]:
    """Characters whose appearance changes if this edit is applied."""
    if scope == LOCAL and path:
        glyph = project.font[root]
        return [chr(glyph.unicodes[0])] if glyph.unicodes else []
    if not path:  # editing the root's own outline: everything that uses it changes
        return characters(project.font, {root})
    target = leaf_name(project, root, path) if outline else (owner_name(project, root, path) or root)
    return characters(project.font, {target})


# ---------------------------------------------------------------- copy-on-write

def _private(project, name: str) -> bool:
    rec = project.manifest.glyph_by_name(name)
    return bool(rec and rec.origin == "local" and ref_count(project.font, name) == 1)


def _copy_name(project, base: str) -> str:
    rec = project.manifest.glyph_by_name(base)
    stem = rec.variant_of if rec and rec.variant_of else base
    n = 1
    while f"{stem}.loc{n}" in project.font or f"{stem}.loc{n}" in project.manifest.glyphs:
        n += 1
    return f"{stem}.loc{n}"


def localize(project, tx: Transaction, root: str, path: list[str], include_leaf: bool) -> list[str]:
    """Make every glyph below root along path private to root (copy-on-write).

    Owners on the path are always made private; the leaf too if include_leaf.
    Returns the glyph names that were created.
    """
    font, manifest = project.font, project.manifest
    created = []
    parent = root
    depth = len(path) if include_leaf else len(path) - 1
    for i, iid in enumerate(path):
        comp = next(c for c in font[parent].components if c.identifier == iid)
        child = comp.baseGlyph
        if i < depth and not _private(project, child):
            new = _copy_name(project, child)
            tx.touch(new)
            tx.touch_record(new)
            tx.touch(parent)
            source = font[child]
            clone = source.copy(name=new)
            clone.unicodes = []
            font.layers.defaultLayer.insertGlyph(clone, name=new, overwrite=False, copy=False)
            rec = manifest.glyph_by_name(child)
            manifest.glyphs[new] = GlyphRecord(
                id=new, name=new, origin="local", char=rec.char if rec else "",
                box=list(rec.box) if rec and rec.box else None,
                variant_of=(rec.variant_of or rec.id) if rec else child)
            comp.baseGlyph = new
            created.append(new)
            child = new
        parent = child
    return created


# ---------------------------------------------------------------- operations

def _inverse_linear(t: Transform) -> Transform:
    return Transform(t.xx, t.xy, t.yx, t.yy, 0, 0).inverse()


def set_transform(project, tx, root, path, matrix, scope=LOCAL) -> Transform:
    """Replace the transform of the instance at path (placement scope)."""
    if not path:
        raise EditError("Select an instance to place")
    if scope == LOCAL:
        localize(project, tx, root, path, include_leaf=False)
    owner, comp = chain(project, root, path)[-1]
    tx.touch(owner)
    comp.transformation = Transform(*matrix)
    return Transform(*comp.transformation)


def translate_instance(project, tx, root, path, dx, dy, scope=LOCAL) -> Transform:
    """Move an instance by (dx, dy) measured in the root glyph's coordinates."""
    if not path:
        raise EditError("Select an instance to move")
    if scope == LOCAL:
        localize(project, tx, root, path, include_leaf=False)
    ox, oy = _inverse_linear(owner_composed(project, root, path)).transformPoint((dx, dy))
    owner, comp = chain(project, root, path)[-1]
    tx.touch(owner)
    comp.transformation = Transform().translate(ox, oy).transform(Transform(*comp.transformation))
    return Transform(*comp.transformation)


def scale_instance(project, tx, root, path, sx, sy, scope=LOCAL) -> Transform:
    """Scale an instance about the centre of its own bounds."""
    if not path:
        raise EditError("Select an instance to scale")
    if scope == LOCAL:
        localize(project, tx, root, path, include_leaf=False)
    owner, comp = chain(project, root, path)[-1]
    t = Transform(*comp.transformation)
    b = engine.bounds(engine.resolve(project.font, comp.baseGlyph))
    if b is None:
        raise EditError(f"{comp.baseGlyph} has no outline to scale")
    cx, cy = t.transformPoint(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2))
    tx.touch(owner)
    comp.transformation = Transform().translate(cx, cy).scale(sx, sy).translate(-cx, -cy).transform(t)
    return Transform(*comp.transformation)


def move_points(project, tx, root, path, points, dx, dy, scope=LOCAL, handles=True) -> str:
    """Move outline points of the leaf at path by (dx, dy) in root coordinates.

    points: iterable of (contour_index, point_index) in the leaf glyph. When an
    on-curve point moves, its adjacent off-curve handles move with it.
    Returns the name of the glyph whose outline changed.
    """
    points = list(points)
    if not points:
        raise EditError("No points selected")
    if scope == LOCAL:
        localize(project, tx, root, path, include_leaf=True)
    name = leaf_name(project, root, path)
    glyph = project.font[name]
    if not glyph.contours:
        raise EditError(f"{name} has no outline of its own; select a leaf form")
    lx, ly = _inverse_linear(composed(project, root, path)).transformPoint((dx, dy))
    tx.touch(name)
    targets = set()
    for ci, pi in points:
        try:
            contour = glyph.contours[ci]
            point = contour.points[pi]
        except IndexError:
            raise EditError(f"{name} has no point {ci}:{pi}") from None
        targets.add((ci, pi))
        if handles and point.type is not None:
            n = len(contour.points)
            for nb in ((pi - 1) % n, (pi + 1) % n):
                if contour.points[nb].type is None:
                    targets.add((ci, nb))
    for ci, pi in targets:
        p = glyph.contours[ci].points[pi]
        p.x += lx
        p.y += ly
    return name


def replace_component(project, tx, root, path, new_base, scope=LOCAL) -> None:
    """Rebind the instance at path to another glyph (component replacement)."""
    if not path:
        raise EditError("Select an instance to replace")
    if new_base not in project.font:
        raise EditError(f"No glyph {new_base}")
    if scope == LOCAL:
        localize(project, tx, root, path, include_leaf=False)
    owner, comp = chain(project, root, path)[-1]
    tx.touch(owner)
    comp.baseGlyph = new_base
    if engine.find_cycle(project.font):
        raise EditError(f"Using {new_base} inside {owner} would create a component cycle")


def replace_outline(project, tx, root, path, recording, scope=LOCAL) -> str:
    """Replace the leaf's contours with a recording (e.g. an imported SVG)."""
    if scope == LOCAL and path:
        localize(project, tx, root, path, include_leaf=True)
    name = leaf_name(project, root, path)
    glyph = project.font[name]
    if glyph.components:
        raise EditError(f"{name} is a compound; select one of its parts")
    tx.touch(name)
    glyph.clearContours()
    recording.replay(glyph.getPen())
    return name


def assign_unicode(project, tx, glyph_name, scalar: int | None) -> None:
    font = project.font
    if scalar is not None:
        owner = next((g.name for g in font if scalar in g.unicodes and g.name != glyph_name), None)
        if owner:
            raise EditError(f"{format_scalar(scalar)} is already assigned to {owner}")
    tx.touch(glyph_name)
    font[glyph_name].unicodes = [scalar] if scalar is not None else []


def set_advance(project, tx, glyph_name, width: float) -> None:
    tx.touch(glyph_name)
    project.font[glyph_name].width = width


def compose(project, tx, recipe_id: str, reseed: bool = False):
    """Undoable wrapper around Project.compose."""
    tx.touch_maps()
    for name in _recipe_glyphs(project, recipe_id):
        tx.touch(name)
        tx.touch_record(name)
    return project.compose(recipe_id, reseed=reseed)


def _recipe_glyphs(project, recipe_id) -> set[str]:
    """Glyph IDs a recipe may (re)build, including compound dependencies."""
    names, todo, seen = set(), [recipe_id], set()
    while todo:
        rid = todo.pop()
        if rid in seen or rid not in project.manifest.recipes:
            continue
        seen.add(rid)
        recipe = project.manifest.recipes[rid]
        names.add(recipe.glyph)
        stack = [recipe.layout]
        while stack:
            node = stack.pop()
            rec = project.manifest.glyphs.get(node.get("ref", ""))
            if rec and rec.recipe:
                todo.append(rec.recipe)
            stack.extend(node.get("children", []))
    return names
