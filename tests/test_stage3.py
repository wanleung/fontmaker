"""Stage 3: the full 114-form library, its evidence, review status and contact sheet."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from cjtype import catalog, contact, edits, engine
from cjtype.cli import main
from cjtype.project import Project, ProjectError

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def library(tmp_path_factory):
    return Project.create(tmp_path_factory.mktemp("lib") / "p", family="Library Test")


def test_catalog_has_24_roots_and_90_auxiliary_forms_with_distinct_ids():
    entries = catalog.entries()
    ids = [e["id"] for e in entries]
    assert len(ids) == len(set(ids)) == 114
    roots = [e for e in entries if e["role"] == "root"]
    assert [e["key"] for e in roots] == list("ABCDEFGHIJKLMNOPQRSTUVWY")
    assert sum(e["role"] == "auxiliary" for e in entries) == 90
    for e in entries:
        assert e["manual"]["line"] > 0 and e["examples"], e["id"]


def test_catalog_is_reproducible_from_local_sources():
    path = ROOT / "src" / "cjtype" / "data" / "catalog.json"
    before = path.read_text("utf-8")
    subprocess.run([sys.executable, str(ROOT / "tools" / "build_catalog.py")], check=True, capture_output=True)
    assert path.read_text("utf-8") == before


def test_every_form_is_drawn_closed_and_inside_the_em(library):
    p = library
    assert len(p.manifest.forms) == 114
    face = p.manifest.face
    for fid, form in p.manifest.forms.items():
        rec = engine.resolve(p.font, form.glyph)
        assert engine.contour_count(rec) > 0, f"{fid} has no artwork"
        assert all(op != "endPath" for op, _ in rec.value), f"{fid} has an open contour"
        x0, y0, x1, y1 = engine.bounds(rec)
        assert face[0] - 40 <= x0 and x1 <= face[2] + 40 and face[1] - 40 <= y0 and y1 <= face[3] + 40, fid
        assert p.manifest.glyphs[form.glyph].box, f"{fid} needs a placement box"


def test_distinct_forms_sharing_a_unicode_stay_distinct(library):
    p = library
    e02, e03 = p.manifest.forms["E02"], p.manifest.forms["E03"]
    assert e02.unicode_ref.scalar == e03.unicode_ref.scalar == "U+6C3A"
    assert e03.unicode_ref.confidence == "ids-substitute"
    assert e02.glyph != e03.glyph
    assert engine.svg_path(engine.resolve(p.font, "E02")) != engine.svg_path(engine.resolve(p.font, "E03"))
    with pytest.raises(ProjectError, match="E02, E03"):
        p.resolve_ref("氺")


def test_unresolved_unicode_does_not_block_drawing_or_use(library, tmp_path):
    p = library
    unresolved = [f for f in p.manifest.forms.values() if f.unicode_ref and f.unicode_ref.confidence == "unresolved"]
    assert len(unresolved) == 16
    for f in unresolved:
        assert engine.contour_count(engine.resolve(p.font, f.glyph)) > 0
        assert "inferred" in f.review_note
    q = Project.create(tmp_path / "q", family="Use")
    q.add_manual_recipe("U+2A6D6", "⿰F02D00")
    q.compose("r.2A6D6.manual")
    assert [c.baseGlyph for c in q.font["u2A6D6"].components] == ["F02", "D00"]


def test_evidence_and_review_status(library):
    p = library
    j01 = p.manifest.forms["J01"]
    assert j01.definition == "“十”的變形"
    assert j01.evidence["manual"]["glyph_cell"] == "で" and "kana" in j01.evidence["manual"]["glyph_cell_note"]
    assert j01.evidence["manual"]["note"]["number"] == 9
    assert j01.evidence["illustration"].startswith("https://commons.wikimedia.org/")
    assert all(f.review == "pending" for f in p.manifest.forms.values())
    assert p.manifest.forms["H00"].name == "斜"


def test_contact_sheet_lists_all_114(library, tmp_path):
    svg = contact.contact_sheet_svg(library)
    for fid in catalog.ids():
        assert f">{fid}  " in svg, fid
    assert svg.count('fill="#111"') == 114, "one artwork path per form"
    assert "catalogued 114 · drawn 114 · visually reviewed 0" in svg
    pytest.importorskip("PySide6")
    png = tmp_path / "sheet.png"
    contact.write_png(svg, png, scale=0.5)
    assert png.stat().st_size > 10_000


def test_cli_library_review_and_old_projects(tmp_path, capsys):
    proj = tmp_path / "old"
    p = Project.create(proj, family="Old", starter=False)
    assert p.manifest.forms == {}
    assert main(["library", str(proj)]) == 0
    assert "0 of 114" in capsys.readouterr().out
    assert main(["library", str(proj), "--install", "--ids", "A00", "W01"]) == 0
    assert sorted(Project.open(proj).manifest.forms) == ["A00", "W01"]
    assert main(["library", str(proj), "--install"]) == 0
    assert len(Project.open(proj).manifest.forms) == 114
    assert main(["review", str(proj), "W01", "reviewed", "--note", "matches manual p.12"]) == 0
    assert main(["review", str(proj), "W01", "approved"]) == 1
    capsys.readouterr()
    assert main(["forms", str(proj), "--review", "reviewed"]) == 0
    out = capsys.readouterr().out
    assert "W01" in out and "visually reviewed 1" in out
    sheet = tmp_path / "s.svg"
    assert main(["contact-sheet", str(proj), "-o", str(sheet), "--ids", "W01", "A00"]) == 0
    assert "2 forms" in sheet.read_text("utf-8")


def test_forms_are_selectable_in_the_editor(library):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from cjtype.editor import Editor
    app = QApplication.instance() or QApplication([])
    w = Editor(library)
    names = {w.palette.item(i).data(0x0100) for i in range(w.palette.count())}
    assert set(catalog.ids()) <= names
    for fid in ("F02", "E03", "Y04"):
        w.palette_filter.setText(fid)
        item = w.palette.item(0)
        w._open_component(item)
        assert w.s.root == fid and w.s.leaf_items(), fid
        assert edits.impact(w.s.project, fid, [], edits.SHARED, outline=True) == []
    w.s.history.dirty = False
    w.close()
    app.processEvents()
