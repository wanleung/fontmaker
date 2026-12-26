"""cjtype command line. Every command goes through the same Project/engine API the editor will use."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import edits, engine, svgio
from .edits import EditError
from .export import ExportError, export_ttf, inspect_font
from .model import parse_scalar
from .project import Project, ProjectError
from .proof import render_png, render_svg


def _print_candidates(candidates):
    for c in candidates:
        print(f"  {c.char}  {c.scalar}  recipe={c.recipe}  ({c.source})")


def cmd_new(a):
    p = Project.create(a.project, family=a.family, style=a.style, upm=a.upm,
                       ascender=a.ascender, descender=a.descender,
                       default_advance=a.advance, starter=not a.empty)
    roots = sum(1 for f in p.manifest.forms.values() if f.role == "root")
    print(f"Created {a.project} ({p.revision}) with {len(p.manifest.forms)} forms "
          f"({roots} roots, {len(p.manifest.forms) - roots} auxiliary)")


def cmd_lookup(a):
    candidates = Project.open(a.project).lookup(a.query)
    if not candidates:
        print(f"No candidates for {a.query}. Compose manually with: cjtype compose PROJECT CHAR --layout EXPR")
        return 1
    print(f"{a.query}:")
    _print_candidates(candidates)


def cmd_compose(a):
    p = Project.open(a.project)
    if a.layout:
        if not a.query or a.query.isascii() and a.query.isalpha():
            raise ProjectError("--layout needs a target character or U+ scalar as QUERY")
        recipe = p.add_manual_recipe(a.query, a.layout, code=a.code)
    else:
        candidates = p.lookup(a.query)
        if a.pick:
            scalar = f"U+{parse_scalar(a.pick):04X}"
            candidates = [c for c in candidates if c.scalar == scalar]
        if not candidates:
            raise ProjectError(f"No recipe for {a.query}{' / ' + a.pick if a.pick else ''}; "
                               "use --layout to compose it manually")
        if len(candidates) > 1:
            print(f"{a.query} has {len(candidates)} candidates; choose one with --pick:")
            _print_candidates(candidates)
            return 2
        recipe = p.manifest.recipes[candidates[0].recipe]
    result = p.compose(recipe.id, reseed=a.reseed)
    rev = p.save()
    for gid in result.built:
        print(f"built {gid}")
    for gid in result.kept:
        print(f"kept saved placements of {gid} (use --reseed to rebuild from the layout)")
    print(f"saved {rev}")
    print("\n".join(p.tree(result.glyph)))


def cmd_tree(a):
    p = Project.open(a.project)
    queries = a.glyphs or [g.name for g in p.font if g.unicodes]
    for q in queries:
        print("\n".join(p.tree(q)))


def _root(p, query):
    return p.manifest.glyphs[p.glyph_id_for(query)].name


def _report_scope(p, root, path, scope, outline):
    chars = edits.impact(p, root, path, scope, outline)
    print(f"{edits.describe(p, root, path)}  scope={scope}  affects: {' '.join(chars) or '(no encoded glyph)'}")


def _run_edit(a, label, fn, outline=False):
    """Open, apply one undoable edit, validate, save. Same operations as the editor."""
    p = Project.open(a.project)
    root, path = _root(p, a.glyph), edits.parse_path(getattr(a, "path", None))
    _report_scope(p, root, path, a.scope, outline)
    history = edits.History(p)
    with history.edit(label) as tx:
        result = fn(p, tx, root, path)
    rev = p.save()
    return p, root, path, result, rev


def cmd_place(a):
    def fn(p, tx, root, path):
        if a.matrix:
            edits.set_transform(p, tx, root, path, a.matrix, a.scope)
        if a.sx is not None:
            edits.scale_instance(p, tx, root, path, a.sx, a.sy, a.scope)
        if a.dx or a.dy:
            edits.translate_instance(p, tx, root, path, a.dx, a.dy, a.scope)
    p, root, path, _, rev = _run_edit(a, "place", fn)
    t = edits.chain(p, root, path)[-1][1].transformation
    print(f"{'/'.join(path)} = {[round(v, 3) for v in t]}  → {edits.describe(p, root, path)}  (saved {rev})")


def cmd_paths(a):
    p = Project.open(a.project)
    root = _root(p, a.glyph)
    for path in edits.instance_paths(p, root):
        leaf = edits.leaf_name(p, root, path)
        n = edits.ref_count(p.font, leaf)
        print(f"{'/'.join(path):32} {edits.describe(p, root, path)}  refs={n}")


def cmd_points(a):
    p = Project.open(a.project)
    root, path = _root(p, a.glyph), edits.parse_path(a.path)
    leaf = edits.leaf_name(p, root, path)
    t = edits.composed(p, root, path)
    print(f"{edits.describe(p, root, path)}: outline of {leaf}")
    for ci, contour in enumerate(p.font[leaf].contours):
        for pi, pt in enumerate(contour.points):
            rx, ry = t.transformPoint((pt.x, pt.y))
            kind = pt.type or "offcurve"
            print(f"  {ci}:{pi:<3} {kind:8} glyph=({pt.x:g}, {pt.y:g})  in {root}=({rx:.0f}, {ry:.0f})")


def cmd_move_points(a):
    pts = [tuple(int(v) for v in item.split(":")) for item in a.points.split(",")]
    _, _, _, name, rev = _run_edit(
        a, "move points",
        lambda p, tx, root, path: edits.move_points(p, tx, root, path, pts, a.dx, a.dy, a.scope),
        outline=True)
    print(f"edited outline of {name}  (saved {rev})")


def cmd_localize(a):
    def fn(p, tx, root, path):
        return edits.localize(p, tx, root, path, include_leaf=a.leaf)
    a.scope = edits.LOCAL
    p, root, path, created, rev = _run_edit(a, "make local", fn, outline=a.leaf)
    print(f"created {', '.join(created) or 'nothing (already local)'}  → {edits.describe(p, root, path)}  (saved {rev})")


def cmd_impact(a):
    p = Project.open(a.project)
    root, path = _root(p, a.glyph), edits.parse_path(a.path)
    _report_scope(p, root, path, a.scope, a.outline)


def cmd_replace(a):
    def fn(p, tx, root, path):
        edits.replace_component(p, tx, root, path, p.manifest.glyphs[p.resolve_ref(a.new)].name, a.scope)
    p, root, path, _, rev = _run_edit(a, "replace component", fn)
    print(f"→ {edits.describe(p, root, path)}  (saved {rev})")


def cmd_unicode(a):
    p = Project.open(a.project)
    name = _root(p, a.glyph)
    scalar = None if a.scalar.lower() == "none" else parse_scalar(a.scalar)
    with edits.History(p).edit("assign Unicode") as tx:
        edits.assign_unicode(p, tx, name, scalar)
    print(f"{name}: {f'U+{scalar:04X}' if scalar is not None else 'unencoded'}  (saved {p.save()})")


def cmd_form_export(a):
    p = Project.open(a.project)
    gid = p.glyph_id_for(a.glyph)
    name = p.manifest.glyphs[gid].name
    svg = svgio.write_svg(engine.resolve(p.font, name), p.box_of(gid))
    _write_or_print(svg, a.output)


def cmd_form_import(a):
    text = Path(a.svg).read_text("utf-8")

    def fn(p, tx, root, path):
        target = edits.leaf_name(p, root, path)
        gid = p.manifest.glyph_by_name(target).id
        recording = svgio.read_svg(text, p.box_of(gid), ignore_strokes=a.ignore_strokes)
        return edits.replace_outline(p, tx, root, path, recording, a.scope)
    p, _, _, name, rev = _run_edit(a, "import SVG", fn, outline=True)
    print(f"imported {a.svg} into {name}: {len(p.font[name].contours)} contours  (saved {rev})")


def cmd_forms(a):
    from .contact import status_counts
    p = Project.open(a.project)
    q = (a.query or "").lower()
    for form in p.manifest.forms.values():
        ref = form.unicode_ref
        keys = " ".join([form.id, form.key, form.char, form.name, *form.examples]).lower()
        if q and q not in keys:
            continue
        if a.review and form.review != a.review:
            continue
        print(f"{form.id:4} {form.char or '—':2} key {form.key} {form.role:9} "
              f"{(ref.scalar if ref and ref.scalar else '-'):9} {(ref.confidence if ref else 'unresolved'):14} "
              f"review={form.review:12} e.g. {'、'.join(form.examples)}")
    counts = status_counts(p)
    print("catalogued {catalogued} · drawn {drawn} · visually reviewed {reviewed} · needs redraw {needs_redraw}"
          " · Unicode match {unicode_match}, candidate {unicode_candidate}, IDS substitute "
          "{unicode_ids_substitute}, unresolved {unicode_unresolved}".format(**counts))


def cmd_library(a):
    from . import catalog
    p = Project.open(a.project)
    missing = [i for i in catalog.ids() if i not in p.manifest.forms]
    if not a.install:
        print(f"{len(p.manifest.forms)} of {len(catalog.ids())} catalog forms installed; "
              f"missing: {', '.join(missing) or 'none'}")
        return
    added = p.install_forms(a.ids or None)
    print(f"installed {len(added)} forms: {', '.join(added) or 'none'}  (saved {p.save()})")


def cmd_contact_sheet(a):
    from . import contact
    p = Project.open(a.project)
    ids = a.ids or None
    svg = contact.contact_sheet_svg(p, ids)
    out = Path(a.output)
    if out.suffix.lower() == ".png":
        contact.write_png(svg, out, scale=a.scale)
    else:
        out.write_text(svg, "utf-8")
    n = len(ids) if ids else len(p.manifest.forms)
    print(f"wrote {out}: {n} forms")


def cmd_review(a):
    from .catalog import REVIEW_STATES
    p = Project.open(a.project)
    if a.form not in p.manifest.forms:
        raise ProjectError(f"No form {a.form}")
    if a.status not in REVIEW_STATES:
        raise ProjectError(f"Status must be one of {', '.join(REVIEW_STATES)}")
    form = p.manifest.forms[a.form]
    form.review = a.status
    if a.note is not None:
        form.review_note = a.note
    print(f"{form.id}: review={form.review}  {form.review_note}  (saved {p.save()})")


def cmd_edit(a):
    from .editor import run
    return run(a.project, a.glyph)


def cmd_svg(a):
    svg = Project.open(a.project).preview_svg(a.glyph)
    _write_or_print(svg, a.output)


def cmd_export(a):
    report = export_ttf(Project.open(a.project), a.output)
    _print_report(report)


def cmd_inspect(a):
    _print_report(inspect_font(a.font))


def cmd_render(a):
    out = Path(a.output)
    if out.suffix.lower() == ".png":
        missing = render_png(a.font, a.text, out, size=a.size)
    else:
        svg, missing = render_svg(a.font, a.text, size=a.size)
        out.write_text(svg, "utf-8")
    print(f"wrote {out} from {a.font}")
    if missing:
        print("missing from this font (not rendered): " + ", ".join(missing))
        return 1


def _print_report(report):
    print(json.dumps(report, ensure_ascii=False, indent=2))


def _write_or_print(text, output):
    if output:
        Path(output).write_text(text, "utf-8")
        print(f"wrote {output}")
    else:
        print(text)


def build_parser():
    ap = argparse.ArgumentParser(prog="cjtype", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("new", help="create a project (with the starter form library)")
    s.add_argument("project")
    s.add_argument("--family", required=True)
    s.add_argument("--style", default="Regular")
    s.add_argument("--upm", type=int, default=1000)
    s.add_argument("--ascender", type=int, default=880)
    s.add_argument("--descender", type=int, default=-120)
    s.add_argument("--advance", type=int, default=1000)
    s.add_argument("--empty", action="store_true", help="no starter forms or recipes")
    s.set_defaults(func=cmd_new)

    s = sub.add_parser("lookup", help="Cangjie code, character or U+ scalar → candidates")
    s.add_argument("project")
    s.add_argument("query")
    s.set_defaults(func=cmd_lookup)

    s = sub.add_parser("compose", help="build a glyph from its recipe (or --layout) and save")
    s.add_argument("project")
    s.add_argument("query", help="code such as EII, character, or U+ scalar")
    s.add_argument("--pick", help="candidate character or scalar when a code is ambiguous")
    s.add_argument("--layout", help="manual prefix expression, e.g. ⿰E01D00 or ⿰氵戔")
    s.add_argument("--code", help="Cangjie code to index a manual recipe under")
    s.add_argument("--reseed", action="store_true", help="discard saved placements")
    s.set_defaults(func=cmd_compose)

    s = sub.add_parser("tree", help="show construction trees with instance IDs and transforms")
    s.add_argument("project")
    s.add_argument("glyphs", nargs="*")
    s.set_defaults(func=cmd_tree)

    def scoped(s, default=edits.LOCAL):
        s.add_argument("--scope", choices=edits.SCOPES, default=default,
                       help="local: this glyph only (copy-on-write); shared: edit the shared definition")

    path_help = "instance path from `cjtype paths`, e.g. uni6DFA.2/cmp.6214.2"

    s = sub.add_parser("place", help="move/scale/set one instance's transform")
    s.add_argument("project")
    s.add_argument("glyph", help="root glyph: character, U+ scalar or glyph ID")
    s.add_argument("path", help=path_help)
    s.add_argument("--dx", type=float, default=0.0, help="in the root glyph's units")
    s.add_argument("--dy", type=float, default=0.0)
    s.add_argument("--sx", type=float)
    s.add_argument("--sy", type=float)
    s.add_argument("--matrix", type=float, nargs=6, metavar=("XX", "XY", "YX", "YY", "DX", "DY"),
                   help="replace the transform outright, then apply scale and dx/dy")
    scoped(s)
    s.set_defaults(func=cmd_place)

    s = sub.add_parser("paths", help="list instance paths below a glyph")
    s.add_argument("project")
    s.add_argument("glyph")
    s.set_defaults(func=cmd_paths)

    s = sub.add_parser("points", help="list outline points of the form at a path")
    s.add_argument("project")
    s.add_argument("glyph")
    s.add_argument("path", nargs="?", default="", help=path_help + " (empty: the glyph itself)")
    s.set_defaults(func=cmd_points)

    s = sub.add_parser("move-points", help="move outline points (handles follow on-curve points)")
    s.add_argument("project")
    s.add_argument("glyph")
    s.add_argument("path", help=path_help)
    s.add_argument("--points", required=True, help="contour:point list, e.g. 1:6,1:7")
    s.add_argument("--dx", type=float, default=0.0, help="in the root glyph's units")
    s.add_argument("--dy", type=float, default=0.0)
    scoped(s)
    s.set_defaults(func=cmd_move_points)

    s = sub.add_parser("localize", help="copy shared parts on a path so they belong to this glyph only")
    s.add_argument("project")
    s.add_argument("glyph")
    s.add_argument("path", help=path_help)
    s.add_argument("--leaf", action="store_true", help="also copy the selected outline itself")
    s.set_defaults(func=cmd_localize)

    s = sub.add_parser("impact", help="show which characters an edit would affect")
    s.add_argument("project")
    s.add_argument("glyph")
    s.add_argument("path", nargs="?", default="")
    s.add_argument("--outline", action="store_true", help="an outline edit (default: placement)")
    scoped(s, default=edits.SHARED)
    s.set_defaults(func=cmd_impact)

    s = sub.add_parser("replace", help="rebind an instance to another form or component")
    s.add_argument("project")
    s.add_argument("glyph")
    s.add_argument("path", help=path_help)
    s.add_argument("new", help="form ID, glyph ID or alias character")
    scoped(s)
    s.set_defaults(func=cmd_replace)

    s = sub.add_parser("unicode", help="assign or clear a glyph's Unicode scalar")
    s.add_argument("project")
    s.add_argument("glyph")
    s.add_argument("scalar", help="U+XXXX, a character, or none")
    s.set_defaults(func=cmd_unicode)

    s = sub.add_parser("form-export", help="write a form's outline as SVG (viewBox = placement box)")
    s.add_argument("project")
    s.add_argument("glyph", help="form ID or glyph ID")
    s.add_argument("-o", "--output")
    s.set_defaults(func=cmd_form_export)

    s = sub.add_parser("form-import", help="replace an outline from SVG (filled shapes only)")
    s.add_argument("project")
    s.add_argument("glyph", help="form/glyph ID, or a root glyph when --path is given")
    s.add_argument("svg")
    s.add_argument("--path", default="", help="import into one occurrence: " + path_help)
    s.add_argument("--ignore-strokes", action="store_true", help="keep fills, drop strokes")
    scoped(s, default=edits.SHARED)
    s.set_defaults(func=cmd_form_import)

    s = sub.add_parser("forms", help="list the form library with Unicode and review status")
    s.add_argument("project")
    s.add_argument("query", nargs="?", help="filter by ID, key, character, letter name or example")
    s.add_argument("--review", choices=("pending", "reviewed", "needs-redraw"))
    s.set_defaults(func=cmd_forms)

    s = sub.add_parser("library", help="show or install missing catalog forms (all 114)")
    s.add_argument("project")
    s.add_argument("--install", action="store_true")
    s.add_argument("--ids", nargs="+", help="only these form IDs")
    s.set_defaults(func=cmd_library)

    s = sub.add_parser("contact-sheet", help="labelled sheet of every form (.svg, or .png with the gui extra)")
    s.add_argument("project")
    s.add_argument("-o", "--output", required=True)
    s.add_argument("--scale", type=float, default=1.0, help="PNG scale factor")
    s.add_argument("--ids", nargs="+", help="only these form IDs")
    s.set_defaults(func=cmd_contact_sheet)

    s = sub.add_parser("review", help="record a visual review of a form against the manual")
    s.add_argument("project")
    s.add_argument("form")
    s.add_argument("status", help="pending, reviewed or needs-redraw")
    s.add_argument("--note")
    s.set_defaults(func=cmd_review)

    s = sub.add_parser("edit", help="open the interactive editor (needs PySide6)")
    s.add_argument("project")
    s.add_argument("glyph", nargs="?")
    s.set_defaults(func=cmd_edit)

    s = sub.add_parser("svg", help="engine preview of one glyph as filled SVG")
    s.add_argument("project")
    s.add_argument("glyph")
    s.add_argument("-o", "--output")
    s.set_defaults(func=cmd_svg)

    s = sub.add_parser("export", help="compile encoded glyphs to a static TTF")
    s.add_argument("project")
    s.add_argument("-o", "--output", required=True)
    s.set_defaults(func=cmd_export)

    s = sub.add_parser("inspect", help="reopen a font binary and report cmap, metrics, outlines")
    s.add_argument("font")
    s.set_defaults(func=cmd_inspect)

    s = sub.add_parser("render", help="proof text from a font binary to .svg or .png")
    s.add_argument("font")
    s.add_argument("text")
    s.add_argument("-o", "--output", required=True)
    s.add_argument("--size", type=int, default=96)
    s.set_defaults(func=cmd_render)
    return ap


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.cmd == "place":
            if args.sx is not None and args.sy is None:
                args.sy = args.sx
            if args.sy is not None and args.sx is None:
                args.sx = args.sy
        return args.func(args) or 0
    except (ProjectError, ExportError, EditError, svgio.SVGImportError, ValueError, KeyError) as error:
        print(f"cjtype: error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
