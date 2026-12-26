"""Stage 2 core: scopes, copy-on-write, undo/redo, SVG interchange, CLI parity."""
import subprocess
import sys
from pathlib import Path

import pytest
from fontTools.misc.transform import Transform

from cjtype import edits, engine, svgio
from cjtype.cli import main
from cjtype.project import Project

ROOT = Path(__file__).resolve().parents[1]
QIAN, LOWER, UPPER, WATER = "uni6DFA", ["uni6DFA.2", "cmp.6214.2"], ["uni6DFA.2", "cmp.6214.1"], ["uni6DFA.1"]


@pytest.fixture
def session(tmp_path):
    p = Project.create(tmp_path / "proj", family="Stage Two")
    h = edits.History(p)
    for code in ("EII", "DII", "ED"):
        with h.edit("compose") as tx:
            edits.compose(p, tx, p.lookup(code)[0].recipe)
    h.undo_stack.clear()
    h.dirty = False
    return p, h


def outline(p, name):
    """Flattened outline, rounded to 0.01 unit (UFO files store limited precision)."""
    return [(op, tuple((round(x, 2), round(y, 2)) for x, y in args))
            for op, args in engine.resolve(p.font, name).value]


def snapshot(p):
    return {g.name: outline(p, g.name) for g in p.font}


def shorten_lower(p, h):
    """Pull the hook end of the lower 戈 in 淺 up and left (local outline edit)."""
    leaf = p.font[edits.leaf_name(p, QIAN, LOWER)]
    pts = [(ci, pi) for ci, c in enumerate(leaf.contours) for pi, pt in enumerate(c.points)
           if pt.x > 780 and pt.y < 120]
    assert pts
    with h.edit("shorten") as tx:
        return edits.move_points(p, tx, QIAN, LOWER, pts, -40, 50, edits.LOCAL)


def test_paths_and_description(session):
    p, _ = session
    assert edits.describe(p, QIAN, LOWER) == "淺 › 戔 (cmp.6214) › 戈 (I00)"
    assert list(edits.instance_paths(p, QIAN)) == [WATER, ["uni6DFA.2"], UPPER, LOWER]
    assert edits.leaf_name(p, QIAN, LOWER) == "I00"
    t = edits.composed(p, QIAN, LOWER)
    outer = Transform(*p.font[QIAN].components[1].transformation)
    inner = Transform(*p.font["cmp.6214"].components[1].transformation)
    assert t.transformPoint((500, 500)) == pytest.approx(outer.transform(inner).transformPoint((500, 500)))


def test_impact_by_scope(session):
    p, _ = session
    assert edits.impact(p, QIAN, LOWER, edits.LOCAL, outline=True) == ["淺"]
    assert edits.impact(p, QIAN, LOWER, edits.SHARED, outline=True) == ["棧", "淺"]
    assert edits.impact(p, QIAN, WATER, edits.SHARED, outline=True) == ["沐", "淺"]
    assert edits.impact(p, "E01", [], edits.LOCAL, outline=True) == ["沐", "淺"]


def test_acceptance_move_water_shorten_lower_ge_undo_redo_reopen(session):
    p, h = session
    before = snapshot(p)
    with h.edit("move water") as tx:
        edits.translate_instance(p, tx, QIAN, WATER, -18, 0, edits.LOCAL)
    edited = shorten_lower(p, h)

    def check(project):
        assert edits.leaf_name(project, QIAN, LOWER) == edited
        assert edits.leaf_name(project, QIAN, UPPER) == "I00", "sibling stays shared"
        assert outline(project, edited) != before["I00"]
        for name in ("I00", "cmp.6214", "uni68E7", "uni6C90", "E01"):
            assert outline(project, name) == before[name], f"{name} must keep its outline"
        assert [c.baseGlyph for c in project.font["cmp.6214"].components] == ["I00", "I00"]
        assert project.font[QIAN].components[0].transformation[4] == pytest.approx(0.179 - 18, abs=0.01)
        assert project.font[QIAN].components[0].baseGlyph == "E01", "placement needs no copy"

    check(p)
    assert h.undo() == "shorten"
    assert edits.leaf_name(p, QIAN, LOWER) == "I00"
    assert not [g.name for g in p.font if ".loc" in g.name]
    assert not [r for r in p.manifest.glyphs.values() if r.origin == "local"]
    assert h.undo() == "move water"
    assert snapshot(p) == before
    assert h.redo() == "move water" and h.redo() == "shorten"
    check(p)
    p.save()
    check(Project.open(p.root))


def test_local_placement_of_nested_instance_copies_only_the_owner(session):
    p, h = session
    with h.edit("move lower") as tx:
        edits.translate_instance(p, tx, QIAN, LOWER, 0, -20, edits.LOCAL)
    assert p.font[QIAN].components[1].baseGlyph == "cmp.6214.loc1"
    assert edits.leaf_name(p, QIAN, LOWER) == "I00", "outline stays shared"
    assert p.font["uni68E7"].components[1].baseGlyph == "cmp.6214"


def test_second_local_edit_reuses_private_copies(session):
    p, h = session
    a = shorten_lower(p, h)
    b = shorten_lower(p, h)
    assert a == b == "I00.loc1"
    assert sorted(g.name for g in p.font if ".loc" in g.name) == ["I00.loc1", "cmp.6214.loc1"]


