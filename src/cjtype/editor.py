"""Interactive glyph editor (PySide6). All edits go through cjtype.edits.

Launch: ``cjtype edit PROJECT [CHAR]``.

Canvas: wheel zooms about the cursor, middle-drag (or Space+drag) pans.
Move tool (V): click selects the deepest form under the cursor; drag moves the
selected instance; Esc selects the parent; arrows nudge (Shift ×10).
Points tool (P): click/drag points of the selected form; Shift adds; drag on
empty space selects by rectangle; arrows nudge points. Handles follow on-curve
points. Scope (L/S): Local edits this character only (copy-on-write); Shared
edits the definition every listed character uses.
"""
from __future__ import annotations

import sys
from pathlib import Path

from fontTools.misc.transform import Transform
from fontTools.pens.recordingPen import RecordingPen
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QAction, QBrush, QColor, QFont, QKeySequence, QPainter,
                           QPainterPath, QPen, QTransform)
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDockWidget,
                               QFileDialog, QFormLayout, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMainWindow, QMessageBox, QPushButton, QToolBar,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import edits, engine, svgio
from .edits import LOCAL, SHARED, EditError
from .export import export_ttf
from .model import format_scalar, parse_scalar
from .project import Project

SELECT = QColor(30, 110, 230)
INK = QColor(40, 40, 40)
GUIDE = QColor(200, 200, 200)
OVERLAY = QColor(120, 170, 255, 70)
POINT_HIT = 7  # px


class _QPathPen:
    """fontTools pen → QPainterPath (nonzero fill)."""

    def __init__(self, path: QPainterPath):
        self.path = path

    def moveTo(self, p):
        self.path.moveTo(*p)

    def lineTo(self, p):
        self.path.lineTo(*p)

    def curveTo(self, *pts):
        if len(pts) == 3:
            self.path.cubicTo(QPointF(*pts[0]), QPointF(*pts[1]), QPointF(*pts[2]))
        else:
            from fontTools.pens.basePen import decomposeSuperBezierSegment
            for a, b, c in decomposeSuperBezierSegment(pts):
                self.path.cubicTo(QPointF(*a), QPointF(*b), QPointF(*c))

    def qCurveTo(self, *pts):
        from fontTools.pens.basePen import decomposeQuadraticSegment
        for a, b in decomposeQuadraticSegment(pts):
            self.path.quadTo(QPointF(*a), QPointF(*b))

    def closePath(self):
        self.path.closeSubpath()

    endPath = closePath


def qpath(recording, transform: Transform | None = None) -> QPainterPath:
    path = QPainterPath()
    path.setFillRule(Qt.WindingFill)
    recording.replay(_QPathPen(path))
    if transform is not None:
        path = qtransform(transform).map(path)
        path.setFillRule(Qt.WindingFill)
    return path


def qtransform(t: Transform) -> QTransform:
    return QTransform(t.xx, t.xy, t.yx, t.yy, t.dx, t.dy)


# ====================================================================== session

class Session:
    """Editor state shared by all widgets: project, history, cache, selection."""

    def __init__(self, project: Project):
        self.project = project
        self.history = edits.History(project)
        self.cache = engine.PreviewCache(project.font)
        self.root: str | None = None
        self.path: list[str] = []
        self.points: set[tuple[int, int]] = set()
        self.scope = LOCAL
        self.tool = "move"
        self.confirmed: set[str] = set()
        self.listeners = []
        self.history.listeners.append(self._changed)

    def _changed(self, names):
        self.cache.invalidate(names)
        if self.root is not None and self.root not in self.project.font:
            self.root, self.path = None, []
        self._repair_path()
        self.emit()

    def emit(self):
        for fn in list(self.listeners):
            fn()

    def _repair_path(self):
        if self.root is None:
            return
        good = []
        for iid in self.path:
            try:
                edits.chain(self.project, self.root, good + [iid])
            except EditError:
                break
            good.append(iid)
        if good != self.path:
            self.path, self.points = good, set()

    def open(self, root: str, path=None):
        self.root, self.path, self.points = root, list(path or []), set()
        self.emit()

    def select(self, path):
        if list(path) != self.path:
            self.path, self.points = list(path), set()
        self.emit()

    # ----- derived
    @property
    def leaf(self) -> str | None:
        return edits.leaf_name(self.project, self.root, self.path) if self.root else None

    def describe(self) -> str:
        return edits.describe(self.project, self.root, self.path) if self.root else ""

    def effective_scope(self) -> str:
        return SHARED if not self.path else self.scope

    def impact(self, outline: bool) -> list[str]:
        if not self.root:
            return []
        return edits.impact(self.project, self.root, self.path, self.effective_scope(), outline)

    def leaf_items(self):
        """(path, QPainterPath in root units) for every outline under root."""
        out = []
        if self.root is None:
            return out
        font = self.project.font
        if font[self.root].contours:
            own = RecordingPen()
            for contour in font[self.root].contours:
                contour.draw(own)
            out.append(([], qpath(own)))
        for path in edits.leaf_paths(self.project, self.root):
            leaf = edits.leaf_name(self.project, self.root, path)
            own = RecordingPen()
            for contour in font[leaf].contours:
                contour.draw(own)
            out.append((path, qpath(own, edits.composed(self.project, self.root, path))))
        return out


