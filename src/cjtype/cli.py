"""cjtype command line. Every command goes through the same Project/engine API the editor will use."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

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
    print(f"Created {a.project} ({p.revision}) with forms: {', '.join(p.manifest.forms) or 'none'}")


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


def cmd_place(a):
    p = Project.open(a.project)
    matrix = a.matrix
    t = p.place(a.glyph, a.instance, translate=(a.dx, a.dy),
                scale=(a.sx, a.sy) if a.sx is not None or a.sy is not None else None,
                matrix=matrix)
    users = p.users_of(p.manifest.glyphs[p.glyph_id_for(a.glyph)].name)
    rev = p.save()
    print(f"{a.instance} = {t}  (saved {rev})")
    if users:
        print(f"note: this glyph is shared; the change also appears in {', '.join(users)}")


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

    s = sub.add_parser("place", help="adjust one instance's transform in its owning glyph")
    s.add_argument("project")
    s.add_argument("glyph", help="owning glyph: character, U+ scalar or glyph ID")
    s.add_argument("instance", help="instance ID from `cjtype tree`")
    s.add_argument("--dx", type=float, default=0.0)
    s.add_argument("--dy", type=float, default=0.0)
    s.add_argument("--sx", type=float)
    s.add_argument("--sy", type=float)
    s.add_argument("--matrix", type=float, nargs=6, metavar=("XX", "XY", "YX", "YY", "DX", "DY"),
                   help="replace the transform outright, then apply dx/dy/scale")
    s.set_defaults(func=cmd_place)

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
        if args.cmd == "place" and args.sx is not None and args.sy is None:
            args.sy = args.sx
        if args.cmd == "place" and args.sy is not None and args.sx is None:
            args.sx = args.sy
        return args.func(args) or 0
    except (ProjectError, ExportError, ValueError, KeyError) as error:
        print(f"cjtype: error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
