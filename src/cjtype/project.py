"""Project directory: UFO 3 source + JSON manifest, saved as atomic revisions.

Layout on disk (all paths relative, so a project can move between machines):

    PROJECT/
      CURRENT                       name of the live revision, replaced atomically
      revisions/r000003/font.ufo    UFO 3 source (contours, components, advances, cmap)
      revisions/r000003/manifest.json
      revisions/r000003/COMPLETE    written last; marks the revision readable

An interrupted save never touches CURRENT, so the last good revision stays live.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

import ufoLib2
from fontTools.misc.transform import Transform
from ufoLib2.objects import Component

from . import engine, library
from .geometry import Rect, fit_transform, split, transform_to_list
from .model import (
    ROLES,
    Candidate,
    Form,
    GlyphRecord,
    Manifest,
    Recipe,
    format_scalar,
    glyph_name_for,
    parse_scalar,
)

KEEP_REVISIONS = 5
OPS = {"⿰", "⿱"}


class ProjectError(ValueError):
    pass


@dataclass
class ComposeResult:
    glyph: str
    built: list[str]  # glyph IDs (re)built, dependencies first
    kept: list[str]  # glyph IDs whose saved placements were kept


class Project:
    def __init__(self, root: Path, font: ufoLib2.Font, manifest: Manifest, revision: str | None):
        self.root = Path(root)
        self.font = font
        self.manifest = manifest
        self.revision = revision

    # ---------- creation and persistence ----------

    @classmethod
    def create(cls, root, family: str, style: str = "Regular", upm: int = library.UPM,
               ascender: int = library.ASCENDER, descender: int = library.DESCENDER,
               default_advance: int = library.DEFAULT_ADVANCE, starter: bool = True) -> "Project":
        root = Path(root)
        if root.exists() and any(root.iterdir()):
            raise ProjectError(f"{root} already exists and is not empty")
        font = ufoLib2.Font()
        font.info.familyName = family
        font.info.styleName = style
        font.info.unitsPerEm = upm
        font.info.ascender = ascender
        font.info.descender = descender
        scale = upm / library.UPM
        face = [v * scale for v in library.FACE]
        project = cls(root, font, Manifest(default_advance=default_advance, face=face), None)
        if starter:
            if upm != library.UPM:
                raise ProjectError("The starter library is drawn at 1000 UPM; use --empty for other sizes")
            project._install_starter()
        project.save()
        return project

    def _install_starter(self):
        for form, drawer, box in library.FORMS:
            glyph = self.font.newGlyph(form.glyph)
            glyph.width = self.manifest.default_advance
            drawer(glyph.getPen())
            self.manifest.forms[form.id] = form
            self.manifest.glyphs[form.glyph] = GlyphRecord(
                id=form.glyph, name=form.glyph, origin="drawn", char=form.char, box=list(box))
        record = library.JIAN
        self.manifest.glyphs[record.id] = GlyphRecord(**vars(record))
        for recipe in library.RECIPES:
            self.manifest.recipes[recipe.id] = Recipe(**vars(recipe))
        for code, candidates in library.LOOKUP.items():
            self.manifest.lookup[code] = [Candidate(**vars(c)) for c in candidates]

    @classmethod
    def open(cls, root) -> "Project":
        root = Path(root)
        revision = _live_revision(root)
        rev_dir = root / "revisions" / revision
        font = ufoLib2.Font.open(rev_dir / "font.ufo", lazy=False)
        manifest = Manifest.from_dict(json.loads((rev_dir / "manifest.json").read_text("utf-8")))
        return cls(root, font, manifest, revision)

    def save(self) -> str:
        errors = self.validate()
        if errors:
            raise ProjectError("Refusing to save an invalid project:\n  " + "\n  ".join(errors))
        revisions = self.root / "revisions"
        revisions.mkdir(parents=True, exist_ok=True)
        number = max((int(p.name[1:]) for p in revisions.glob("r[0-9]*") if p.name[1:].isdigit()),
                     default=0) + 1
        name = f"r{number:06d}"
        staging = revisions / f".staging-{name}"
        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir()
        self.font.save(staging / "font.ufo", overwrite=True)
        _write_text(staging / "manifest.json",
                    json.dumps(self.manifest.to_dict(), ensure_ascii=False, indent=2) + "\n")
        _write_text(staging / "COMPLETE", name + "\n")
        os.replace(staging, revisions / name)
        _write_text(self.root / "CURRENT.tmp", name + "\n")
        os.replace(self.root / "CURRENT.tmp", self.root / "CURRENT")
        self.revision = name
        _prune(revisions, keep=KEEP_REVISIONS)
        return name

    # ---------- validation ----------

    def validate(self) -> list[str]:
        errors = []
        names = set(self.font.keys())
        m = self.manifest
        for gid, rec in m.glyphs.items():
            if gid != rec.id:
                errors.append(f"glyph record key {gid} != id {rec.id}")
        record_names = [r.name for r in m.glyphs.values()]
        dupes = {n for n in record_names if record_names.count(n) > 1}
        if dupes:
            errors.append(f"glyph names claimed by several glyph IDs: {sorted(dupes)}")
        for fid, form in m.forms.items():
            if fid != form.id:
                errors.append(f"form key {fid} != id {form.id}")
            if form.role not in ROLES:
                errors.append(f"form {fid}: unknown role {form.role}")
            rec = m.glyphs.get(form.glyph)
            if rec is None:
                errors.append(f"form {fid}: glyph {form.glyph} has no record")
            elif rec.name not in names:
                errors.append(f"form {fid}: UFO glyph {rec.name} missing")
        known = set(m.forms) | set(m.glyphs)
        for rid, recipe in m.recipes.items():
            if recipe.glyph not in m.glyphs and recipe.kind == "compound":
                errors.append(f"recipe {rid}: compound glyph {recipe.glyph} has no record")
            for ref in _layout_refs(recipe.layout):
                if ref not in known:
                    errors.append(f"recipe {rid}: unknown reference {ref}")
        for code, candidates in m.lookup.items():
            for c in candidates:
                if c.recipe not in m.recipes:
                    errors.append(f"lookup {code}: candidate {c.char} names missing recipe {c.recipe}")
        seen_unicode: dict[int, str] = {}
        for glyph in self.font:
            ids = [c.identifier for c in glyph.components]
            if any(not i for i in ids):
                errors.append(f"glyph {glyph.name}: component without instance ID")
            if len(set(ids)) != len(ids):
                errors.append(f"glyph {glyph.name}: duplicate instance IDs")
            for comp in glyph.components:
                if comp.baseGlyph not in names:
                    errors.append(f"glyph {glyph.name}: missing component {comp.baseGlyph}")
            for u in glyph.unicodes:
                if u in seen_unicode:
                    errors.append(f"Unicode collision {format_scalar(u)}: {seen_unicode[u]} and {glyph.name}")
                seen_unicode[u] = glyph.name
        cycle = engine.find_cycle(self.font)
        if cycle:
            errors.append("component cycle: " + " → ".join(cycle))
        return errors

    # ---------- lookup ----------

    def lookup(self, query: str) -> list[Candidate]:
        """Cangjie code, character or U+ scalar → candidates."""
        q = query.strip()
        if q.isascii() and q.isalpha():
            return list(self.manifest.lookup.get(q.upper(), []))
        scalar = format_scalar(parse_scalar(q))
        found = [c for cs in self.manifest.lookup.values() for c in cs if c.scalar == scalar]
        if not found:
            found = [Candidate(chr(int(scalar[2:], 16)), scalar, r.id, "recipe")
                     for r in self.manifest.recipes.values() if r.target == scalar]
        return found

    # ---------- composition ----------

    def box_of(self, glyph_id: str) -> Rect:
        rec = self.manifest.glyphs[glyph_id]
        return tuple(rec.box or self.manifest.face)

    def resolve_ref(self, token: str) -> str:
        """Form ID, glyph ID, or alias character → glyph ID."""
        m = self.manifest
        if token in m.forms:
            return m.forms[token].glyph
        if token in m.glyphs:
            return token
        for form in m.forms.values():
            if form.char == token:
                return form.glyph
        for rec in m.glyphs.values():
            if rec.char == token and rec.box is not None:
                return rec.id
        raise ProjectError(f"No form or component for {token!r}")

    def add_manual_recipe(self, char: str, expression: str, code: str | None = None) -> Recipe:
        """Create a recipe from a prefix expression such as ⿰E01⿱I00I00 or ⿰氵戔."""
        scalar = parse_scalar(char)
        layout = self.parse_expression(expression)
        rid = f"r.{scalar:04X}.manual"
        n = 1
        while rid in self.manifest.recipes:
            n += 1
            rid = f"r.{scalar:04X}.manual{n}"
        recipe = Recipe(id=rid, kind="character", glyph=glyph_name_for(scalar),
                        target=format_scalar(scalar), layout=layout,
                        codes=[code.upper()] if code else [],
                        provenance=f"Manual composition {expression}")
        self.manifest.recipes[rid] = recipe
        if code:
            self.manifest.lookup.setdefault(code.upper(), []).append(
                Candidate(chr(scalar), format_scalar(scalar), rid, "manual"))
        return recipe

    def parse_expression(self, expression: str) -> dict:
        tokens = _tokenize(expression)

        def node():
            if not tokens:
                raise ProjectError("Expression ended before the glyph was complete")
            tok = tokens.pop(0)
            if tok in OPS:
                first, second = node(), node()
                share = 0.5
                if tok == "⿰" and "ref" in first:
                    form = self._form_for_glyph(first["ref"])
                    share = form.hints.get("left_share", 0.5) if form else 0.5
                return {"op": tok, "share": share, "children": [first, second]}
            return {"ref": self.resolve_ref(tok)}

        tree = node()
        if tokens:
            raise ProjectError(f"Extra tokens after the completed glyph: {''.join(tokens)}")
        return tree

    def _form_for_glyph(self, glyph_id: str) -> Form | None:
        return next((f for f in self.manifest.forms.values() if f.glyph == glyph_id), None)

    def compose(self, recipe_id: str, reseed: bool = False) -> ComposeResult:
        result = ComposeResult(glyph="", built=[], kept=[])
        result.glyph = self._build(recipe_id, reseed, result, stack=[])
        errors = self.validate()
        if errors:
            raise ProjectError("Composition produced an invalid project:\n  " + "\n  ".join(errors))
        return result

    def _build(self, recipe_id, reseed, result, stack) -> str:
        if recipe_id in stack:
            raise ProjectError("Recipe cycle: " + " → ".join(stack + [recipe_id]))
        recipe = self.manifest.recipes[recipe_id]
        stack = stack + [recipe_id]
        # Build compound dependencies first.
        for ref in _layout_refs(recipe.layout):
            rec = self.manifest.glyphs.get(ref)
            if rec and rec.recipe and rec.recipe != recipe_id and rec.name not in self.font:
                self._build(rec.recipe, False, result, stack)
            elif ref not in self.manifest.glyphs:
                raise ProjectError(f"Recipe {recipe_id} references unknown {ref}")
        gid = recipe.glyph
        rec = self.manifest.glyphs.get(gid)
        if rec is None:
            rec = GlyphRecord(id=gid, name=gid, origin="composed", recipe=recipe_id)
            self.manifest.glyphs[gid] = rec
        name = rec.name
        scalar = parse_scalar(recipe.target) if recipe.target else None
        if scalar is not None:
            owner = next((g.name for g in self.font if scalar in g.unicodes and g.name != name), None)
            if owner:
                raise ProjectError(f"{format_scalar(scalar)} is already assigned to glyph {owner}")
        if name in self.font and len(self.font[name].components) and not reseed:
            result.kept.append(gid)
            rec.recipe = rec.recipe or recipe_id
            return gid
        glyph = self.font[name] if name in self.font else self.font.newGlyph(name)
        glyph.clearContours()
        glyph.clearComponents()
        glyph.width = self.manifest.default_advance
        if scalar is not None:
            glyph.unicodes = [scalar]
        for i, (ref, transform) in enumerate(self._seed(recipe.layout, tuple(self.manifest.face)), 1):
            base = self.manifest.glyphs[ref].name
            glyph.components.append(Component(base, transformation=transform, identifier=f"{name}.{i}"))
        rec.recipe = recipe_id
        result.built.append(gid)
        return gid

    def _seed(self, node: dict, rect: Rect) -> list[tuple[str, Transform]]:
        if "slot" in node:
            rect = tuple(node["slot"])
        if "ref" in node:
            return [(node["ref"], fit_transform(self.box_of(node["ref"]), rect))]
        op = node["op"]
        children = node["children"]
        if len(children) != 2:
            raise ProjectError(f"{op} takes exactly two children")
        a, b = split(op, rect, node.get("share", 0.5), node.get("overlap", 0.0))
        return self._seed(children[0], a) + self._seed(children[1], b)

    # ---------- editing ----------

    def glyph_id_for(self, query: str) -> str:
        """Glyph ID, UFO name, character or U+ scalar → glyph ID."""
        m = self.manifest
        if query in m.glyphs:
            return query
        if query in m.forms:
            return m.forms[query].glyph
        rec = m.glyph_by_name(query)
        if rec:
            return rec.id
        try:
            scalar = parse_scalar(query)
        except ValueError:
            raise ProjectError(f"No glyph {query!r}") from None
        for g in self.font:
            if scalar in g.unicodes:
                return m.glyph_by_name(g.name).id
        raise ProjectError(f"No glyph is assigned {format_scalar(scalar)}; compose it first")

    def place(self, glyph_query: str, instance_id: str, translate=(0.0, 0.0), scale=None,
              matrix=None) -> list[float]:
        """Change one instance's transform in its owning glyph (placement scope)."""
        glyph = self.font[self.manifest.glyphs[self.glyph_id_for(glyph_query)].name]
        comp = next((c for c in glyph.components if c.identifier == instance_id), None)
        if comp is None:
            ids = ", ".join(c.identifier for c in glyph.components) or "none"
            raise ProjectError(f"{glyph.name} has no instance {instance_id} (has: {ids})")
        t = Transform(*matrix) if matrix else Transform(*comp.transformation)
        if scale:
            # Scale about the instance's own placement-box centre.
            box = self.box_of(self.manifest.glyph_by_name(comp.baseGlyph).id)
            cx, cy = t.transformPoint(((box[0] + box[2]) / 2, (box[1] + box[3]) / 2))
            t = Transform().translate(cx, cy).scale(*scale).translate(-cx, -cy).transform(t)
        t = Transform().translate(*translate).transform(t)
        comp.transformation = t
        return transform_to_list(t)

    # ---------- inspection ----------

    def users_of(self, name: str) -> list[str]:
        return sorted(g.name for g in self.font if any(c.baseGlyph == name for c in g.components))

    def tree(self, glyph_query: str) -> list[str]:
        gid = self.glyph_id_for(glyph_query)
        rec = self.manifest.glyphs[gid]
        glyph = self.font[rec.name]
        head = rec.char or ""
        if glyph.unicodes:
            head = f"{chr(glyph.unicodes[0])} {format_scalar(glyph.unicodes[0])}"
        lines = [f"{head} [{rec.id}] recipe={rec.recipe or '-'} advance={glyph.width:g}"]

        def walk(g, prefix):
            comps = list(g.components)
            for i, comp in enumerate(comps):
                last = i == len(comps) - 1
                child = self.manifest.glyph_by_name(comp.baseGlyph)
                label = child.char if child else ""
                users = self.users_of(comp.baseGlyph)
                shared = f" shared by {len(users)}" if len(users) > 1 else ""
                t = ", ".join(f"{v:g}" for v in (round(x, 3) for x in comp.transformation))
                lines.append(f"{prefix}{'└─' if last else '├─'} {comp.identifier} → "
                             f"{comp.baseGlyph} {label} [{t}]{shared}")
                walk(self.font[comp.baseGlyph], prefix + ("   " if last else "│  "))
            if g.contours:
                lines.append(f"{prefix}   ({len(g.contours)} contours)")

        walk(glyph, "")
        return lines

    def preview_svg(self, glyph_query: str) -> str:
        rec = self.manifest.glyphs[self.glyph_id_for(glyph_query)]
        info = self.font.info
        return engine.preview_svg(self.font, rec.name, self.font[rec.name].width,
                                  info.ascender, info.descender)