# ====================================================================== canvas

class Canvas(QWidget):
    status = Signal(str)

    def __init__(self, session: Session, confirm):
        super().__init__()
        self.s = session
        self.confirm = confirm  # callable(target, chars) -> bool
        self.zoom = 0.5
        self.offset = QPointF(60, 60)
        self.overlay = False
        self.overlay_family = ""
        self._drag = None  # dict while a mouse drag is in progress
        self._last = None
        self._band = None
        self._space = False
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumSize(420, 420)

    def sizeHint(self):
        return QSize(720, 720)

    # ----- coordinates
    def view(self) -> QTransform:
        return QTransform(self.zoom, 0, 0, -self.zoom, self.offset.x(), self.offset.y())

    def to_screen(self, x, y) -> QPointF:
        return self.view().map(QPointF(x, y))

    def to_font(self, p: QPointF) -> QPointF:
        return self.view().inverted()[0].map(QPointF(p))

    def fit(self):
        info = self.s.project.font.info
        adv = self.s.project.font[self.s.root].width if self.s.root else self.s.project.manifest.default_advance
        h = info.ascender - info.descender
        margin = 40
        self.zoom = min((self.width() - 2 * margin) / max(adv, 1), (self.height() - 2 * margin) / h)
        self.offset = QPointF((self.width() - adv * self.zoom) / 2,
                              (self.height() - h * self.zoom) / 2 + info.ascender * self.zoom)
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    # ----- painting
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), Qt.white)
        if self.s.root is None:
            p.setPen(GUIDE.darker(150))
            p.drawText(self.rect(), Qt.AlignCenter, "Search for a character or code on the left")
            return
        font = self.s.project.font
        info = font.info
        adv = font[self.s.root].width
        p.setTransform(self.view())
        cosmetic = QPen(GUIDE, 0)
        p.setPen(cosmetic)
        p.drawRect(QRectF(0, info.descender, adv, info.ascender - info.descender))
        p.drawLine(QPointF(-200, 0), QPointF(adv + 200, 0))  # baseline
        face = self.s.project.manifest.face
        p.setPen(QPen(GUIDE, 0, Qt.DashLine))
        p.drawRect(QRectF(face[0], face[1], face[2] - face[0], face[3] - face[1]))

        if self.overlay and font[self.s.root].unicodes:
            p.save()
            p.resetTransform()
            qf = QFont(self.overlay_family) if self.overlay_family else QFont()
            qf.setPixelSize(max(1, int(info.unitsPerEm * self.zoom)))
            p.setFont(qf)
            p.setPen(OVERLAY)
            base = self.to_screen(0, 0)
            p.drawText(QRectF(base.x(), base.y() - info.ascender * self.zoom,
                              adv * self.zoom, (info.ascender - info.descender) * self.zoom),
                       Qt.AlignHCenter | Qt.AlignVCenter, chr(font[self.s.root].unicodes[0]))
            p.restore()

        sel = self.s.path
        for path, shape in self.s.leaf_items():
            chosen = path[:len(sel)] == sel and (sel or path == [])
            p.fillPath(shape, QBrush(SELECT if chosen and self.s.root else INK))
        if sel:
            box = self._selection_shape().boundingRect()
            p.setPen(QPen(SELECT, 0, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(box)
        if self.s.tool == "points":
            self._paint_points(p)
        if self._band:
            p.resetTransform()
            p.setPen(QPen(SELECT, 1, Qt.DotLine))
            p.drawRect(self._band.normalized())

    def _selection_shape(self) -> QPainterPath:
        shape = QPainterPath()
        for path, item in self.s.leaf_items():
            if path[:len(self.s.path)] == self.s.path:
                shape.addPath(item)
        return shape

    def _screen_points(self):
        """[(ci, pi, QPointF screen, type)] for the selected form's outline."""
        leaf = self.s.leaf
        if leaf is None:
            return []
        t = edits.composed(self.s.project, self.s.root, self.s.path)
        out = []
        for ci, contour in enumerate(self.s.project.font[leaf].contours):
            for pi, pt in enumerate(contour.points):
                x, y = t.transformPoint((pt.x, pt.y))
                out.append((ci, pi, self.to_screen(x, y), pt.type))
        return out

    def _paint_points(self, p: QPainter):
        pts = self._screen_points()
        p.save()
        p.resetTransform()
        by_contour = {}
        for ci, pi, sp, kind in pts:
            by_contour.setdefault(ci, []).append((pi, sp, kind))
        p.setPen(QPen(QColor(150, 150, 150), 1))
        for items in by_contour.values():
            n = len(items)
            for i, (pi, sp, kind) in enumerate(items):
                if kind is None:
                    for j in ((i - 1) % n, (i + 1) % n):
                        if items[j][2] is not None:
                            p.drawLine(sp, items[j][1])
        for ci, pi, sp, kind in pts:
            picked = (ci, pi) in self.s.points
            p.setPen(QPen(Qt.black, 1))
            p.setBrush(QColor(230, 40, 40) if picked else (Qt.white if kind else QColor(200, 200, 200)))
            r = 4 if kind else 3
            if kind in ("line", "move"):
                p.drawRect(QRectF(sp.x() - r, sp.y() - r, 2 * r, 2 * r))
            else:
                p.drawEllipse(sp, r, r)
        p.restore()

    # ----- hit testing
    def hit_path(self, screen: QPointF):
        fp = self.to_font(screen)
        hits = [path for path, shape in self.s.leaf_items() if shape.contains(fp)]
        return hits[-1] if hits else None

    def hit_point(self, screen: QPointF):
        best = None
        for ci, pi, sp, kind in self._screen_points():
            d = (sp - screen).manhattanLength()
            if d <= POINT_HIT and (best is None or d < best[0]):
                best = (d, (ci, pi))
        return best[1] if best else None

    # ----- edits
    def _guard(self, outline: bool) -> bool:
        """Confirm a shared edit that reaches more than the current character."""
        if self.s.effective_scope() != SHARED:
            return True
        target = (self.s.leaf if outline else
                  (edits.owner_name(self.s.project, self.s.root, self.s.path) or self.s.root))
        chars = self.s.impact(outline)
        if len(chars) <= 1 or (target, outline) in self.s.confirmed:
            return True
        if self.confirm(target, chars):
            self.s.confirmed.add((target, outline))
            return True
        return False

    def _apply(self, label, outline, fn):
        """Run fn(tx) inside the open drag transaction, or a fresh one."""
        h = self.s.history
        try:
            if self._drag is not None:
                if self._drag.get("tx") is None:
                    if not self._guard(outline):
                        self._drag["refused"] = True
                        return
                    self._drag["tx"] = h.begin(label)
                fn(self._drag["tx"])
                self.s.cache.invalidate(self._drag["tx"].names)
                self.update()
            else:
                if not self._guard(outline):
                    return
                with h.edit(label) as tx:
                    fn(tx)
        except EditError as err:
            if self._drag is not None and self._drag.get("tx") is not None:
                h.cancel()
                self._drag["tx"] = None
            self.status.emit(str(err))

    def nudge(self, dx, dy):
        s = self.s
        if s.root is None:
            return
        if s.tool == "points" and s.points:
            self._apply("nudge points", True, lambda tx: edits.move_points(
                s.project, tx, s.root, s.path, s.points, dx, dy, s.effective_scope()))
        elif s.path:
            self._apply("nudge", False, lambda tx: edits.translate_instance(
                s.project, tx, s.root, s.path, dx, dy, s.effective_scope()))

    # ----- mouse
    def mousePressEvent(self, e):
        self.setFocus()
        pos = e.position()
        if e.button() == Qt.MiddleButton or (e.button() == Qt.LeftButton and self._space):
            self._drag = {"pan": True}
            self._last = pos
            return
        if e.button() != Qt.LeftButton or self.s.root is None:
            return
        self._last = pos
        if self.s.tool == "points":
            hit = self.hit_point(pos)
            if hit is None:
                if not (e.modifiers() & Qt.ShiftModifier):
                    self.s.points = set()
                self._band = QRectF(pos, pos)
                self._drag = {"band": True}
                self.update()
                return
            if e.modifiers() & Qt.ShiftModifier:
                self.s.points ^= {hit}
            elif hit not in self.s.points:
                self.s.points = {hit}
            self._drag = {"points": True, "tx": None}
            self.s.emit()
            return
        # move tool
        inside_selection = self.s.path and self._selection_shape().contains(self.to_font(pos))
        if not inside_selection:
            hit = self.hit_path(pos)
            self.s.select(hit if hit is not None else [])
        self._drag = {"move": True, "tx": None} if self.s.path else None

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self._drag is None or self._last is None:
            return
        delta = pos - self._last
        self._last = pos
        if self._drag.get("pan"):
            self.offset += delta
            self.update()
            return
        if self._drag.get("band"):
            self._band.setBottomRight(pos)
            self.update()
            return
        if self._drag.get("refused"):
            return
        dx, dy = delta.x() / self.zoom, -delta.y() / self.zoom
        s = self.s
        if self._drag.get("points"):
            self._apply("move points", True, lambda tx: edits.move_points(
                s.project, tx, s.root, s.path, s.points, dx, dy, s.effective_scope()))
        elif self._drag.get("move"):
            self._apply("move", False, lambda tx: edits.translate_instance(
                s.project, tx, s.root, s.path, dx, dy, s.effective_scope()))

    def mouseReleaseEvent(self, e):
        drag, self._drag = self._drag, None
        if not drag:
            return
        if drag.get("band"):
            band = self._band.normalized()
            self._band = None
            self.s.points |= {(ci, pi) for ci, pi, sp, _ in self._screen_points() if band.contains(sp)}
            self.s.emit()
            return
        if drag.get("tx") is not None:
            try:
                self.s.history.commit()
            except EditError as err:
                self.status.emit(str(err))

    def wheelEvent(self, e):
        factor = 1.15 ** (e.angleDelta().y() / 120)
        pos = e.position()
        before = self.to_font(pos)
        self.zoom = max(0.02, min(20.0, self.zoom * factor))
        after = self.to_screen(before.x(), before.y())
        self.offset += pos - after
        self.update()

    def keyPressEvent(self, e):
        step = 10 if e.modifiers() & Qt.ShiftModifier else 1
        keys = {Qt.Key_Left: (-step, 0), Qt.Key_Right: (step, 0), Qt.Key_Up: (0, step), Qt.Key_Down: (0, -step)}
        if e.key() in keys:
            self.nudge(*keys[e.key()])
        elif e.key() == Qt.Key_Escape:
            self.s.select(self.s.path[:-1])
        elif e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self._space = True
        else:
            super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self._space = False
        super().keyReleaseEvent(e)


# ====================================================================== proof

class Proof(QWidget):
    SIZES = (16, 24, 36, 72)

    def __init__(self, session: Session):
        super().__init__()
        self.s = session
        self.text = ""
        self.setMinimumHeight(sum(self.SIZES) + 12 * len(self.SIZES) + 8)

    def glyph_for(self, ch):
        u = ord(ch)
        return next((g.name for g in self.s.project.font if u in g.unicodes), None)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), Qt.white)
        info = self.s.project.font.info
        upm, asc = info.unitsPerEm, info.ascender
        y = 6
        for size in self.SIZES:
            scale = size / upm
            x = 8
            for ch in self.text:
                if ch.isspace():
                    x += size / 2
                    continue
                name = self.glyph_for(ch)
                if name is None:
                    p.setPen(QPen(QColor(220, 40, 40), 1, Qt.DashLine))
                    p.setBrush(Qt.NoBrush)
                    p.drawRect(QRectF(x + 1, y + 1, size - 2, size - 2))
                    if size >= 36:
                        p.setFont(QFont("monospace", max(6, size // 6)))
                        p.drawText(QRectF(x, y, size, size), Qt.AlignCenter, format_scalar(ord(ch)))
                    x += size
                    continue
                shape = qpath(self.s.cache.get(name),
                              Transform(scale, 0, 0, -scale, x, y + asc * scale))
                p.fillPath(shape, QBrush(SELECT if name == self.s.root else Qt.black))
                x += self.s.project.font[name].width * scale
            y += size + 12


# ====================================================================== window

class Editor(QMainWindow):
    def __init__(self, project: Project, glyph: str | None = None):
        super().__init__()
        self.s = Session(project)
        self.canvas = Canvas(self.s, self._confirm_shared)
        self.canvas.status.connect(self.flash)
        self.setCentralWidget(self.canvas)
        self._build_actions()
        self._build_docks()
        self.s.listeners.append(self.refresh)
        self.resize(1400, 900)
        if glyph:
            self.open_glyph(glyph)
        else:
            encoded = [g.name for g in project.font if g.unicodes]
            if encoded:
                self.open_glyph(sorted(encoded)[0])
        self.refresh()

    # ----- construction
    def _build_actions(self):
        tb = QToolBar("Main")
        tb.setObjectName("main-toolbar")
        self.addToolBar(tb)

        def act(text, slot, shortcut=None, checkable=False):
            a = QAction(text, self)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            a.setCheckable(checkable)
            a.triggered.connect(slot)
            tb.addAction(a)
            return a

        self.a_undo = act("Undo", self.undo, QKeySequence.Undo)
        self.a_redo = act("Redo", self.redo, QKeySequence.Redo)
        act("Save", self.save, QKeySequence.Save)
        tb.addSeparator()
        self.a_move = act("Move (V)", lambda: self.set_tool("move"), "V", True)
        self.a_points = act("Points (P)", lambda: self.set_tool("points"), "P", True)
        tb.addSeparator()
        tb.addWidget(QLabel(" Scope: "))
        self.scope_box = QComboBox()
        self.scope_box.addItem("Local — this character only", LOCAL)
        self.scope_box.addItem("Shared — every use", SHARED)
        self.scope_box.currentIndexChanged.connect(lambda i: self.set_scope(self.scope_box.itemData(i)))
        tb.addWidget(self.scope_box)
        act("Local", lambda: self.set_scope(LOCAL), "L").setVisible(False)
        act("Shared", lambda: self.set_scope(SHARED), "S").setVisible(False)
        act("Make local copy", self.make_local)
        tb.addSeparator()
        act("Import SVG…", self.import_svg)
        act("Export SVG…", self.export_svg)
        act("Export TTF…", self.export_ttf)
        tb.addSeparator()
        self.overlay_box = QCheckBox("Reference overlay")
        self.overlay_box.toggled.connect(self._toggle_overlay)
        tb.addWidget(self.overlay_box)
        act("Fit", self.canvas.fit, "F")
        self.a_move.setChecked(True)

    def _dock(self, title, widget, area):
        d = QDockWidget(title, self)
        d.setObjectName(title)
        d.setWidget(widget)
        self.addDockWidget(area, d)
        return d

    def _build_docks(self):
        # characters
        left = QWidget()
        lv = QVBoxLayout(left)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Character, U+ scalar or Cangjie code")
        self.search.textChanged.connect(self.refresh_search)
        self.search.returnPressed.connect(self._open_first)
        self.results = QListWidget()
        self.results.itemActivated.connect(self._open_result)
        lv.addWidget(QLabel("Characters"))
        lv.addWidget(self.search)
        lv.addWidget(self.results, 2)
        self.palette_filter = QLineEdit()
        self.palette_filter.setPlaceholderText("Filter by key, form ID, glyph or example")
        self.palette_filter.textChanged.connect(self.refresh_palette)
        self.palette = QListWidget()
        self.palette.itemActivated.connect(self._open_component)
        replace = QPushButton("Replace selected instance")
        replace.clicked.connect(self.replace_selected)
        lv.addWidget(QLabel("Components"))
        lv.addWidget(self.palette_filter)
        lv.addWidget(self.palette, 2)
        lv.addWidget(replace)
        self._dock("Library", left, Qt.LeftDockWidgetArea)

        # tree + inspector
        right = QWidget()
        rv = QVBoxLayout(right)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Instance", "Glyph", "Users"])
        self.tree.itemClicked.connect(lambda item: self.s.select(item.data(0, Qt.UserRole)))
        rv.addWidget(self.tree, 2)
        form = QFormLayout()
        self.path_label = QLabel()
        self.path_label.setWordWrap(True)
        self.scope_label = QLabel()
        self.scope_label.setWordWrap(True)
        form.addRow("Path", self.path_label)
        form.addRow("Affects", self.scope_label)
        grid = QGridLayout()
        self.t_fields = []
        for i, name in enumerate(("xx", "xy", "yx", "yy", "dx", "dy")):
            f = QLineEdit()
            f.setMaximumWidth(80)
            grid.addWidget(QLabel(name), i // 2, (i % 2) * 2)
            grid.addWidget(f, i // 2, (i % 2) * 2 + 1)
            self.t_fields.append(f)
        apply_t = QPushButton("Apply transform")
        apply_t.clicked.connect(self.apply_transform)
        tw = QWidget()
        tv = QVBoxLayout(tw)
        tv.setContentsMargins(0, 0, 0, 0)
        tv.addLayout(grid)
        tv.addWidget(apply_t)
        form.addRow("Transform", tw)
        self.point_label = QLabel("—")
        form.addRow("Points", self.point_label)
        urow = QHBoxLayout()
        self.unicode_field = QLineEdit()
        ub = QPushButton("Set")
        ub.clicked.connect(self.apply_unicode)
        urow.addWidget(self.unicode_field)
        urow.addWidget(ub)
        uw = QWidget()
        uw.setLayout(urow)
        form.addRow("Unicode", uw)
        arow = QHBoxLayout()
        self.advance_field = QLineEdit()
        ab = QPushButton("Set")
        ab.clicked.connect(self.apply_advance)
        arow.addWidget(self.advance_field)
        arow.addWidget(ab)
        aw = QWidget()
        aw.setLayout(arow)
        form.addRow("Advance", aw)
        rv.addLayout(form)
        self._dock("Structure", right, Qt.RightDockWidgetArea)

        # proof
        bottom = QWidget()
        bv = QVBoxLayout(bottom)
        self.proof_text = QLineEdit()
        self.proof_text.setPlaceholderText("Proof string, e.g. 淺沐棧淡")
        self.proof = Proof(self.s)
        self.proof_text.textChanged.connect(self._proof_changed)
        bv.addWidget(self.proof_text)
        bv.addWidget(self.proof)
        self._dock("Proof", bottom, Qt.BottomDockWidgetArea)
        self.proof_text.setText("".join(chr(g.unicodes[0]) for g in sorted(
            (g for g in self.s.project.font if g.unicodes), key=lambda g: g.unicodes[0])))
        self.refresh_search()
        self.refresh_palette()

    # ----- refresh
    def refresh(self):
        s = self.s
        p = s.project
        self.a_undo.setEnabled(bool(s.history.undo_stack))
        self.a_redo.setEnabled(bool(s.history.redo_stack))
        title = p.font.info.familyName or "Untitled"
        if s.root:
            g = p.font[s.root]
            label = f"{chr(g.unicodes[0])} {format_scalar(g.unicodes[0])}" if g.unicodes else s.root
            title += f" — {label}"
        self.setWindowTitle(title + (" *" if s.history.dirty else ""))
        self._refresh_tree()
        self._refresh_inspector()
        self.canvas.update()
        self.proof.update()

    def _refresh_tree(self):
        self.tree.clear()
        s = self.s
        if s.root is None:
            return
        font = s.project.font
        top = QTreeWidgetItem([s.root, edits.describe(s.project, s.root, []), ""])
        top.setData(0, Qt.UserRole, [])
        self.tree.addTopLevelItem(top)

        def add(parent_item, glyph_name, prefix):
            for comp in font[glyph_name].components:
                path = prefix + [comp.identifier]
                rec = s.project.manifest.glyph_by_name(comp.baseGlyph)
                users = s.project.users_of(comp.baseGlyph)
                item = QTreeWidgetItem([comp.identifier,
                                        f"{rec.char if rec and rec.char else ''} {comp.baseGlyph}",
                                        str(len(users)) + (" shared" if len(users) > 1 else "")])
                item.setData(0, Qt.UserRole, path)
                parent_item.addChild(item)
                if path == s.path:
                    self.tree.setCurrentItem(item)
                add(item, comp.baseGlyph, path)

        add(top, s.root, [])
        if not s.path:
            self.tree.setCurrentItem(top)
        self.tree.expandAll()
        for col in range(3):
            self.tree.resizeColumnToContents(col)

    def _refresh_inspector(self):
        s = self.s
        if s.root is None:
            self.path_label.setText("")
            self.scope_label.setText("")
            return
        outline = s.tool == "points"
        scope = s.effective_scope()
        chars = s.impact(outline)
        self.path_label.setText(s.describe())
        what = "outline of " + (s.leaf or "") if outline else "placement"
        self.scope_label.setText(f"{scope} {what}: {' '.join(chars) or '(no encoded glyph)'}")
        self.scope_label.setStyleSheet("color: #b00" if scope == SHARED and len(chars) > 1 else "")
        if s.path:
            t = edits.chain(s.project, s.root, s.path)[-1][1].transformation
            for f, v in zip(self.t_fields, t):
                f.setText(f"{v:.4g}")
        else:
            for f in self.t_fields:
                f.setText("")
        if s.points:
            leaf = s.project.font[s.leaf]
            sample = sorted(s.points)[:4]
            self.point_label.setText(", ".join(
                f"{ci}:{pi} ({leaf.contours[ci].points[pi].x:.1f}, {leaf.contours[ci].points[pi].y:.1f})"
                for ci, pi in sample) + (" …" if len(s.points) > 4 else ""))
        else:
            self.point_label.setText("—")
        g = s.project.font[s.root]
        self.unicode_field.setText(format_scalar(g.unicodes[0]) if g.unicodes else "")
        self.advance_field.setText(f"{g.width:g}")
        self.statusBar().showMessage(f"{s.describe()}   ·   {scope} scope   ·   tool: {s.tool}")

    def refresh_search(self):
        q = self.search.text().strip()
        p = self.s.project
        self.results.clear()
        rows = []
        if q:
            try:
                for c in p.lookup(q):
                    built = p.manifest.recipes[c.recipe].glyph in p.font
                    rows.append((f"{c.char}  {c.scalar}  {' '.join(p.manifest.recipes[c.recipe].codes)}  · "
                                 f"{'in project' if built else 'recipe — open to compose'}", ("recipe", c.recipe)))
            except ValueError:
                pass
            if not rows:
                try:
                    u = parse_scalar(q)
                    name = next((g.name for g in p.font if u in g.unicodes), None)
                    rows.append((f"{chr(u)}  {format_scalar(u)}  · " + ("in project" if name else
                                 "missing — no recipe (compose it with `cjtype compose --layout`)"),
                                 ("glyph", name) if name else ("none", None)))
                except ValueError:
                    pass
        else:
            for g in sorted((g for g in p.font if g.unicodes), key=lambda g: g.unicodes[0]):
                rows.append((f"{chr(g.unicodes[0])}  {format_scalar(g.unicodes[0])}  · in project",
                             ("glyph", g.name)))
        for text, data in rows:
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, data)
            self.results.addItem(item)

    def refresh_palette(self):
        q = self.palette_filter.text().strip().lower()
        m = self.s.project.manifest
        self.palette.clear()
        entries = []
        for form in m.forms.values():
            entries.append((f"{form.char} {form.id}  key {form.key}  {form.role}  e.g. {''.join(form.examples)}",
                            form.glyph, " ".join([form.id, form.key, form.char, *form.examples]).lower()))
        for rec in m.glyphs.values():
            if rec.box is not None and rec.id not in {f.glyph for f in m.forms.values()}:
                kind = f"local copy of {rec.variant_of}" if rec.variant_of else "compound"
                entries.append((f"{rec.char} {rec.id}  {kind}", rec.name, f"{rec.id} {rec.char}".lower()))
        for text, name, keys in entries:
            if q and q not in keys:
                continue
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, name)
            self.palette.addItem(item)

    # ----- commands
    def flash(self, text):
        self.statusBar().showMessage(text, 6000)

    def open_glyph(self, query):
        try:
            gid = self.s.project.glyph_id_for(query)
        except ValueError as err:
            self.flash(str(err))
            return
        self.s.open(self.s.project.manifest.glyphs[gid].name)
        self.canvas.fit()

    def _open_first(self):
        if self.results.count():
            self._open_result(self.results.item(0))

    def _open_result(self, item):
        kind, value = item.data(Qt.UserRole)
        if kind == "glyph" and value:
            self.open_glyph(value)
        elif kind == "recipe":
            recipe = self.s.project.manifest.recipes[value]
            if recipe.glyph not in self.s.project.font:
                try:
                    with self.s.history.edit(f"compose {recipe.target}") as tx:
                        edits.compose(self.s.project, tx, value)
                except (EditError, ValueError) as err:
                    self.flash(str(err))
                    return
            self.open_glyph(recipe.glyph)
        self.refresh_search()

    def _open_component(self, item):
        self.s.open(item.data(Qt.UserRole))
        self.canvas.fit()

    def set_tool(self, tool):
        self.s.tool = tool
        self.a_move.setChecked(tool == "move")
        self.a_points.setChecked(tool == "points")
        self.s.emit()

    def set_scope(self, scope):
        self.s.scope = scope
        idx = self.scope_box.findData(scope)
        if self.scope_box.currentIndex() != idx:
            self.scope_box.setCurrentIndex(idx)
        self.s.emit()

    def undo(self):
        label = self.s.history.undo()
        self.flash(f"Undid {label}" if label else "Nothing to undo")

    def redo(self):
        label = self.s.history.redo()
        self.flash(f"Redid {label}" if label else "Nothing to redo")

    def save(self):
        try:
            rev = self.s.project.save()
        except ValueError as err:
            QMessageBox.warning(self, "Not saved", str(err))
            return
        self.s.history.dirty = False
        self.flash(f"Saved revision {rev}")
        self.refresh()

    def make_local(self):
        s = self.s
        if not s.path:
            self.flash("Select an instance inside the character first")
            return
        self.canvas._apply("make local", False, lambda tx: edits.localize(
            s.project, tx, s.root, s.path, include_leaf=s.tool == "points"))
        self.refresh_palette()

    def replace_selected(self):
        item = self.palette.currentItem()
        s = self.s
        if item is None or not s.path:
            self.flash("Select an instance on the canvas and a component in the list")
            return
        self.canvas._apply("replace component", False, lambda tx: edits.replace_component(
            s.project, tx, s.root, s.path, item.data(Qt.UserRole), s.effective_scope()))

    def apply_transform(self):
        s = self.s
        if not s.path:
            return
        try:
            m = [float(f.text()) for f in self.t_fields]
        except ValueError:
            self.flash("Transform fields must be numbers")
            return
        self.canvas._apply("set transform", False, lambda tx: edits.set_transform(
            s.project, tx, s.root, s.path, m, s.effective_scope()))

    def apply_unicode(self):
        s = self.s
        text = self.unicode_field.text().strip()
        try:
            scalar = parse_scalar(text) if text else None
            with s.history.edit("assign Unicode") as tx:
                edits.assign_unicode(s.project, tx, s.root, scalar)
        except (EditError, ValueError) as err:
            self.flash(str(err))
        self.refresh_search()

    def apply_advance(self):
        try:
            width = float(self.advance_field.text())
            with self.s.history.edit("set advance") as tx:
                edits.set_advance(self.s.project, tx, self.s.root, width)
        except (EditError, ValueError) as err:
            self.flash(str(err))

    def import_svg(self, filename=None):
        s = self.s
        if s.root is None:
            return
        if not filename:
            filename, _ = QFileDialog.getOpenFileName(self, "Import SVG outline", "", "SVG (*.svg)")
            if not filename:
                return
        leaf = s.leaf
        gid = s.project.manifest.glyph_by_name(leaf).id
        try:
            recording = svgio.read_svg(Path(filename).read_text("utf-8"), s.project.box_of(gid))
        except (svgio.SVGImportError, OSError) as err:
            QMessageBox.warning(self, "SVG import", str(err))
            return
        self.canvas._apply("import SVG", True, lambda tx: edits.replace_outline(
            s.project, tx, s.root, s.path, recording, s.effective_scope()))

    def export_svg(self, filename=None):
        s = self.s
        if s.root is None:
            return
        if not filename:
            filename, _ = QFileDialog.getSaveFileName(self, "Export SVG", f"{s.leaf}.svg", "SVG (*.svg)")
            if not filename:
                return
        gid = s.project.manifest.glyph_by_name(s.leaf).id
        Path(filename).write_text(svgio.write_svg(s.cache.get(s.leaf), s.project.box_of(gid)), "utf-8")
        self.flash(f"Wrote {filename}")

    def export_ttf(self, filename=None):
        if not filename:
            filename, _ = QFileDialog.getSaveFileName(self, "Export TrueType font", "font.ttf", "TrueType (*.ttf)")
            if not filename:
                return
        try:
            report = export_ttf(self.s.project, filename)
        except ValueError as err:
            QMessageBox.warning(self, "Export", str(err))
            return
        self.flash(f"Exported {len(report['glyphs'])} characters to {filename}")

    def _toggle_overlay(self, on):
        self.canvas.overlay = on
        self.canvas.update()

    def _proof_changed(self, text):
        self.proof.text = text
        self.proof.update()

    def _confirm_shared(self, target, chars) -> bool:
        answer = QMessageBox.question(
            self, "Shared edit",
            f"This changes the shared definition {target}, used by {len(chars)} characters:\n\n"
            f"{' '.join(chars)}\n\nApply to all of them? (Choose Local scope to change only this character.)")
        return answer == QMessageBox.Yes

    def closeEvent(self, event):
        if self.s.history.dirty:
            answer = QMessageBox.question(self, "Unsaved changes", "Save before closing?",
                                          QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
            if answer == QMessageBox.Cancel:
                event.ignore()
                return
            if answer == QMessageBox.Save:
                self.save()
        event.accept()


def run(project_dir, glyph=None) -> int:
    app = QApplication.instance() or QApplication(sys.argv[:1])
    window = Editor(Project.open(project_dir), glyph)
    window.show()
    return app.exec()