def test_shared_edit_updates_all_users_and_local_copies_stay(session):
    p, h = session
    shorten_lower(p, h)
    local_before = outline(p, "I00.loc1")
    cache = engine.PreviewCache(p.font)
    for g in p.font:
        cache.get(g.name)
    qian_before, zhan_before = outline(p, QIAN), outline(p, "uni68E7")
    with h.edit("shared") as tx:
        edits.move_points(p, tx, QIAN, UPPER, [(0, 0)], 0, 30, edits.SHARED)
    stale = cache.invalidate(h.undo_stack[-1].names)
    assert {"I00", "cmp.6214", "cmp.6214.loc1", QIAN, "uni68E7"} <= stale
    assert "uni6C90" in cache, "沐 does not use 戈 and keeps its cached preview"
    assert outline(p, "uni68E7") != zhan_before and outline(p, QIAN) != qian_before
    assert outline(p, "I00.loc1") == local_before


def test_component_replacement_and_cycle_guard(session):
    p, h = session
    with h.edit("replace") as tx:
        edits.replace_component(p, tx, QIAN, LOWER, "D00", edits.LOCAL)
    assert edits.leaf_name(p, QIAN, LOWER) == "D00"
    assert edits.leaf_name(p, QIAN, UPPER) == "I00"
    with pytest.raises(edits.EditError):
        with h.edit("cycle") as tx:
            edits.replace_component(p, tx, "cmp.6214", ["cmp.6214.1"], "uni68E7", edits.SHARED)
    assert p.validate() == []
    h.undo()
    assert edits.leaf_name(p, QIAN, LOWER) == "I00"


def test_unicode_assignment_is_undoable_and_checked(session):
    p, h = session
    with pytest.raises(edits.EditError, match="already assigned"):
        with h.edit("u") as tx:
            edits.assign_unicode(p, tx, "uni6C90", 0x6DFA)
    with h.edit("u") as tx:
        edits.assign_unicode(p, tx, "uni6C90", 0x2A6D6)
    assert p.font["uni6C90"].unicodes == [0x2A6D6]
    h.undo()
    assert p.font["uni6C90"].unicodes == [0x6C90]


def test_invalid_edit_is_rolled_back(session):
    p, h = session
    before = snapshot(p)
    with pytest.raises(edits.EditError, match="rejected"):
        with h.edit("bad") as tx:
            tx.touch("E01")
            p.font["E01"].unicodes = [0x6DFA]
    assert snapshot(p) == before and not h.undo_stack


# ---------- SVG interchange ----------

def test_svg_round_trip_keeps_counter(session):
    p, _ = session
    box = p.box_of("R00")
    svg = svgio.write_svg(engine.resolve(p.font, "R00"), box)
    rec = svgio.read_svg(svg, box)
    assert engine.contour_count(rec) == 2
    assert engine.bounds(rec) == engine.bounds(engine.resolve(p.font, "R00"))


def test_svg_viewbox_groups_transforms_and_evenodd():
    svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="10 10 100 100">
      <g transform="translate(10 10)"><g transform="scale(2)">
        <path fill-rule="evenodd" d="M0 0H50V50H0Z M10 10H40V40H10Z"/>
      </g></g></svg>"""
    rec = svgio.read_svg(svg, (0, 0, 1000, 1000))
    assert engine.contour_count(rec) == 2, "evenodd inner square becomes a counter"
    assert engine.bounds(rec) == (0, 0, 1000, 1000)


def test_svg_strokes_and_text_are_refused_with_guidance():
    legacy = subprocess.run([sys.executable, str(ROOT / "legacy" / "fontmaker.py"), "eii"],
                            capture_output=True, text=True, check=True).stdout
    with pytest.raises(svgio.SVGImportError, match="Stroke to Path"):
        svgio.read_svg(legacy, (0, 0, 1000, 1000))
    with pytest.raises(svgio.SVGImportError, match="Object to Path"):
        svgio.read_svg('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><text>口</text></svg>',
                       (0, 0, 1000, 1000))
    both = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
            '<rect width="5" height="5" stroke="red" stroke-width="1"/></svg>')
    with pytest.raises(svgio.SVGImportError):
        svgio.read_svg(both, (0, 0, 1000, 1000))
    assert engine.contour_count(svgio.read_svg(both, (0, 0, 1000, 1000), ignore_strokes=True)) == 1


# ---------- CLI parity ----------

def test_cli_local_edit_flow(tmp_path, capsys):
    proj = str(tmp_path / "p")
    main(["new", proj, "--family", "CLI"])
    for code in ("EII", "DII"):
        main(["compose", proj, code])
    assert main(["impact", proj, "淺", "uni6DFA.2/cmp.6214.2", "--outline"]) == 0
    assert "棧 淺" in capsys.readouterr().out
    assert main(["move-points", proj, "淺", "uni6DFA.2/cmp.6214.2", "--points", "2:0", "--dy", "40"]) == 0
    q = Project.open(proj)
    assert edits.leaf_name(q, QIAN, LOWER) == "I00.loc1"
    assert q.font["uni68E7"].components[1].baseGlyph == "cmp.6214"
    svg = tmp_path / "kou.svg"
    assert main(["form-export", proj, "R00", "-o", str(svg)]) == 0
    assert main(["form-import", proj, "D00", str(svg)]) == 0
    assert len(Project.open(proj).font["D00"].contours) == 2
    assert main(["form-import", proj, "D00", str(ROOT / "tests" / "data" / "stroked.svg")]) == 1
