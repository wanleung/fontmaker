"""Stage 2 acceptance through the editor UI (offscreen Qt, simulated mouse/keys)."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from cjtype import edits, engine  # noqa: E402
from cjtype.editor import Editor  # noqa: E402
from cjtype.project import Project  # noqa: E402

QIAN, LOWER, UPPER, WATER = "uni6DFA", ["uni6DFA.2", "cmp.6214.2"], ["uni6DFA.2", "cmp.6214.1"], ["uni6DFA.1"]
SHOTS = os.environ.get("CJTYPE_SCREENSHOTS")


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def editor(app, tmp_path):
    p = Project.create(tmp_path / "proj", family="Editor Test")
    for code in ("EII", "DII", "ED"):
        p.compose(p.lookup(code)[0].recipe)
    p.save()
    w = Editor(Project.open(p.root), "淺")
    w.resize(1300, 860)
    w.show()
    app.processEvents()
    w.canvas.fit()
    app.processEvents()
    yield w
    w.s.history.dirty = False
    w.close()


def outline(p, name):
    return [(op, tuple((round(x, 2), round(y, 2)) for x, y in args))
            for op, args in engine.resolve(p.font, name).value]


def inside(canvas, path):
    """A screen point inside the outline at path."""
    shape = dict((tuple(k), v) for k, v in canvas.s.leaf_items())[tuple(path)]
    box = shape.boundingRect()
    for i in range(1, 40):
        for j in range(1, 40):
            fp = QPointF(box.left() + box.width() * i / 40, box.bottom() - box.height() * j / 40)
            if shape.contains(fp) and canvas.hit_path(canvas.to_screen(fp.x(), fp.y())) == path:
                return canvas.to_screen(fp.x(), fp.y()).toPoint()
    raise AssertionError(f"no visible point inside {path}")


def drag(canvas, start: QPoint, delta: QPoint, modifiers=Qt.NoModifier):
    QTest.mousePress(canvas, Qt.LeftButton, modifiers, start)
    for k in range(1, 5):
        QTest.mouseMove(canvas, start + delta * (k / 4))
    QTest.mouseRelease(canvas, Qt.LeftButton, modifiers, start + delta)
    QApplication.processEvents()


def shot(w, name):
    if SHOTS:
        os.makedirs(SHOTS, exist_ok=True)
        w.grab().save(os.path.join(SHOTS, name))


def test_stage2_acceptance_in_editor(editor, app):
    w, s = editor, editor.s
    p = s.project
    before = {g.name: outline(p, g.name) for g in p.font}
    shot(w, "1-open.png")

    # 1. Move 氵 in 淺 by dragging it on the canvas.
    start = inside(w.canvas, WATER)
    QTest.mouseClick(w.canvas, Qt.LeftButton, Qt.NoModifier, start)
    assert s.path == WATER
    assert "氵 (E01)" in w.path_label.text()
    x0 = p.font[QIAN].components[0].transformation[4]
    drag(w.canvas, start, QPoint(-12, 0))
    moved = p.font[QIAN].components[0].transformation[4] - x0
    assert moved == pytest.approx(-12 / w.canvas.zoom, abs=0.5)
    assert s.history.undo_stack[-1].label == "move", "one drag is one undo step"

    # 2. Select the lower 戈 from the tree, switch to points, keep Local scope.
    w.s.select(LOWER)
    w.set_tool("points")
    assert "淺 › 戔 (cmp.6214) › 戈 (I00)" == w.path_label.text()
    assert w.scope_label.text().endswith(": 淺")
    w.set_scope(edits.SHARED)
    assert "棧 淺" in w.scope_label.text(), "shared scope lists every affected character"
    w.set_scope(edits.LOCAL)

    # Rubber-band the end of the hook and drag it up and left: shorten it.
    pts = [(ci, pi, sp) for ci, pi, sp, _ in w.canvas._screen_points()]
    leaf = p.font["I00"]
    hook = [sp for ci, pi, sp in pts if leaf.contours[ci].points[pi].x > 780 and leaf.contours[ci].points[pi].y < 120]
    xs, ys = [q.x() for q in hook], [q.y() for q in hook]
    band_a = QPoint(int(min(xs)) - 3, int(min(ys)) - 3)
    band_b = QPoint(int(max(xs)) + 3, int(max(ys)) + 3)
    drag(w.canvas, band_a, band_b - band_a)
    assert len(s.points) >= len(hook)
    target = next(sp for ci, pi, sp in pts if (ci, pi) in s.points).toPoint()
    drag(w.canvas, target, QPoint(-15, -20))
    QTest.keyClick(w.canvas, Qt.Key_Up)  # keyboard nudge, its own undo step
    app.processEvents()
    shot(w, "2-shortened.png")

    def check(project):
        assert edits.leaf_name(project, QIAN, LOWER) == "I00.loc1"
        assert edits.leaf_name(project, QIAN, UPPER) == "I00", "sibling 戈 stays shared"
        assert outline(project, "I00.loc1") != before["I00"]
        for name in ("I00", "cmp.6214", "uni68E7", "uni6C90", "E01"):
            assert outline(project, name) == before[name], f"{name} must keep its outline"

    check(p)
    assert "I00.loc1" in w.path_label.text()

    # 3. Undo all three steps, then redo them, through the toolbar actions.
    w.a_undo.trigger(); w.a_undo.trigger(); w.a_undo.trigger()
    assert {g.name: outline(p, g.name) for g in p.font} == before
    w.a_redo.trigger(); w.a_redo.trigger(); w.a_redo.trigger()
    check(p)

    # 4. Save from the editor, then reopen the project from disk.
    QTest.keySequence(w, "Ctrl+S")
    app.processEvents()
    assert not s.history.dirty
    check(Project.open(p.root))
    shot(w, "3-saved.png")


def test_shared_edit_asks_first_and_can_be_declined(editor, monkeypatch):
    w, s = editor, editor.s
    p = s.project
    s.select(UPPER)
    w.set_tool("points")
    w.set_scope(edits.SHARED)
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.No)
    s.points = {(0, 0)}
    before = outline(p, "I00")
    w.canvas.nudge(0, 10)
    assert asked and "棧 淺" in asked[0]
    assert outline(p, "I00") == before, "declined shared edit changes nothing"
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    w.canvas.nudge(0, 10)
    assert outline(p, "I00") != before


def test_search_composes_and_proof_marks_missing(editor):
    w = editor
    w.search.setText("EII")
    assert "淺" in w.results.item(0).text()
    w.search.setText("淡")
    assert "missing" in w.results.item(0).text()
    w.proof_text.setText("淺淡")
    assert w.proof.glyph_for("淺") == QIAN and w.proof.glyph_for("淡") is None
    w.palette_filter.setText("戈")
    assert any("I00" in w.palette.item(i).text() for i in range(w.palette.count()))


def test_svg_import_into_selected_form_locally(editor, tmp_path):
    w, s = editor, editor.s
    svg = tmp_path / "box.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
                   '<path fill-rule="evenodd" d="M0 0H10V10H0Z M3 3H7V7H3Z"/></svg>', "utf-8")
    s.select(WATER)
    w.import_svg(str(svg))
    assert edits.leaf_name(s.project, QIAN, WATER) == "E01.loc1"
    assert len(s.project.font["E01.loc1"].contours) == 2
    assert len(s.project.font["E01"].contours) == 3, "library form untouched"
    out = tmp_path / "out.svg"
    w.export_svg(str(out))
    assert "<path" in out.read_text("utf-8")
