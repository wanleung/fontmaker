"""Labelled contact sheet of a project's forms (SVG; PNG through Qt if installed).

Each cell shows the form's outline in its placement box inside the em face, a
faint reference glyph of its Unicode identification (system font, for visual
comparison only), the form ID, key, character, scalar and confidence,
examples and review status.
"""
from __future__ import annotations

from collections import Counter
from xml.sax.saxutils import escape

from fontTools.misc.transform import Transform
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen

from . import engine

CELL_W, CELL_H, ART = 178, 236, 128
COLS = 8
CONF_COLOUR = {"match": "#2e7d32", "candidate": "#b26a00", "ids-substitute": "#6a1b9a", "unresolved": "#c62828"}
REVIEW_COLOUR = {"reviewed": "#2e7d32", "pending": "#9e9e9e", "needs-redraw": "#c62828"}
CJK_FONTS = "'Noto Sans CJK TC', 'Noto Sans CJK SC', 'Noto Sans CJK JP', 'PingFang TC', 'Microsoft JhengHei', sans-serif"


def status_counts(project) -> dict[str, int]:
    """Catalogued, drawn, visually reviewed and Unicode-matched forms, counted separately."""
    forms = list(project.manifest.forms.values())
    drawn = sum(1 for f in forms if f.glyph in project.font and
                engine.contour_count(engine.resolve(project.font, f.glyph)) > 0)
    conf = Counter(f.unicode_ref.confidence if f.unicode_ref else "unresolved" for f in forms)
    return {
        "catalogued": len(forms),
        "drawn": drawn,
        "reviewed": sum(1 for f in forms if f.review == "reviewed"),
        "needs_redraw": sum(1 for f in forms if f.review == "needs-redraw"),
        "unicode_match": conf.get("match", 0),
        "unicode_candidate": conf.get("candidate", 0),
        "unicode_ids_substitute": conf.get("ids-substitute", 0),
        "unicode_unresolved": conf.get("unresolved", 0),
    }


def contact_sheet_svg(project, ids=None, title=None) -> str:
    m = project.manifest
    forms = [m.forms[i] for i in (ids or m.forms)]
    face = m.face
    fw, fh = face[2] - face[0], face[3] - face[1]
    rows = (len(forms) + COLS - 1) // COLS
    head = 74
    width, height = COLS * CELL_W + 20, head + rows * CELL_H + 10
    counts = status_counts(project)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
           f'viewBox="0 0 {width} {height}" font-family="{escape(CJK_FONTS)}">',
           f'<rect width="100%" height="100%" fill="white"/>',
           f'<text x="10" y="28" font-size="20" font-weight="bold">{escape(title or (project.font.info.familyName or "Forms"))}'
           f' — {len(forms)} forms</text>',
           f'<text x="10" y="52" font-size="13" fill="#444">'
           f'catalogued {counts["catalogued"]} · drawn {counts["drawn"]} · visually reviewed {counts["reviewed"]}'
           f' · needs redraw {counts["needs_redraw"]} · Unicode: match {counts["unicode_match"]}, candidate '
           f'{counts["unicode_candidate"]}, IDS substitute {counts["unicode_ids_substitute"]}, unresolved '
           f'{counts["unicode_unresolved"]}. Grey glyph: system-font reference for the Unicode identification.</text>']
    for n, form in enumerate(forms):
        cx, cy = 10 + (n % COLS) * CELL_W, head + (n // COLS) * CELL_H
        ax, ay = cx + (CELL_W - ART) / 2, cy + 6
        s = ART / max(fw, fh)
        out.append(f'<rect x="{cx + 2}" y="{cy}" width="{CELL_W - 4}" height="{CELL_H - 6}" fill="none" '
                   f'stroke="#ddd"/>')
        out.append(f'<rect x="{ax}" y="{ay}" width="{ART}" height="{ART}" fill="#fafafa" stroke="#eee"/>')
        rec = m.glyphs.get(form.glyph)
        box = rec.box if rec and rec.box else face
        bx0 = ax + (box[0] - face[0]) * s
        by0 = ay + (face[3] - box[3]) * s
        out.append(f'<rect x="{bx0:.1f}" y="{by0:.1f}" width="{(box[2] - box[0]) * s:.1f}" '
                   f'height="{(box[3] - box[1]) * s:.1f}" fill="none" stroke="#9ecbff" stroke-dasharray="3 2"/>')
        ref = form.unicode_ref
        if ref and ref.scalar:
            ch = chr(int(ref.scalar[2:], 16))
            out.append(f'<text x="{ax + ART - 4}" y="{ay + 34}" font-size="32" text-anchor="end" '
                       f'fill="#c8c8c8">{escape(ch)}</text>')
        if form.glyph in project.font:
            pen = SVGPathPen(None, ntos=lambda v: f"{v:.1f}")
            to_cell = Transform(s, 0, 0, -s, ax - face[0] * s, ay + face[3] * s)
            engine.resolve(project.font, form.glyph).replay(TransformPen(pen, to_cell))
            out.append(f'<path d="{pen.getCommands()}" fill="#111"/>')
        conf = ref.confidence if ref else "unresolved"
        y = ay + ART + 18
        label = f"{form.id}  {form.char or '—'}  {ref.scalar if ref and ref.scalar else ''}"
        out.append(f'<text x="{cx + 8}" y="{y}" font-size="14" font-weight="bold">{escape(label)}</text>')
        out.append(f'<text x="{cx + 8}" y="{y + 17}" font-size="11" fill="{CONF_COLOUR.get(conf, "#444")}">'
                   f'{escape(conf)} · key {form.key}{" " + escape(form.name) if form.name else ""} · {form.role}</text>')
        out.append(f'<text x="{cx + 8}" y="{y + 33}" font-size="12">e.g. {escape("、".join(form.examples[:4]))}</text>')
        defin = (form.definition or "").replace("??", "□")
        out.append(f'<text x="{cx + 8}" y="{y + 49}" font-size="10" fill="#666">{escape(defin[:18])}</text>')
        out.append(f'<text x="{cx + 8}" y="{y + 64}" font-size="11" fill="{REVIEW_COLOUR.get(form.review, "#444")}">'
                   f'review: {escape(form.review)}</text>')
    out.append("</svg>")
    return "\n".join(out)


def write_png(svg: str, path, scale: float = 1.0) -> None:
    """Rasterize the sheet with QtSvg (needs the gui extra)."""
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QByteArray, QRectF
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer
    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841 (fonts need an app)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    size = renderer.defaultSize()
    image = QImage(int(size.width() * scale), int(size.height() * scale), QImage.Format_RGB32)
    image.fill(0xFFFFFF)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    renderer.render(painter, QRectF(0, 0, image.width(), image.height()))
    painter.end()
    if not image.save(str(path)):
        raise OSError(f"Could not write {path}")
