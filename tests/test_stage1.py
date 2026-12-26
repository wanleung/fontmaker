import json
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from fontTools.misc.transform import Transform
from fontTools.ttLib import TTFont
from ufoLib2.objects import Component

from cjtype import edits, engine
from cjtype.cli import main
from cjtype.export import ExportError, export_ttf
from cjtype.geometry import fit_transform
from cjtype.project import Project, ProjectError
from cjtype.proof import render_png, render_svg

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def project(tmp_path):
    return Project.create(tmp_path / "proj", family="Test Sans")


def composed(project, *codes):
    for code in codes:
        project.compose(project.lookup(code)[0].recipe)
    project.save()
    return project


# ---------- legacy CLI ----------

@pytest.mark.parametrize("code", ["AB", "AA", "DD", "DDD", "AAA", "RRR", "RAA", "DA", "DBB",
                                  "II", "EII", "ED", "a", "氵", "⿰ab"])
def test_legacy_fontmaker_samples_still_run(code):
    out = subprocess.run([sys.executable, str(ROOT / "legacy" / "fontmaker.py"), code],
                         capture_output=True, text=True, check=True).stdout
    assert ET.fromstring(out).tag.endswith("svg")


# ---------- model and engine ----------

def test_fit_transform_maps_box_onto_slot():
    t = fit_transform((50, -70, 330, 830), (50, -70, 320, 830))
    assert t.transformPoint((50, -70)) == pytest.approx((50, -70))
    assert t.transformPoint((330, 830)) == pytest.approx((320, 830))


def test_eii_lookup_and_nested_tree(project):
    [candidate] = project.lookup("eii")
    assert (candidate.char, candidate.scalar) == ("淺", "U+6DFA")
    result = project.compose(candidate.recipe)
    assert result.built == ["cmp.6214", "uni6DFA"]
    qian = project.font["uni6DFA"]
    assert qian.unicodes == [0x6DFA]
    assert [c.baseGlyph for c in qian.components] == ["E01", "cmp.6214"]
    jian = project.font["cmp.6214"]
    assert [c.baseGlyph for c in jian.components] == ["I00", "I00"]
    t1, t2 = (tuple(c.transformation) for c in jian.components)
    assert t1 != t2, "the two 戈 instances are placed separately"


def test_nested_transforms_compose(project):
    composed(project, "EII")
    flat = engine.resolve(project.font, "uni6DFA")
    assert engine.contour_count(flat) == 3 + 5 + 5
    # A point of the lower 戈 goes through both the 戔 instance and the 淺 instance.
    outer = Transform(*project.font["uni6DFA"].components[1].transformation)
    inner = Transform(*project.font["cmp.6214"].components[1].transformation)
    p = (500, 500)
    expected = outer.transformPoint(inner.transformPoint(p))
    assert outer.transform(inner).transformPoint(p) == pytest.approx(expected)
    xmin, ymin, xmax, ymax = engine.bounds(flat)
    assert 0 <= xmin < 100 and xmax <= 1000 and ymin >= -120 and ymax <= 880


def test_component_reuse_between_glyphs(project):
    composed(project, "EII", "ED")
    assert project.users_of("E01") == ["uni6C90", "uni6DFA"]
    assert project.users_of("cmp.6214") == ["uni6DFA"]


def test_ids_and_references_are_validated(project):
    composed(project, "EII")
    project.font["uni6DFA"].components.append(Component("nope", identifier="uni6DFA.9"))
    assert any("missing component nope" in e for e in project.validate())
    with pytest.raises(ProjectError):
        project.save()


def test_duplicate_instance_ids_rejected(project):
    composed(project, "EII")
    project.font["uni6DFA"].components[1].identifier = "uni6DFA.1"
    assert any("duplicate instance IDs" in e for e in project.validate())


def test_cycles_rejected(project):
    composed(project, "EII")
    project.font["I00"].components.append(Component("uni6DFA", identifier="I00.1"))
    assert any("cycle" in e for e in project.validate())
    with pytest.raises(engine.CycleError):
        engine.resolve(project.font, "uni6DFA")


def test_unicode_collision_rejected(project):
    composed(project, "EII")
    project.font["E01"].unicodes = [0x6DFA]
    assert any("Unicode collision U+6DFA" in e for e in project.validate())


def test_manual_recipe_cannot_steal_assigned_scalar(project):
    composed(project, "EII")
    project.font["uni6DFA"].unicodes = []
    project.font["D00"].unicodes = [0x6C90]
    with pytest.raises(ProjectError, match="already assigned"):
        project.compose(project.lookup("ED")[0].recipe)


# ---------- persistence ----------