# ---------- helpers ----------

def _layout_refs(node: dict) -> list[str]:
    if "ref" in node:
        return [node["ref"]]
    return [r for child in node.get("children", []) for r in _layout_refs(child)]


def _tokenize(expression: str) -> list[str]:
    tokens = []
    for m in re.finditer(r"cmp\.[0-9A-Fa-f]+|[A-Z]\d\d|\S", expression.replace(" ", "")):
        tokens.append(m.group(0))
    return tokens


def _write_text(path: Path, text: str):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())


def _complete(rev_dir: Path) -> bool:
    return (rev_dir / "COMPLETE").is_file() and (rev_dir / "manifest.json").is_file()


def _live_revision(root: Path) -> str:
    current = root / "CURRENT"
    if current.is_file():
        name = current.read_text("utf-8").strip()
        if re.fullmatch(r"r\d{6}", name) and _complete(root / "revisions" / name):
            return name
    candidates = sorted(p.name for p in (root / "revisions").glob("r[0-9]*") if _complete(p))
    if not candidates:
        raise ProjectError(f"{root} has no readable revision")
    return candidates[-1]


def _prune(revisions: Path, keep: int):
    complete = sorted(p for p in revisions.glob("r[0-9]*") if _complete(p))
    for old in complete[:-keep]:
        shutil.rmtree(old)
