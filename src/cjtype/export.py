"""Compile a project into a static TrueType font (new-family path).

Every encoded glyph is flattened through the composition engine, converted
from cubic to quadratic curves, rounded, and its overlaps removed. Unencoded
library components are not exported. Source curves stay cubic in the UFO.
"""
from __future__ import annotations

import os
from pathlib import Path

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.roundingPen import RoundingPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont

from . import engine
from .brush import draw_rect
from .model import format_scalar


class ExportError(ValueError):
    pass


def _tt_glyph(recording):
    pen = TTGlyphPen(None)
    recording.replay(Cu2QuPen(RoundingPen(pen), max_err=1.0, reverse_direction=True))
    return pen.glyph()


def _notdef(upm, ascender, descender):
    from fontTools.pens.recordingPen import RecordingPen
    rec = RecordingPen()
    m = upm // 10
    draw_rect(rec, m, descender + m, upm // 2, ascender - m)
    draw_rect(rec, m + 50, descender + m + 50, upm // 2 - 50, ascender - m - 50, counter=True)
    return _tt_glyph(rec)


def export_ttf(project, out_path) -> dict:
    out_path = Path(out_path)
    errors = project.validate()
    if errors:
        raise ExportError("Project is invalid:\n  " + "\n  ".join(errors))
    font = project.font
    info = font.info
    upm, asc, desc = info.unitsPerEm, info.ascender, info.descender
    encoded = sorted((g for g in font if g.unicodes), key=lambda g: g.unicodes[0])
    if not encoded:
        raise ExportError("No glyph has a Unicode assignment; compose a character first")

    order = [".notdef"] + [g.name for g in encoded]
    cmap = {u: g.name for g in encoded for u in g.unicodes}
    glyphs = {".notdef": _notdef(upm, asc, desc)}
    advances = {".notdef": upm // 2 + upm // 10}
    for g in encoded:
        recording = engine.resolve(font, g.name)
        if not engine.contour_count(recording):
            raise ExportError(f"{g.name} ({format_scalar(g.unicodes[0])}) has no outline")
        glyphs[g.name] = _tt_glyph(recording)
        advances[g.name] = round(g.width)

    fb = FontBuilder(upm, isTTF=True)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap(cmap)
    fb.setupGlyf(glyphs)
    glyf = fb.font["glyf"]
    metrics = {}
    for name in order:
        glyph = glyf[name]
        glyph.recalcBounds(glyf)
        metrics[name] = (advances[name], getattr(glyph, "xMin", 0))
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=asc, descent=desc)
    family, style = info.familyName or "Untitled", info.styleName or "Regular"
    fb.setupNameTable({
        "familyName": family,
        "styleName": style,
        "uniqueFontIdentifier": f"{family}-{style};cjtype",
        "fullName": f"{family} {style}",
        "psName": f"{family}-{style}".replace(" ", ""),
        "version": "Version 0.001",
    })
    fb.setupOS2(sTypoAscender=asc, sTypoDescender=desc, sTypoLineGap=0,
                usWinAscent=asc, usWinDescent=-desc, achVendID="NONE",
                fsType=0)
    fb.setupPost()
    fb.font["OS/2"].recalcUnicodeRanges(fb.font)

    from fontTools.ttLib.removeOverlaps import removeOverlaps
    removeOverlaps(fb.font)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(out_path.name + ".tmp")
    fb.save(str(tmp))
    os.replace(tmp, out_path)
    return inspect_font(out_path)


def inspect_font(path) -> dict:
    """Reopen a binary independently and report its cmap, metrics and outlines."""
    font = TTFont(str(path))
    cmap = font.getBestCmap()
    glyf = font["glyf"]
    hmtx = font["hmtx"]
    glyphs = {}
    for u, name in sorted(cmap.items()):
        g = glyf[name]
        glyphs[format_scalar(u)] = {
            "char": chr(u),
            "glyph": name,
            "contours": g.numberOfContours if not g.isComposite() else -1,
            "advance": hmtx[name][0],
            "bounds": [g.xMin, g.yMin, g.xMax, g.yMax] if g.numberOfContours else None,
        }
    name_table = font["name"]
    return {
        "path": str(path),
        "family": str(name_table.getDebugName(1)),
        "style": str(name_table.getDebugName(2)),
        "unitsPerEm": font["head"].unitsPerEm,
        "ascender": font["hhea"].ascent,
        "descender": font["hhea"].descent,
        "numGlyphs": font["maxp"].numGlyphs,
        "cmap_formats": sorted({t.format for t in font["cmap"].tables}),
        "glyphs": glyphs,
    }