def test_save_reopen_recovers_tree_and_edits(project):
    composed(project, "EII")
    with edits.History(project).edit("move") as tx:
        edits.translate_instance(project, tx, "uni6DFA", ["uni6DFA.1"], -12, 0)
    project.save()
    before = project.tree("淺")
    reopened = Project.open(project.root)
    assert reopened.tree("淺") == before
    assert reopened.font["uni6DFA"].components[0].transformation[4] == pytest.approx(0.179 - 12, abs=0.01)
    # Recomposing keeps saved placements unless reseeded.
    result = reopened.compose("r.6DFA.EII")
    assert result.kept == ["uni6DFA"]
    assert reopened.tree("淺") == before


def test_interrupted_save_leaves_last_good_revision(project, monkeypatch):
    composed(project, "EII")
    good = project.revision
    with edits.History(project).edit("move") as tx:
        edits.translate_instance(project, tx, "uni6DFA", ["uni6DFA.1"], 50, 0)
    import cjtype.project as mod
    real = mod._write_text

    def crash(path, text):
        if path.name == "COMPLETE":
            raise OSError("power cut")
        real(path, text)

    monkeypatch.setattr(mod, "_write_text", crash)
    with pytest.raises(OSError):
        project.save()
    reopened = Project.open(project.root)
    assert reopened.revision == good
    assert reopened.font["uni6DFA"].components[0].transformation[4] == pytest.approx(0.179, abs=0.01)


def test_lost_current_pointer_falls_back_to_newest_complete(project):
    composed(project, "EII")
    (project.root / "CURRENT").unlink()
    assert Project.open(project.root).revision == project.revision


def test_manifest_has_no_absolute_paths(project):
    composed(project, "EII")
    text = (project.root / "revisions" / project.revision / "manifest.json").read_text("utf-8")
    assert str(project.root) not in text
    data = json.loads(text)
    assert "uni6DFA" in data["glyphs"] and "E01" in data["forms"]


# ---------- binary font ----------

def test_export_ttf_contains_qian_and_renders_without_fallback(project, tmp_path):
    composed(project, "EII", "ED")
    out = tmp_path / "out" / "test.ttf"
    report = export_ttf(project, out)
    font = TTFont(str(out))
    cmap = font.getBestCmap()
    assert cmap[0x6DFA] == "uni6DFA" and cmap[0x6C90] == "uni6C90"
    assert font.getGlyphOrder()[0] == ".notdef"
    assert font["glyf"]["uni6DFA"].numberOfContours > 0
    assert report["glyphs"]["U+6DFA"]["advance"] == 1000
    svg, missing = render_svg(out, "淺沐")
    assert missing == [] and svg.count("<path") == 2
    _, missing = render_svg(out, "淺淡")
    assert missing == ["U+6DE1"]
    png = tmp_path / "p.png"
    assert render_png(out, "淺", png) == [] and png.stat().st_size > 0


def test_counter_survives_export(project, tmp_path):
    project.add_manual_recipe("口", "R00")
    project.compose("r.53E3.manual")
    out = tmp_path / "kou.ttf"
    export_ttf(project, out)
    glyph = TTFont(str(out))["glyf"]["uni53E3"]
    assert glyph.numberOfContours == 2  # outer + counter


def test_supplementary_plane_scalar(project, tmp_path):
    project.add_manual_recipe("U+20000", "⿰E01R00", code="ER")
    project.compose("r.20000.manual")
    out = tmp_path / "smp.ttf"
    report = export_ttf(project, out)
    font = TTFont(str(out))
    assert font.getBestCmap()[0x20000] == "u20000"
    assert 12 in report["cmap_formats"]
    assert project.lookup("ER")[0].scalar == "U+20000"


def test_manual_expression_with_alias_characters(project):
    recipe = project.add_manual_recipe("沐", "⿰氵木")
    assert recipe.layout["share"] == 0.3
    assert [c["ref"] for c in recipe.layout["children"]] == ["E01", "D00"]
    with pytest.raises(ProjectError):
        project.parse_expression("⿰氵")


def test_export_refuses_empty_font(project, tmp_path):
    with pytest.raises(ExportError):
        export_ttf(project, tmp_path / "x.ttf")


def test_cli_end_to_end(tmp_path, capsys):
    proj, ttf = tmp_path / "p", tmp_path / "q.ttf"
    assert main(["new", str(proj), "--family", "CLI Test"]) == 0
    assert main(["compose", str(proj), "EII"]) == 0
    assert main(["place", str(proj), "淺", "uni6DFA.2", "--dx", "-10"]) == 0
    assert main(["export", str(proj), "-o", str(ttf)]) == 0
    assert main(["render", str(ttf), "淺", "-o", str(tmp_path / "q.svg")]) == 0
    assert main(["render", str(ttf), "淺淡", "-o", str(tmp_path / "r.svg")]) == 1
    assert "U+6DFA" in capsys.readouterr().out
